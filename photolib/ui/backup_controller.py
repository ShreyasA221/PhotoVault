"""Backup drives in the UI: status, plug-in prompt, sync and verify in the background.

Drive probing and sync/verify run on worker threads (a sleeping drive must never freeze the
window); sync/verify use their own SQLite connection. Results come back through queued signals.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from photolib.core import backup
from photolib.core.backup import ConnectedDrive
from photolib.core.db import Library


class BackupController(QObject):
    drivesChanged = Signal()
    busyChanged = Signal()
    progressChanged = Signal()
    # a known drive was plugged in: target id, label, "last synced" text
    drivePlugged = Signal(int, str, str)

    _probed = Signal(object)
    _workProgress = Signal(int, int, str)
    _workDone = Signal(str)

    def __init__(
        self,
        library_controller,
        *,
        roots: Callable[[], list[Path]] | None = None,
        poll_ms: int = 3000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent or library_controller)
        self._lc = library_controller
        self._lib: Library = library_controller.library
        self._roots = roots
        self._connected: list[ConnectedDrive] = []
        self._probing = False
        self._first_probe = True
        self._busy = ""
        self._done = 0
        self._total = 0
        self._current = ""
        self._message = ""
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

        self._probed.connect(self._on_probed)
        self._workProgress.connect(self._on_progress)
        self._workDone.connect(self._on_done)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()
        self.refresh()

    # ----------------------------------------------------------- drives

    @property
    def connected(self) -> list[ConnectedDrive]:
        return list(self._connected)

    @Slot()
    def refresh(self) -> None:
        """Look for plugged-in drives (on a worker thread)."""
        if self._probing:
            return
        targets = backup.list_targets(self._lib.conn)
        tails = backup.known_tails(self._lib.conn)
        if not targets:
            self._on_probed([])
            return
        self._probing = True
        roots = self._roots() if self._roots else None

        def run() -> None:
            try:
                found = backup.probe(targets, tails, roots)
            except Exception:  # noqa: BLE001 - a flaky drive must not kill the poller
                found = []
            self._probed.emit(found)

        threading.Thread(target=run, name="drive-probe", daemon=True).start()

    def probe_now(self, *, prompt: bool = True) -> None:
        """Synchronous probe (tests, and right after adding a drive)."""
        self._on_probed(backup.find_connected(self._lib, self._roots() if self._roots else None), prompt=prompt)

    def _on_probed(self, found: list[ConnectedDrive], prompt: bool = True) -> None:
        self._probing = False
        before = {d.target.id for d in self._connected}
        first = self._first_probe
        self._first_probe = False
        known = {t.id: t for t in backup.list_targets(self._lib.conn)}
        found = [d for d in found if d.target.id in known]
        changed = [d.target.id for d in found] != [d.target.id for d in self._connected] or any(
            a.archive != b.archive for a, b in zip(found, self._connected))
        self._connected = found
        self._lc.set_connected_drives(found)
        if changed:
            self.drivesChanged.emit()
        if self._busy or not prompt:
            return
        status = {s["id"]: s for s in backup.drive_status(self._lib, found)}
        for d in found:
            if d.target.id in before:
                continue
            st = status.get(d.target.id)
            # At start-up only ask when the drive is out of date; when plugged in later, always ask.
            if st and (not first or st["days"] != 0):
                self.drivePlugged.emit(d.target.id, st["label"], st["lastSync"])
                break

    def _get_drives(self) -> list:
        return backup.drive_status(self._lib, self._connected)

    drives = Property("QVariantList", _get_drives, notify=drivesChanged)

    def _get_any_stale(self) -> bool:
        return any(d["stale"] for d in backup.drive_status(self._lib, self._connected))

    anyStale = Property(bool, _get_any_stale, notify=drivesChanged)

    def _get_can_add(self) -> bool:
        return len(backup.list_targets(self._lib.conn)) < backup.MAX_TARGETS

    canAdd = Property(bool, _get_can_add, notify=drivesChanged)

    def _get_offload_count(self) -> int:
        return self._lib.conn.execute(
            "SELECT COUNT(*) FROM items WHERE on_laptop = 0 AND deleted_at IS NULL").fetchone()[0]

    offloadedCount = Property(int, _get_offload_count, notify=drivesChanged)

    @Slot(str, str, result=str)
    def addDrive(self, location: str, label: str = "") -> str:
        """Make a folder (usually a drive root) a backup drive. Returns an error message or ""."""
        path = QUrl(location).toLocalFile() if location.startswith("file:") else location
        if not path:
            return "Choose a drive or folder."
        try:
            backup.add_target(self._lib, Path(path), label or None)
        except (backup.BackupError, OSError) as exc:
            return str(exc)
        self._first_probe = False
        self.probe_now(prompt=False)  # the user just chose this drive; no "sync now?" prompt
        self.drivesChanged.emit()
        self._lc.reload()  # "Stored on" lists the new drive
        return ""

    @Slot(int, str)
    def renameDrive(self, target_id: int, label: str) -> None:
        if not label.strip():
            return
        backup.rename_target(self._lib.conn, target_id, label)
        self.drivesChanged.emit()

    # ----------------------------------------------------------- sync / verify

    def _get_busy(self) -> bool:
        return bool(self._busy)

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_busy_label(self) -> str:
        return self._busy

    busyLabel = Property(str, _get_busy_label, notify=busyChanged)

    def _get_progress(self) -> float:
        return self._done / self._total if self._total else 0.0

    progress = Property(float, _get_progress, notify=progressChanged)

    def _get_progress_text(self) -> str:
        if not self._busy:
            return ""
        if not self._total:
            return "Checking what needs copying…"
        return f"{self._done:,} of {self._total:,}  ·  {self._current}"

    progressText = Property(str, _get_progress_text, notify=progressChanged)

    def _get_message(self) -> str:
        return self._message

    message = Property(str, _get_message, notify=busyChanged)

    def _drives_for(self, target_id: int) -> list[ConnectedDrive]:
        return [d for d in self._connected if target_id < 0 or d.target.id == target_id]

    @Slot(int)
    def syncNow(self, target_id: int = -1) -> None:
        self._run("sync", self._drives_for(target_id))

    @Slot(int)
    def verify(self, target_id: int = -1) -> None:
        self._run("verify", self._drives_for(target_id))

    @Slot()
    def stop(self) -> None:
        self._stop.set()

    def wait(self, timeout: float | None = None) -> None:
        if self._worker:
            self._worker.join(timeout)

    def _run(self, action: str, drives: list[ConnectedDrive]) -> None:
        if self._busy or not drives:
            return
        self._stop.clear()
        names = " and ".join(d.target.label for d in drives)
        self._busy = f"{'Syncing' if action == 'sync' else 'Verifying'} {names}"
        self._done = self._total = 0
        self._current = ""
        self._message = ""
        self.busyChanged.emit()
        self.progressChanged.emit()
        root = self._lib.root
        connected = list(self._connected)

        last = [0.0]

        def report(done: int, total: int, name: str) -> None:
            now = time.monotonic()
            if now - last[0] >= 0.1 or done == total:  # at most ~10 updates a second
                last[0] = now
                self._workProgress.emit(done, total, name)

        def run() -> None:
            lines: list[str] = []
            lib = Library.open(root)
            try:
                for d in drives:
                    if self._stop.is_set():
                        break
                    try:
                        if action == "sync":
                            others = [o for o in connected if o.target.id != d.target.id]
                            r = backup.sync(lib, d, other_drives=others, should_stop=self._stop.is_set,
                                            progress=report)
                            lines.append(_sync_summary(d.target.label, r))
                        else:
                            v = backup.verify(lib, d, should_stop=self._stop.is_set, progress=report)
                            lines.append(_verify_summary(d.target.label, v))
                    except backup.NotEnoughSpace as exc:
                        lines.append(f"{d.target.label}: {exc}")
                    except Exception as exc:  # noqa: BLE001 - e.g. the drive was unplugged
                        lines.append(f"{d.target.label}: stopped with an error: {exc}")
            finally:
                lib.close()
                self._workDone.emit("\n".join(lines))

        self._worker = threading.Thread(target=run, name=f"backup-{action}", daemon=True)
        self._worker.start()

    def _on_progress(self, done: int, total: int, name: str) -> None:
        self._done, self._total, self._current = done, total, name.rsplit("/", 1)[-1]
        self.progressChanged.emit()

    def _on_done(self, text: str) -> None:
        self._busy = ""
        self._message = text
        self._lc.reload()  # videos may have moved off the laptop
        self.busyChanged.emit()
        self.progressChanged.emit()
        self.drivesChanged.emit()


def _sync_summary(label: str, r: backup.SyncResult) -> str:
    parts = [f"copied {r.copied:,} files ({backup.human_size(r.bytes_copied)})"]
    if r.adopted:
        parts.append(f"{r.adopted:,} already there")
    if r.removed:
        parts.append(f"{r.removed:,} moved to _Removed")
    if r.offloaded:
        parts.append(f"{r.offloaded:,} videos moved off the laptop")
    text = f"{label}: " + ", ".join(parts) + "."
    if r.stopped:
        text += " Stopped; sync again to continue."
    problems = r.failed + r.unavailable
    if problems:
        text += f" {len(problems)} problem{'s' if len(problems) != 1 else ''}: " + "; ".join(problems[:3])
        if len(problems) > 3:
            text += f"; and {len(problems) - 3} more"
    return text


def _verify_summary(label: str, v: backup.VerifyResult) -> str:
    text = f"{label}: {v.ok:,} files verified"
    if v.missing or v.damaged:
        text += f", {len(v.missing)} missing, {len(v.damaged)} damaged. Sync to copy them again"
    if v.stopped:
        text += " (stopped)"
    return text + f". Checked {datetime.now():%d %b %Y, %H:%M}."
