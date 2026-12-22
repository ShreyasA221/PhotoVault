"""The Print queue page (CLAUDE.md §13): queued photos, export for the lab, mark as printed.

Export runs on a worker thread with its own SQLite connection; progress comes back through
queued signals. Queuing itself (the P key) lives on LibraryController, next to the grid.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from photolib.core import browse, printing
from photolib.core.db import Library
from photolib.ui.models import DictListModel


class PrintController(QObject):
    changed = Signal()  # queue contents, counts, destination
    busyChanged = Signal()
    progressChanged = Signal()
    messageChanged = Signal()
    offerClear = Signal(int)  # after marking printed: this many copies could be removed

    _progress = Signal(int, int, str)
    _finished = Signal(object, str)  # ExportResult or None, error

    def __init__(self, library_controller, parent: QObject | None = None) -> None:
        super().__init__(parent or library_controller)
        self._lc = library_controller
        self._lib: Library = library_controller.library
        self._entries = DictListModel(
            ["printId", "itemId", "status", "filename", "taken", "longSide", "lowRes", "sizeText"], self)
        self._counts = {"queued": 0, "exported": 0, "lowRes": 0}
        self._busy = False
        self._done = self._total = 0
        self._current = ""
        self._last_emit = 0.0
        self._message = ""
        self._errors: list[str] = []
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

        self._progress.connect(self._on_progress)
        self._finished.connect(self._on_finished)
        library_controller.printsChanged.connect(self.refresh)
        self.refresh()

    # ----------------------------------------------------------- state

    @Slot()
    def refresh(self) -> None:
        rows = []
        for e in printing.entries(self._lib):
            rows.append({
                "printId": e.print_id,
                "itemId": e.item_id,
                "status": e.status,
                "filename": e.filename,
                "taken": browse.format_taken(e.taken_at, seconds=False),
                "longSide": e.long_side or 0,
                "lowRes": e.low_res,
                "sizeText": f"{e.long_side} px long side" if e.long_side else "Size not known",
            })
        self._entries.set_rows(rows)
        self._counts = {
            "queued": sum(r["status"] == "queued" for r in rows),
            "exported": sum(r["status"] == "exported" for r in rows),
            "lowRes": sum(r["lowRes"] and r["status"] == "queued" for r in rows),
        }
        self.changed.emit()

    def _get_entries(self) -> DictListModel:
        return self._entries

    entries = Property(QObject, _get_entries, constant=True)

    def _get_queued(self) -> int:
        return self._counts["queued"]

    queuedCount = Property(int, _get_queued, notify=changed)

    def _get_exported(self) -> int:
        return self._counts["exported"]

    exportedCount = Property(int, _get_exported, notify=changed)

    def _get_low_res(self) -> int:
        return self._counts["lowRes"]

    lowResCount = Property(int, _get_low_res, notify=changed)

    def _get_low_res_limit(self) -> int:
        return printing.LOW_RES

    lowResLimit = Property(int, _get_low_res_limit, constant=True)

    def _get_dest(self) -> str:
        return str(printing.print_dir(self._lib))

    printFolder = Property(str, _get_dest, notify=changed)

    def _get_dest_is_default(self) -> bool:
        return not self._lib.setting("print_dir")

    printFolderIsDefault = Property(bool, _get_dest_is_default, notify=changed)

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_progress(self) -> float:
        return self._done / self._total if self._total else 0.0

    progress = Property(float, _get_progress, notify=progressChanged)

    def _get_progress_text(self) -> str:
        if not self._busy:
            return ""
        return f"Exporting {min(self._done + 1, self._total)} of {self._total}: {self._current}"

    progressText = Property(str, _get_progress_text, notify=progressChanged)

    def _get_message(self) -> str:
        return self._message

    message = Property(str, _get_message, notify=messageChanged)

    def _get_errors(self) -> list:
        return list(self._errors)

    errors = Property("QVariantList", _get_errors, notify=messageChanged)

    def _set_message(self, text: str, errors: list[str] | None = None) -> None:
        self._message = text
        self._errors = errors or []
        self.messageChanged.emit()

    # ----------------------------------------------------------- queue edits

    @Slot(int)
    def removeFromQueue(self, item_id: int) -> None:
        printing.unqueue(self._lib.conn, [item_id])
        self._lc.refresh_print_states()  # emits printsChanged -> refresh()

    @Slot()
    def clearQueue(self) -> None:
        ids = [r[0] for r in self._lib.conn.execute("SELECT item_id FROM print_items WHERE status = 'queued'")]
        printing.unqueue(self._lib.conn, ids)
        self._lc.refresh_print_states()

    # ----------------------------------------------------------- export

    @Slot()
    def exportQueue(self) -> None:
        if self._busy or not self._counts["queued"]:
            return
        self._busy = True
        self._done, self._total, self._current = 0, self._counts["queued"], ""
        self._stop.clear()
        self._set_message("")
        self.busyChanged.emit()
        self.progressChanged.emit()
        root = self._lib.root
        self._worker = threading.Thread(target=self._run_export, args=(root,), daemon=True, name="print-export")
        self._worker.start()

    def _run_export(self, root: Path) -> None:
        try:
            lib = Library.open(root)
            try:
                result = printing.export(lib, progress=lambda d, t, name: self._progress.emit(d, t, name),
                                         should_stop=self._stop.is_set)
            finally:
                lib.close()
            self._finished.emit(result, "")
        except Exception as exc:  # noqa: BLE001 - reported on the page
            self._finished.emit(None, str(exc))

    def _on_progress(self, done: int, total: int, name: str) -> None:
        self._done, self._total, self._current = done, total, name
        now = time.monotonic()
        if now - self._last_emit > 0.1 or done >= total:
            self._last_emit = now
            self.progressChanged.emit()

    def _on_finished(self, result, error: str) -> None:
        self._busy = False
        self._worker = None
        if result is None:
            self._set_message(f"Export failed: {error}")
        else:
            n = result.exported
            text = f"Exported {n} photo{'s' if n != 1 else ''} to {result.dest}."
            if result.stopped:
                text = f"Stopped. {text} The rest are still in the queue."
            if result.failed:
                text += f" {len(result.failed)} could not be exported and stay in the queue."
            self._set_message(text, result.failed)
        self.busyChanged.emit()
        self.progressChanged.emit()
        self._lc.refresh_print_states()

    @Slot()
    def stop(self) -> None:
        self._stop.set()

    def shutdown(self) -> None:
        self._stop.set()

    def wait(self, timeout: float = 30) -> None:
        if self._worker is not None:
            self._worker.join(timeout)

    # ----------------------------------------------------------- after the lab

    @Slot(result=int)
    def markPrinted(self) -> int:
        if self._busy:
            return 0
        n = printing.mark_printed(self._lib.conn)
        self._set_message(f"Marked {n} photo{'s' if n != 1 else ''} as printed.")
        self._lc.refresh_print_states()
        copies = len(printing.copies_to_clear(self._lib))
        if copies:
            self.offerClear.emit(copies)
        return n

    @Slot()
    def clearCopies(self) -> None:
        removed, left = printing.clear_copies(self._lib)
        text = f"Removed {removed} printed cop{'ies' if removed != 1 else 'y'} from {printing.print_dir(self._lib)}."
        if left:
            text += f" {left} other file{'s' if left != 1 else ''} left there untouched."
        self._set_message(text)

    # ----------------------------------------------------------- folder

    @Slot()
    def openFolder(self) -> None:
        dest = printing.print_dir(self._lib)
        dest.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(dest)  # type: ignore[attr-defined]

    @Slot(str, result=str)
    def setPrintFolder(self, location: str) -> str:
        """Choose the export folder (a path or file: URL); "" = back to the default. Returns an error."""
        if self._lib.is_backup_copy:
            return "This is a backup copy: view only."
        if self._busy:
            return "An export is running. Change the print folder when it has finished."
        path = QUrl(location).toLocalFile() if location.startswith("file:") else location
        if path:
            p = Path(path)
            if not p.is_absolute():
                return "Choose a full folder path."
            if p.exists() and not p.is_dir():
                return f"{p} is a file, not a folder."
            if p.resolve() == self._lib.root.resolve() or self._lib.library_dir.resolve() in [p.resolve(), *p.resolve().parents]:
                return "Choose a folder outside the Library folder."
        self._lib.set_setting("print_dir", str(Path(path)) if path else None)
        self.changed.emit()
        return ""
