# Wide settings backup and visible version

**Why:** after a format, Windows and the installed apps should come back with their old settings, and it should be
obvious which KeyStone version is running or was downloaded. Approved on 2026-12-19.

## Approaches considered

| Way | Trade-off |
|---|---|
| Keep extending the hand-written app list | Precise, but always misses apps nobody listed |
| Copy AppData whole | Complete, but ~56 GB on a real PC, mostly caches and binaries |
| **Sweep AppData and `HKCU\Software`, keep only settings files** (chosen) | Finds every app; ~185 MB or less before compression. Unusual formats can be missed |

## Design

1. **`all_apps` item** (`backup/items/appdata.py`), Windows, macOS and Linux, restored on the same OS, sensitive, on by default.
   - Groups sources by app name, so each app is one tickable part.
   - Files are stored as `files/<root token>/<relative path>` and resolved against the *target* machine's folders.
   - Prunes caches and links; caps file and app size; anything a `TreeItem` already owns is left to that item.
   - SQLite databases are stored with their write-ahead log merged in.
   - Detection has one overall deadline. Apps not measured in time stay in the list.
2. **More Windows settings:** more registry areas with readable names, plus items for the taskbar and Start pins, network
   drives and proxy, the power plan and the user's own scheduled tasks.
   - `powercfg /export` needs admin, so plan values are read with `powercfg /query` and only differences are written back.
   - Scheduled tasks: updater tasks and tasks tied to an account SID are left out; existing tasks are never replaced.
3. **Version in the app:** next to the logo, in the window title and on the welcome screen, all from `__version__`.
4. **Versioned downloads:** `KeyStone-<v>-windows-x64.exe`, `KeyStone-<v>-macos-arm64.zip`, `keystone-<v>-linux-x64`.
   - The unversioned names stay in each release: 3.2.6 and 3.2.7 look for exactly those when updating themselves.
   - A self-update renames the executable when its name contains the old version (shortcuts to the old name break).

## Not covered

- Saved passwords and sign-ins that Windows encrypts for the account (DPAPI) do not survive a format.
- Microsoft Store app data (`AppData\Local\Packages`) and browser settings beyond bookmarks.
- No release is made as part of this work.

## Tasks

- [x] `appdata.py` and tests: round trip to another user folder, pruning, size caps, parts, owned paths, SQLite + WAL, locked file, deadline
- [x] Windows items and tests: existing task kept, SID rewritten, only changed power values written, proxy values
- [x] Version in sidebar, title and welcome screen
- [x] Asset names, updater, workflow, README and tests: new name preferred, old name accepted, rename on update, rollback
- [x] Full test run, read-only detection and backup on a real PC, interface check in all styles
