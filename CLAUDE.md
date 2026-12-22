# Photo Library — project brief for Claude Code

A local Windows desktop app that turns ~196 GB of unsorted family photos and videos into one searchable, tagged library, with backups on two external drives. **No cloud, ever.**

- Design spec (living doc): https://claude.ai/artifact/QMmht2CdfTh5nmTXHGq1Fd
- UI mockups: https://claude.ai/artifact/NZikKEWkKGo7xY21q93BxZ

---

## 1. Non-negotiable safety rules

These are photos that can't be replaced. Every change to files on disk must follow these rules.

1. **Never delete a user file.** Duplicates go to `Inbox\Duplicates\`; removed items go to `Removed\` on the backup drives. The user empties these by hand.
2. **Dry run first.** Every import produces a report the user approves before any file moves.
3. **Every move is logged** in the `moves` table (undo log), so a whole import can be reversed.
4. **Verify after every move or copy:** check the size, plus the SHA-1 hash for backup copies.
5. **Nothing leaves the laptop.** Every photo and video stays in the laptop library; the backup drives hold copies. (Video offload was removed on 2026-12-21: there are few videos, and it was the only feature that deleted the last laptop copy.)
6. **Tests never touch real photos.** Use generated sample files in a temp folder (see §10).
7. Moves on the same volume use `os.replace`. Moves across volumes: copy, verify, then delete the source.

---

## 2. Decisions already made

| Topic | Decision |
| --- | --- |
| Language / UI | Python 3.12+, PySide6, **Qt Quick (QML)** with the `FluentWinUI3` style (Qt ≥ 6.8), dark theme by default |
| Organizing | Files are **moved** from the dump folder into the library, not copied |
| Folder layout | One `PhotosLibrary\` collection folder holds the program and one folder per library (`Home\`, `Prajakta Mobile\`, …); photos in each library's flat `Photos\YYYY\YYYY-MM\` |
| Tags | Original folder names become tags automatically, plus manual tags |
| People tags | Manual in v1; offline face grouping in v2 |
| Storage | **Laptop = all photos and videos. Two external drives = a full copy each.** Nothing is ever offloaded from the laptop |
| Paths | A library is its folder; Inbox and backup drives are configurable in Settings; nothing hard-coded |
| Backup drives | Up to 2 targets, identified by an ID file, not by drive letter |

---

## 3. Sources of the photos

| Source | Files | Notes |
| --- | --- | --- |
| Sony a6100 | `DSC01234.JPG`, a few `DSC01234.ARW`, videos `C0001.MP4` with sidecar `C0001M01.XML` | Mostly single JPGs. The counter restarts after 9999 and on new cards, so original names repeat. Video dates may only be in the XML sidecar |
| WhatsApp | `IMG-20210304-WA0012.jpg`, `VID-20210304-WA0003.mp4` | EXIF is stripped. The date comes from the file name (the day received). Auto-tag `WhatsApp` |
| Phone camera | `IMG_20191027_183205.jpg`, `PXL_…`, HEIC | EXIF first, file name as fallback |
| Screenshots | `Screenshot_…png` | Auto-tag `Screenshot` |

Supported extensions: photos `jpg jpeg heic heif png webp arw cr2 cr3 nef dng`; videos `mp4 mov avi mts m2ts 3gp mkv`. Skip junk: `Thumbs.db desktop.ini .DS_Store`, `.trashes`, `.thumbnails`, and the a6100's `M4ROOT` metadata files other than the clip XMLs.

---

## 4. Library layout on disk

```
PhotosLibrary\                     # the collection: the program plus one folder per library
  PhotosLibrary.exe                # the app (opens the library picker)
  photolib.exe                     # the command line
  PhotosLibrary.ini                # app-wide settings (last library opened)
  _app\                            # program files, exiftool, ffmpeg, QML cache
  Home\                            # a library (a new library = a new folder)
    Inbox\                         # user drops folders here; the app empties it
      Duplicates\
    Photos\
      2019\2019-10\
        20191027_183205.jpg
        20191027_183205.arw          # RAW shares its JPG's name
        20191027_183205_2.jpg        # 2nd shot in the same second
      2021\2021-03\
        20210304_WA0012.jpg          # WhatsApp: date only + WA counter
      Undated\
    Prints\                        # print exports (copies)
    .photoapp\
      library.db                    # SQLite (WAL)
      library.lock
      thumbs\                       # grid thumbnails (cache, rebuildable)
      previews\                     # video poster frames (cache)
  Prajakta Mobile\                 # another library, same layout

