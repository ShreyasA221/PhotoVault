"""The Import screen (CLAUDE.md §5, §8): Scan -> Review -> Move, plus undo of past imports.

Scanning, moving and undoing run on worker threads, each with its own SQLite connection; the
plan comes back to the GUI thread for the review. Review choices are kept while the same dump
folder is rescanned (e.g. to resume a paused import).
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from photolib.core import review, tagging, thumbs
from photolib.core.backup import human_size
from photolib.core.config import APP_DIR, DUPLICATES_DIR, PHOTO_EXTS, RAW_EXTS, VIDEO_EXTS, ImportConfig
from photolib.core.db import Library
from photolib.core.importer import ImportPlan, execute_plan, plan_import, recover_pending, undo_import
from photolib.core.review import TagReview
from photolib.core.tagging import KIND_LABELS
from photolib.ui.models import DictListModel

STEPS = ("start", "scanning", "review", "moving", "done")
# What the status bar shows while an import runs, in order.
PHASES = ("Finding files", "Reading dates", "Finding duplicates", "Sorting", "Moving", "Checking counts")
_STAGE_PHASE = (("Looking through", 0), ("Reading dates", 1), ("Finding duplicates", 2), ("Sorting", 3))
DUMP_COUNT_CAP = 1000
MEDIA_EXTS = PHOTO_EXTS | RAW_EXTS | VIDEO_EXTS


def count_media(folder: Path, cap: int) -> int:
    """Supported photos and videos under ``folder`` (not ``_duplicates``), stopping at ``cap``."""
    if not folder.is_dir():
        return 0
    n = 0
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.casefold() != DUPLICATES_DIR.casefold()]
        for name in files:
            if Path(name).suffix.lower() in MEDIA_EXTS:
                n += 1
                if n >= cap:
                    return n
    return n


class ImportController(QObject):
    stepChanged = Signal()
    progressChanged = Signal()
    reviewChanged = Signal()
    importsChanged = Signal()
    dumpChanged = Signal()
    finished = Signal()  # an import ended (done or paused): ``result`` holds the numbers for the dialog

    _scanStage = Signal(str)
    _scanProgress = Signal(int, int)        # done, total (0 = still counting)
    _scanned = Signal(object, str)          # plan or None, error
    _moveProgress = Signal(int, int, str)
    _moved = Signal(object, str)            # ImportResult or None, error
    _tallied = Signal(int, int, int)        # imported, duplicates, problems so far
    _undone = Signal(str)

    def __init__(self, library_controller, cfg: ImportConfig | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent or library_controller)
        self._lc = library_controller
        self._lib: Library = library_controller.library
        self._cfg = cfg or ImportConfig()
        self._step = "start"
        self._stage = ""
        self._done = self._total = 0
        self._current = ""
        self._message = ""
        self._errors: list[str] = []
        self._plan: ImportPlan | None = None
        self._plan_dump: Path | None = None
        self._choices = TagReview()
        self._summary: dict = {}
        self._clock: list[dict] = []
        self._suggested: dict = {}
        self._dump_count: int | None = None
        self._phase = -1
        self._counts = {"found": 0, "imported": 0, "duplicates": 0, "problems": 0}
        self._result: dict = {}
        self._pre: dict = {}
        self._tags = DictListModel(["name", "count", "kind", "kindLabel", "on", "existing", "folders"], self)
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._thumb_stop = threading.Event()

        self._scanStage.connect(self._on_stage)
        self._scanProgress.connect(self._on_scan_progress)
        self._scanned.connect(self._on_scanned)
        self._moveProgress.connect(self._on_progress)
        self._moved.connect(self._on_moved)
        self._tallied.connect(self._on_tally)
        self._undone.connect(self._on_undone)
        library_controller.ignoreChanged.connect(self._reapply)

        # Moves that were in flight when the app last stopped (power cut, crash) are settled first.
        actions = recover_pending(self._lib)
        if actions:
            self._message = "Finished tidying an interrupted import: " + "; ".join(actions[:5])

    # ----------------------------------------------------------- state

    def _set_step(self, step: str) -> None:
        self._step = step
        self.stepChanged.emit()

    def _get_step(self) -> str:
        return self._step

    step = Property(str, _get_step, notify=stepChanged)

    def _get_busy(self) -> bool:
        return self._step in ("scanning", "moving")

    busy = Property(bool, _get_busy, notify=stepChanged)

    def _get_dump(self) -> str:
        return str(self._lib.dump_dir)

    dumpPath = Property(str, _get_dump, notify=dumpChanged)

    def _get_dump_files(self) -> int:
        """Photos and videos waiting in the dump, counted up to DUMP_COUNT_CAP (cached)."""
        if self._dump_count is None:
            self._dump_count = count_media(self._lib.dump_dir, DUMP_COUNT_CAP)
        return self._dump_count

    dumpEntries = Property(int, _get_dump_files, notify=dumpChanged)

    def _get_dump_cap(self) -> int:
        return DUMP_COUNT_CAP

    dumpCountCap = Property(int, _get_dump_cap, constant=True)

    @Slot()
    def refreshDump(self) -> None:
        self._dump_changed()

    def _dump_changed(self) -> None:
        # Clear the cache first: QML bindings hear dumpChanged before any connected slot.
        self._dump_count = None
        self.dumpChanged.emit()

    @Slot(str, result=str)
    def setDumpPath(self, location: str) -> str:
        """Choose the Inbox folder. Returns "" when saved, else what is wrong."""
        if self._lib.is_backup_copy:
            return "This is a backup copy: view only."
        if self._get_busy() or self._step == "review":
            # the import on screen was planned from the current Inbox: finish or cancel it first
            return "An import is open. Finish or cancel it, then change the Inbox folder."
        path = QUrl(location).toLocalFile() if location.startswith("file:") else location
        if not path:
            return "Choose a folder."
        p = Path(path).resolve()
        lib_dir = self._lib.library_dir.resolve()
        if p == lib_dir or lib_dir in p.parents or p in lib_dir.parents:
            return "The Inbox folder cannot be the library folder or contain it."
        self._lib.set_setting("dump_path", str(p))
        self._dump_changed()
        return ""

    def _get_stage(self) -> str:
        return self._stage

    stage = Property(str, _get_stage, notify=progressChanged)

    def _get_progress(self) -> float:
        return self._done / self._total if self._total else 0.0

    progress = Property(float, _get_progress, notify=progressChanged)

    def _get_progress_text(self) -> str:
        if self._step == "scanning":
            if self._total:
                return f"{self._done:,} of {self._total:,} files"
            return f"{self._counts['found']:,} photos and videos found so far" if self._phase == 0 else ""
        if self._step != "moving" or not self._total:
            return ""
        return f"{self._done:,} of {self._total:,}  ·  {self._current}"

    progressText = Property(str, _get_progress_text, notify=progressChanged)

    def _get_message(self) -> str:
        return self._message

    message = Property(str, _get_message, notify=stepChanged)

    def _get_errors(self) -> list:
        return self._errors[:200]

    errors = Property("QVariantList", _get_errors, notify=stepChanged)

    # ----------------------------------------------------------- status bar and result dialog

    def _get_phases(self) -> list:
        return list(PHASES)

    phases = Property("QVariantList", _get_phases, constant=True)

    def _get_phase(self) -> int:
        return self._phase

    phase = Property(int, _get_phase, notify=progressChanged)

    def _get_counts(self) -> dict:
        return dict(self._counts)

    counts = Property("QVariantMap", _get_counts, notify=progressChanged)

    def _get_result(self) -> dict:
        return dict(self._result)

    result = Property("QVariantMap", _get_result, notify=finished)

    def _on_tally(self, imported: int, duplicates: int, problems: int) -> None:
        self._counts.update(imported=imported, duplicates=duplicates, problems=problems)
        self.progressChanged.emit()

    def _build_result(self, result) -> dict:
        chk = result.check
        kinds = dict(self._lib.conn.execute(
            "SELECT kind = 'video', COUNT(*) FROM items WHERE import_id = ? GROUP BY kind = 'video'",
            (result.import_id,)).fetchall())
        found = self._pre.get("found", 0)
        imported = chk.imported if chk else result.moved
        duplicates = chk.duplicates if chk else result.duplicates_moved
        left = chk.left_in_dump if chk else max(0, found - imported - duplicates)
        if chk is None:
            check_text, check_ok = "", True
        elif chk.ok:
            check_ok = True
            check_text = (f"Count check passed: all {found:,} files are accounted for "
                          f"({imported:,} in the library + {duplicates:,} duplicates + {left:,} still in the Inbox).")
        else:
            check_ok = False
            check_text = ("Count check found problems (listed below). Nothing was deleted; "
                          "please look at these files before importing more.")
        return {
            "importId": result.import_id,
            "paused": result.status == "interrupted",
            "found": found,
            "imported": imported,
            "photos": kinds.get(0, 0),
            "videos": kinds.get(1, 0),
            "duplicates": duplicates,
            "left": left,
            "skipped": self._pre.get("skipped", 0),
            "undated": self._pre.get("undated", 0),
            "lowConfidence": self._pre.get("lowConfidence", 0),
            "checkOk": check_ok,
            "checkText": check_text,
            "problems": list(result.errors[:20]),
            "problemCount": len(result.errors),
            "duplicatesFolder": str(self._lib.dump_dir / DUPLICATES_DIR),
        }

    # ----------------------------------------------------------- scan

    @Slot()
    def scan(self) -> None:
        if self._get_busy():
            return
        dump = self._lib.dump_dir
        if not dump.is_dir():
            self._message = f"The Inbox folder {dump} does not exist. Create it, or choose another in Settings."
            self.stepChanged.emit()
            return
        if self._plan_dump != dump:
            self._choices = TagReview()
        self._plan_dump = dump
        self._message = ""
        self._errors = []
        self._stage = "Starting"
        self._phase = 0
        self._counts = {"found": 0, "imported": 0, "duplicates": 0, "problems": 0}
        self._done, self._total = 0, 0
        self._set_step("scanning")
        root, cfg = self._lib.root, self._cfg
        last = [0.0]

        def progress(done: int, total: int) -> None:
            # at most ~10 updates a second, plus the first and the last of each step
            now = time.monotonic()
            if done in (0, total) or now - last[0] >= 0.1:
                last[0] = now
                self._scanProgress.emit(done, total)

        def run() -> None:
            lib = Library.open(root)
            try:
                plan = plan_import(dump, lib, cfg, stage=self._scanStage.emit, progress=progress)
                self._scanned.emit(plan, "")
            except Exception as exc:  # noqa: BLE001 - shown to the user
                self._scanned.emit(None, str(exc))
            finally:
                lib.close()

        self._worker = threading.Thread(target=run, name="import-scan", daemon=True)
        self._worker.start()

    def wait(self, timeout: float | None = None) -> None:
        if self._worker:
            self._worker.join(timeout)

    def _on_scan_progress(self, done: int, total: int) -> None:
        if self._step != "scanning":
            return
        if self._phase == 0:  # still looking through the folder: the count so far
            self._counts["found"] = done
        self._done, self._total = done, total
        self.progressChanged.emit()

    def _on_stage(self, text: str) -> None:
        self._stage = text
        self._done, self._total = 0, 0
        for prefix, phase in _STAGE_PHASE:
            if text.startswith(prefix):
                self._phase = phase
        self.progressChanged.emit()

    def _on_scanned(self, plan: ImportPlan | None, error: str) -> None:
        if plan is None:
            self._message = f"The scan stopped: {error}"
            self._set_step("start")
            return
        self._plan = plan
        self._counts["found"] = len(plan.items) + len(plan.duplicates)
        self._phase = -1
        if not plan.items and not plan.duplicates:
            self._message = "Nothing to import: the Inbox has no photos or videos."
            self._plan = None
            self._set_step("start")
            return
        self._reapply()
        self._set_step("review")

    @Slot()
    def cancel(self) -> None:
        """Leave the review; nothing has moved."""
        if self._step == "review":
            self._plan = None
            self._set_step("start")

    # ----------------------------------------------------------- review

    def _reapply(self) -> None:
        if self._plan is None:
            return
        rows = review.apply_review(self._plan, self._lib, self._lib.tag_ignore(), self._choices)
        self._tags.set_rows([{
            "name": r.name, "count": r.count, "kind": r.kind, "kindLabel": KIND_LABELS.get(r.kind, r.kind),
            "on": r.on, "existing": r.existing,
            "folders": ", ".join(r.folders[:2]) + (" …" if len(r.folders) > 2 else ""),
        } for r in rows])
        self._summary = review.summary(self._plan)
        self._summary["size"] = human_size(self._summary["bytes"])
        applied = [{"folder": f, "label": s.label, "applied": True,
                    "text": f"Camera dates in {f.replace('/', ' \\ ')} shifted by {s.label}."}
                   for f, s in self._choices.shifts.items()]
        self._clock = applied + [{"folder": s.folder, "label": s.shift.label, "applied": False, "text": s.text}
                                 for s in review.clock_suggestions(self._plan)]
        self._suggested = {s.folder: s.shift for s in review.clock_suggestions(self._plan)}
        self.reviewChanged.emit()

    def _get_summary(self) -> dict:
        return dict(self._summary)

    summary = Property("QVariantMap", _get_summary, notify=reviewChanged)

    def _get_tags(self) -> QObject:
        return self._tags

    tags = Property(QObject, _get_tags, constant=True)

    def _get_tag_count(self) -> int:
        return self._tags.rowCount()

    tagCount = Property(int, _get_tag_count, notify=reviewChanged)

    def _get_merges(self) -> list:
        return [list(g) for g in self._plan.merge_suggestions] if self._plan else []

    mergeSuggestions = Property("QVariantList", _get_merges, notify=reviewChanged)

    def _get_clock(self) -> list:
        return list(self._clock)

    clockSuggestions = Property("QVariantList", _get_clock, notify=reviewChanged)

    @Slot(str, bool)
    def setTagOn(self, name: str, on: bool) -> None:
        self._choices.set_on(name, on)
        self._reapply()

    @Slot(str, str, result=str)
    def renameTag(self, old: str, new: str) -> str:
        """Rename a proposed tag for this import. Returns "" when done, else what is wrong."""
        new = " ".join(new.split())
        if not new:
            return "Give the tag a name."
        self._choices.rename(old, new)
        self._reapply()
        return ""

    @Slot(str, str)
    def setTagKind(self, name: str, kind: str) -> None:
        self._choices.set_kind(name, kind)
        self._reapply()

    @Slot("QVariantList", str)
    def mergeTags(self, names: list, target: str) -> None:
        for n in names:
            if str(n).casefold() != target.casefold():
                self._choices.rename(str(n), target)
        self._reapply()

    @Slot(str)
    def applyShift(self, folder: str) -> None:
        shift = self._suggested.get(folder)
        if shift:
            self._choices.shifts[folder] = shift
            self._reapply()

    @Slot(str)
    def clearShift(self, folder: str) -> None:
        if self._choices.shifts.pop(folder, None):
            self._reapply()

    # ----------------------------------------------------------- move

    @Slot()
    def move(self) -> None:
        if self._step != "review" or self._plan is None or self._get_busy():
            return
        plan, root, cfg = self._plan, self._lib.root, self._cfg
        # Renames and merges made in this review become folder-name rules: the next import
        # from a "Diwali pics" folder makes "Diwali" without asking again (Settings lists them).
        for name, tag in self._choices.rules():
            tagging.add_rule(self._lib.conn, name, tag)
        self._stop.clear()
        self._done, self._total, self._current = 0, len(plan.items) + len(plan.duplicates), ""
        self._stage = ""
        self._pre = {
            "found": len(plan.items) + len(plan.duplicates),
            "skipped": len(plan.junk) + len(plan.unsupported),
            "undated": self._summary.get("undated", 0),
            "lowConfidence": self._summary.get("lowConfidence", 0),
        }
        self._phase = 4
        self._counts = {"found": self._pre["found"], "imported": 0, "duplicates": 0, "problems": 0}
        self._set_step("moving")
        last = [0.0]
        last_tally = [0.0]

        def tally(imported: int, duplicates: int, problems: int) -> None:
            now = time.monotonic()
            if now - last_tally[0] >= 0.1:
                last_tally[0] = now
                self._tallied.emit(imported, duplicates, problems)

        def report(done: int, total: int, name: str) -> None:
            now = time.monotonic()
            if now - last[0] >= 0.1 or done == total:
                last[0] = now
                self._moveProgress.emit(done, total, name)

        def run() -> None:
            lib = Library.open(root)
            try:
                result = execute_plan(plan, lib, cfg, should_stop=self._stop.is_set, progress=report, tally=tally)
                self._moved.emit(result, "")
            except Exception as exc:  # noqa: BLE001
                self._moved.emit(None, str(exc))
            finally:
                lib.close()

        self._worker = threading.Thread(target=run, name="import-move", daemon=True)
        self._worker.start()

    @Slot()
    def stop(self) -> None:
        """Pause after the current file; scanning again resumes the same import."""
        self._stop.set()

    def _on_progress(self, done: int, total: int, name: str) -> None:
        self._done, self._total, self._current = done, total, name.rsplit("/", 1)[-1]
        if self._phase >= 4 and total and done >= total:
            self._phase = 5  # all files handled; the count check runs now
        self.progressChanged.emit()

    def _on_moved(self, result, error: str) -> None:
        self._plan = None
        self._lc.after_library_change()  # new items and tags
        self.importsChanged.emit()
        self._dump_changed()
        if result is None:
            self._message = f"The import stopped with an error: {error}. Scan again to continue where it stopped."
            self._set_step("start")
            return
        self._errors = list(result.errors)
        self._phase = -1
        if result.check is not None:
            c = result.check
            self._counts.update(imported=c.imported, duplicates=c.duplicates, problems=len(result.errors))
        self._result = self._build_result(result)
        if result.status == "interrupted":
            self._message = (f"Paused after moving {result.moved:,} files. Press Scan to continue: the rest "
                             f"joins the same import.")
            self._set_step("start")
        else:
            d = result.duplicates_moved
            self._message = (f"Moved {result.moved:,} files into the library"
                             + (f" and set aside {d:,} duplicate{'s' if d != 1 else ''}" if d else "")
                             + f". Import {result.import_id} can be undone below.")
            self._set_step("done")
        self.progressChanged.emit()
        self.finished.emit()
        self._warm_thumbnails(result.import_id)

    def _warm_thumbnails(self, import_id: int) -> None:
        """Make grid thumbnails in the background so the timeline fills in quickly (§5.9)."""
        rows = self._lib.conn.execute(
            "SELECT rel_path, sha1, kind FROM items WHERE import_id = ? ORDER BY taken_at DESC",
            (import_id,)).fetchall()
        root = self._lib.root
        stop = self._thumb_stop

        def run() -> None:
            app = root / APP_DIR
            for rel, sha1, kind in rows:
                if stop.is_set():
                    return
                try:
                    thumbs.ensure_thumbnail(root / rel, sha1, kind, app / "thumbs", previews_dir=app / "previews")
                except Exception:  # noqa: BLE001 - a bad file just gets no thumbnail
                    continue

        threading.Thread(target=run, name="thumbs-warm", daemon=True).start()

    def shutdown(self) -> None:
        self._stop.set()
        self._thumb_stop.set()
        self.wait(30)

    @Slot()
    def startOver(self) -> None:
        if not self._get_busy():
            self._message = ""
            self._errors = []
            self._set_step("start")

    # ----------------------------------------------------------- past imports / undo

    def _get_imports(self) -> list:
        rows = self._lib.conn.execute(
            "SELECT id, started_at, status, file_count, dump_path FROM imports ORDER BY id DESC LIMIT 20").fetchall()
        return [{"id": i, "when": (started or "")[:16].replace("T", " "), "status": status, "files": n,
                 "dump": dump, "canUndo": status in ("done", "interrupted", "undo incomplete")}
                for i, started, status, n, dump in rows]

    imports = Property("QVariantList", _get_imports, notify=importsChanged)

    @Slot(int)
    def undoImport(self, import_id: int) -> None:
        if self._get_busy():
            return
        root = self._lib.root
        self._message = ""
        self._phase = -1
        self._stage = f"Moving the files of import {import_id} back to the Inbox"
        self._set_step("moving")

        def run() -> None:
            lib = Library.open(root)
            try:
                r = undo_import(lib, import_id)
                text = f"Import {import_id}: moved {r.restored:,} files back to the Inbox."
                if r.errors:
                    text += f" {len(r.errors)} could not be moved: " + "; ".join(r.errors[:3])
                self._undone.emit(text)
            except Exception as exc:  # noqa: BLE001
                self._undone.emit(f"Undo stopped with an error: {exc}")
            finally:
                lib.close()

        self._worker = threading.Thread(target=run, name="import-undo", daemon=True)
        self._worker.start()

    def _on_undone(self, text: str) -> None:
        self._message = text
        self._stage = ""
        self._lc.after_library_change()
        self.importsChanged.emit()
        self._dump_changed()
        self._set_step("start")