<drive>\PhotosLibrary\             # a clone of the collection, one per backup drive
  PhotosLibrary.exe, photolib.exe, _app\   # copied by sync (built app only)
  Home\
    Photos\                        # full copy of the library's photos
    .photoapp\library.db           # checked copy of the database, plus thumbs\ and previews\
    Removed\                       # drive copies of items removed on the laptop
    .backup\drive-id               # the drive's UUID; this folder marks a backup copy
    .backup\DatabaseHistory\       # previous database copies (last 10)
```

A library folder that contains `.backup\` is a backup copy: the app opens it **view only** (browse and search; no import, tagging, printing or sync). The app can be started from the drive.

### Naming rules
- Normal: `YYYYMMDD_HHMMSS.ext`. A clash adds `_2`, `_3`, …
- WhatsApp: `YYYYMMDD_WA####.ext`
- RAW + JPG pair: same stem, different extension; shown as **one item** in the UI
- Extensions lower-case
- The original file name and the original relative path are stored in the DB and are searchable

---

## 5. Import pipeline

1. **Scan** the dump folder recursively (`os.scandir`), skipping junk.
2. **Find the date**, best source first, and store `date_source` and `date_confidence`:
   1. EXIF `DateTimeOriginal` (photos, RAW)
   2. Video metadata (QuickTime CreateDate), then the a6100 XML sidecar
   3. A date in the file name (regexes for `IMG_YYYYMMDD_HHMMSS`, `IMG-YYYYMMDD-WA`, `PXL_`, `Screenshot_`, etc.)
   4. A date in the folder name (`2019 Diwali`, `Oct 2019 Goa`)
   5. File modified time → `low` confidence
   6. Nothing found → `Undated\`
3. **Detect duplicates:** group by size, then SHA-1. An exact duplicate is not imported again, but its folder-name tags are added to the existing item. The file goes to `Inbox\Duplicates\`.
4. **Pair RAW + JPG** that share a stem and timestamp.
5. **Make tags from the folder path.** `Family\2019 Diwali\Pune` → `Family`, `Diwali`, `Pune`. Strip years and dates from names. Drop names on the ignore list (default: `DCIM`, `100MSDCF`, `Camera`, `New folder`, `Photos`, `WhatsApp Images`, `WhatsApp Video`, `Pictures`, `Images`, `Misc`). The list is user-editable. Match tags case-insensitively and suggest merges for near-identical names (`diwali 2019` / `Diwali` / `DIWALI pics`).
6. **Detect the camera clock offset** (nice-to-have): compare camera vs. phone timestamps within the same source folder, and suggest a shift per folder.
7. **Dry-run report:** totals, files per month, duplicates, undated files, low-confidence dates, proposed tags with counts, merge suggestions.
8. **Move** after approval: write the undo log, verify each file, insert into the DB. Make it resumable: an interrupted import continues where it stopped.
9. Generate thumbnails in the background after the move, so the app is usable immediately. On every start the app also makes any thumbnails still missing (newest first, a few threads), so an interrupted warm-up finishes by itself.

Use worker processes (`multiprocessing` / `concurrent.futures.ProcessPoolExecutor`) for hashing and metadata. Expect the first full import to take 1 to 3 hours: show progress and allow pause and resume.

---

## 6. Tags and search

- Tag kinds: `event`, `people`, `place`, `other`, plus automatic `source` tags (`WhatsApp`, `Screenshot`, `Camera`, `Phone`).
- `item_tags.source`: `folder` | `manual` | `ai` | `auto`.
- Search combines tags with AND (`Shreyas Diwali`). Filters: date range, year, photo or video, source, untagged only.
- Sort: date taken (default, newest first), date added, file name.
- Saved searches work as smart albums.
- Bulk tagging: select items → press **T** → tag input with autocomplete.
- Rename and merge tags in one place.
- Later: write tags into the files as XMP keywords.

---

## 7. Backup sync

- Each drive is identified by `.backup\drive-id` (a UUID) in the library's folder on the drive (`<drive>\PhotosLibrary\<library>\`). Never by drive letter. Sync is per library.
- Sync runs when a known drive is plugged in (prompt), or when the user presses *Sync now*.
- Sync copies items that are missing or changed on that drive, verifies each copy's SHA-1, and records it in `backup_files`. Then it copies `library.db` to the drive, only if the copy passes `PRAGMA integrity_check`. The previous copy moves to `.backup\DatabaseHistory\` (the last 10 are kept). The thumbnail caches and (built app only) the program are copied too, so the drive can be browsed on its own.
- Before starting, check free space. If there isn't enough, stop and report how much is needed.
- A deletion on the laptop is **never** propagated as a delete: the drive's copy moves to `Removed\`, and each such move is logged in `Removed\removed-log.txt`.
- **No offload:** sync never removes anything from the laptop. If a library file is missing or changed on the laptop, sync reports it and leaves that file's drive copy untouched.
- *Verify backup*: re-hash every file on a drive.
- Warn when a drive's last sync is more than 60 days old.

---

## 8. UI (match the mockups)

Qt Quick / QML, `FluentWinUI3` style, dark theme, accent `#60cdff`. Font: Segoe UI Variable.

| Screen | Contents |
| --- | --- |
| **Timeline** (home) | Sidebar (Timeline, Albums, People, Places, Videos, smart albums, *Import from dump* button, backup status for Drive A/B). Top bar: tag search with chips, All/Photos/Videos, source filter (WhatsApp hideable), sort. Photo grid grouped under month headers. Year scrubber on the right. Floating bar for selected items: *Add tags / Add to album / Show in folder* |
| **Albums** | Tabs All / Events / People / Places / Other; cards with a 3-photo cover, name, count, kind |
| **Viewer** | Large photo or video, prev/next, a filmstrip, and an info panel: tags (+ add), details (date, date source, camera, size, original name), *Stored on* (laptop / Drive A / Drive B) |
| **Import** | Steps Scan → Review → Move; summary counts; tag list with checkboxes, rename, merge suggestion; ignore list; camera-clock fix; *Move N files* |
| **Backup** | Drives (add, rename), sync now, verify, progress and result |
| **Settings** (own page, Ctrl+,) | Library name and folder, Switch library; Inbox and print folders; ignore list; folder-name rules |
| **Saving** (every page) | Nothing saves on Enter alone or by leaving a box: each edit box has a Save / Add button (Enter presses it) and Cancel/Esc where it can be undone. After saving, a "✓ Saved" line appears beside it and a toast says what changed; a refused change shows why, in yellow, and keeps the text. Renames open a small box with Save / Cancel |
| **Progress** | Scorecard: tagged/untagged overall, by year, by source, by album; every row opens exactly the photos it counts |
| **Navigation** (every page) | Back/Forward (Alt+←/→, mouse side buttons) over pages, albums and searches; breadcrumb (`Home › People › Aai`); **Ctrl+K** Go to (pages, albums, years, months, smart albums, actions); Ctrl+1…9 pages; F1 shortcuts; viewer tags open their album, *Show in timeline* |

Performance: the grid must scroll smoothly with 50,000+ items. Use `GridView` with a `QAbstractListModel` backed by SQLite, thumbnails loaded asynchronously through a `QQuickAsyncImageProvider`, and a thumbnail cache on disk.

---

## 9. Tech stack

| Job | Library |
| --- | --- |
| UI | PySide6 ≥ 6.8, QML, `QtQuick.Controls.FluentWinUI3` |
| Metadata (photos, RAW, video) | ExifTool via `pyexiftool` (bundle `exiftool.exe`) |
| Thumbnails | Pillow + `pillow-heif`; RAW → embedded preview via ExifTool or `rawpy` |
| Video posters | `ffmpeg` (bundled), one frame at 1 s |
| DB | `sqlite3`, WAL mode |
| Packaging | PyInstaller (one-folder build) |
| Tests | `pytest` |

### Database tables
- `items(id, rel_path, filename, original_name, original_relpath, kind[photo|raw|video], taken_at, date_source, date_confidence, size, sha1, width, height, duration, camera, source, paired_raw_id, on_laptop, added_at, deleted_at)` (`on_laptop` is a leftover from the removed video offload: always 1, unused)
- `tags(id, name UNIQUE COLLATE NOCASE, kind)`
- `item_tags(item_id, tag_id, source)`
- `saved_searches(id, name, query_json)`
- `imports(id, started_at, finished_at, dump_path, file_count, status)`
- `moves(id, import_id, from_path, to_path, sha1, moved_at, undone_at)`
- `backup_targets(id, drive_uuid, label, last_sync_at)`
- `backup_files(target_id, item_id, sha1, copied_at, verified_at)`
- `settings(key, value)`
- `tag_ignore(name)`
- `tag_rules(name, tag)`: folder-name rules ("Diwali pics" → "Diwali"), applied to folder tags at import. Made when a tag is renamed or merged (import review or Manage tags), listed and editable in Settings

---

## 10. Suggested repo structure

```
photolib/
  core/        config.py, db.py, scanner.py, dates.py, hashing.py,
               tags.py, importer.py, backup.py, thumbs.py, metadata.py
  cli.py       # milestone 1 entry point
  ui/          main.py, models.py, image_provider.py, qml/*.qml
tests/
  fixtures/    # generator that makes sample JPG/MP4/WhatsApp-named files with set EXIF dates
vendor/        # exiftool.exe, ffmpeg.exe (git-ignored, with a download script)
```

---

## 11. Milestones

1. **Import engine (CLI)** ← *start here*
   `python -m photolib.cli scan <dump>` (dry-run report), `import <dump> --library <path>`, `undo <import_id>`. Dates, duplicates, RAW pairing, folder tags, ignore list, SQLite, undo log. Fully tested with generated fixtures, then run on a **copied** folder of ~2,000 real photos.
2. **Browse UI:** main window, timeline grid, thumbnails, viewer, info panel.
3. **Tags, albums, search:** tag editor, bulk tagging, rename/merge, albums, combined search, saved searches.
4. **Backup:** drive IDs, sync, verify, `Removed\`, drive-plugged-in prompt.
5. **Polish and package:** import screen in the UI, settings, PyInstaller build.
6. **Print queue:** pick photos for lab prints, export them to one folder, and track what has been printed (see §13).

v2: offline face grouping, XMP write-back, near-duplicate detection (burst shots), a map view if GPS exists.

## 12. Open question
- Has the a6100 clock always been set to India time? The import report should flag suspicious offsets (step 5.6), so this can be answered from real data.

## 13. Milestone 6 — Print queue (lab prints for albums)

Goal: pick photos for albums, copy them into one folder for the lab, and remember what has been printed. The print size is chosen at the lab, not in the app.

### Print state (per item)
| State | Meaning | Set by |
|---|---|---|
| `none` | Never queued | default |
| `queued` | Picked for printing | **P** key / *Add to print* |
| `exported` | Copied to the Prints folder | *Export* |
| `printed` | Prints collected | *Mark exported as printed* |

- Re-adding a printed photo shows "Printed on <date>. Add again?" It is allowed, for extra copies.
- Videos can't be queued.

### Selecting
- **P** toggles the current or selected photos in the queue (grid, viewer, pick mode).
- A printer badge on tiles: outline = queued, filled = printed.
- **Pick mode**: full screen, keyboard only (P = add, ←/→ = next/prev, Esc = exit).
- Filters: *Not printed yet*, *In queue*, *Printed*. Combine them with the year filter to work year by year.

### Print queue page (sidebar item, with count)
- Queued photos, with a warning on low-resolution ones (long side under 1200 px, typically old WhatsApp images).
- *Export* button.
- *Mark exported as printed* button (shown when any photos are exported).

### Export
The destination is a setting (default `<library>\Prints\`), one flat folder:
```
Prints\
  20191027_183205.jpg
  20191027_184501.jpg
  20210304_WA0012.jpg
```
- Copies only; originals are never touched.
- Each file: JPEG quality 95, sRGB, rotation applied to the pixels (lab machines may ignore the rotation tag), HEIC/RAW converted. No cropping.
- Exported photos move from `queued` to `exported`, and the queue empties.
- A new export adds to the same folder.

### After the lab
- *Mark exported as printed* → all `exported` photos become `printed`, with `printed_at` = today.
- Then offer to empty the Prints folder. It holds copies only, but ask first.

### Database
- `print_items(id, item_id, status, added_at, exported_at, printed_at, export_path)`: one row per time a photo is printed, so reprints keep their own history. `export_path` is the file name written in the Prints folder; emptying the folder deletes only those files.

### Tests
- Queue → export → mark printed → re-add shows the warning.
- Rotation applied; HEIC and RAW converted to JPEG; sRGB output.
- Originals unchanged after export (hash before == hash after).
- Videos rejected.

## Working conventions
- Several libraries per computer (e.g. one per family member): each library is a folder in the `PhotosLibrary\` collection; its name is the folder name. Without `--library` the app shows the libraries of its collection (the built app's own folder; `--collection` when run from source) and remembers the last one opened. The sidebar's library button switches library in the same window. Everything about a library lives in its own database.
- **Self-contained folder:** nothing is stored outside `PhotosLibrary\`: no registry entries (no default `QSettings()`), no environment variables, nothing in AppData. App-wide settings go in `PhotosLibrary.ini` beside the exe (by folder name, never an absolute path); everything else in the library's own database.
- One program per library at a time: the app and every CLI command hold an OS lock on `.photoapp\library.lock` (released automatically if the process dies).
- Files moved into `Photos\` lose the read-only flag (common on files from cards and CDs); files set aside in `Duplicates\` keep it.
- Tests never use the real settings store: `tests/conftest.py` sends every `QSettings()` to a temp .ini.
- Windows 11 is the target; use `pathlib` everywhere and handle long paths and non-ASCII (Marathi) folder names.
- Small, reviewed commits per milestone step; type hints; `pytest` must pass before each commit.
- Ask before adding any dependency not listed above.
