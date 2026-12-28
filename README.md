# KeyStone 3

**Back up before you format, set up after. On Windows, macOS and Linux.**

KeyStone gets a freshly installed computer ready from a single screen:

- installs apps silently with the system's own package manager,
- keeps them up to date and uninstalls the ones you no longer want,
- applies operating system tweaks and removes bloatware,
- backs up your settings to one file before a format, encrypted if you want,
- restores that backup on the new system, even if it runs a different OS.

| Calm | Console |
|---|---|
| ![Calm](docs/screenshots/calm.png) | ![Console](docs/screenshots/console.png) |
| **Bold** | **Apple** |
| ![Bold](docs/screenshots/bold.png) | ![Apple](docs/screenshots/apple.png) |

Seven styles are built in (Calm, Console, Bold, Apple, Stone, Flow and Stage) and can be switched under **Settings → Style**. Each has light and dark themes, and the accent colour can be changed separately. The interface is available in English and Turkish.

## Features

### Welcome screen

On startup KeyStone detects the operating system, package managers and privilege level, then checks which catalogue packages work on this machine. The screen follows your chosen style.

![Welcome screen](docs/screenshots/welcome.png)

### Apps: a catalogue of 369 packages

| System | Package manager | In catalogue |
|---|---|---|
| Windows 10/11 | winget (direct download as a fallback) | 336, plus 19 that open the maker's page |
| macOS | Homebrew (cask + formula) | 97 |
| Linux | apt / dnf / pacman / zypper + Flatpak + Snap | 79 |

- **Real app icons:** so you can tell the right program from one with a similar name. Icons are bundled, so they also work offline.
- **Distro detection:** Ubuntu, Mint, Fedora, Arch, EndeavourOS, openSUSE and others are recognised through `/etc/os-release`.
- **One password prompt (Linux):** repository refresh and install run as one privileged command, so pkexec asks once.
- **Linux source preference:** when an app is in both the distro repository and Flathub, a setting decides which one is used.
- **Presets:** Essentials, Developer, Gaming, AI, Hardware, Database.
- **Checked downloads (Windows):** files fetched directly, without winget, must come over HTTPS and arrive whole. Before one is run its digital signature is checked: a file altered after signing is deleted, a missing or unknown signature is noted in the log.
- **Picks up where it stopped:** if the computer restarts in the middle of an install, KeyStone offers to go on with the remaining apps the next time it opens.
- **Install script:** export your selection as a PowerShell or sh script.
- **Updates:** the *Updates* filter lists installed apps with a newer version (old → new) and updates one or all of them. The check runs in the background and nothing is updated until you click. Apps outside the catalogue are listed too; on Linux, system packages are not. If a check fails, KeyStone says so instead of showing "up to date".
- **Uninstall:** from the *Installed* filter or an app's details. The packages that will be removed are named before you confirm.
- **Apps without a package manager (Windows):** apps that only come from GitHub or a website are recognised by their name in Windows' list of installed programs, so a profile does not offer them again. KeyStone does not remove these; use Windows Settings. Portable and unpacked apps are not in that list and still show as not installed.

### System tweaks: on applies instantly, off reverts

![System tweaks](docs/screenshots/tweaks.png)

- **Windows (95):** classic context menu, taskbar "End task", file extensions, telemetry, location services, long paths, hibernation and more.
- **Remove bloatware (Windows):** OneDrive, Copilot, Teams, the new Outlook, Clipchamp and other pre-installed apps. Recall, Widgets and suggested apps are turned off by policy. Store apps can be reinstalled by switching the tweak off, except Microsoft News and Solitaire.
- **macOS (16):** Finder extensions and path bar, no .DS_Store on network or USB drives, Dock delay, fast key repeat, screenshot folder and more.
- **Linux (14):** GNOME dark theme, minimise/maximise buttons, battery percentage, swappiness, weekly SSD TRIM, Flathub, ufw and more.

Each tweak reads the live state, so the switch shows what is actually set on the system.

- **Your own values come back:** before changing a registry, `defaults` or `gsettings` value, KeyStone remembers what was there, and switching the tweak off restores it. Tweaks that run commands or remove apps, the display-off timers, and tweaks switched on with an older version go back to the system default instead.
- **Restore point (Windows):** when KeyStone runs as administrator, it asks Windows for a restore point before tweaks marked as risky. This can be switched off in *Settings*. Windows makes at most one a day and needs System Protection to be on; the log says what happened.

### Startup items (Windows)

An Autoruns-style tab that lists what starts with Windows:

- **Run / RunOnce** keys (HKCU, HKLM, 32-bit), the **Startup folders** and **scheduled tasks** that run at logon or boot. Each can be switched off and on again, using the same setting as Task Manager's *Startup apps* tab, or deleted.
- **Services** that start automatically (and disabled ones), with the start type set to Automatic, Manual or Disabled. Services Windows needs, or that another auto-start service depends on, are protected and cannot be changed.
- **Logon points**, read-only: Winlogon `Shell` / `Userinit`, `AppInit_DLLs`, Image File Execution Options debuggers and Active Setup. Values that differ from the default are flagged.
- **Publisher and signature** for the file an entry really runs (the DLL behind `rundll32`, the script behind `wscript`, the `ServiceDll` behind `svchost`). *Hide Microsoft entries* only hides entries whose signature is valid and issued to Microsoft Corporation; anything that cannot be checked stays visible.
- **Snapshots:** save the list and later see what was added, changed or removed.
- **Open location** in Explorer or Registry Editor, and **VirusTotal**: a link that opens the file's page (the hash is computed locally and nothing is sent), or, once you switch it on under *Settings* and add your own API key, a direct lookup that sends only the file's SHA-256, never the file.

Drivers, codecs, shell extensions, Boot Execute, LSA / Winsock / print providers, WMI, Office and Internet Explorer add-ins, and Store-app start-up tasks are not covered.

### Operating systems

Links to the official download pages of Windows, macOS, Linux distributions and ChromeOS Flex, and to tools that write them to a USB stick. **Verify hash** calculates the hash of a downloaded file and compares it with the one the maker publishes, or with a second file.

### Back up and move

![Back up and move](docs/screenshots/backup.png)

| Item | Description | Restores on |
|---|---|---|
| Installed apps | Reinstalled with their equivalents on the other system. Apps outside the catalogue (winget, Homebrew casks, Flatpak, Snap) are reinstalled where the same package manager exists (you choose which; runtimes start unticked) and listed by name where it does not; apt, dnf, pacman and zypper packages outside the catalogue are not | Any OS |
| All app settings | Settings files of every app found (AppData, Application Support, `~/.config`, dot folders) and, on Windows, its registry settings. Apps can be picked one by one; caches, program files, Microsoft Store apps and browser profiles are left out | Same OS |
| Browser bookmarks | Chrome, Edge, Brave, Vivaldi, Opera, Arc, Firefox, plus one HTML file any browser can import | Any OS |
| Wi-Fi networks | Network name, security type and password (netsh / nmcli / networksetup). On Windows some passwords can only be read as administrator; the log names the ones that are missing | Any OS |
| Device drivers | Third-party drivers, exported with DISM and reinstalled with pnputil (needs admin; not selected by default) | Windows only |
| Code editors | VS Code, Cursor, VSCodium, Windsurf settings and extensions | Any OS |
| Git and SSH | `.gitconfig`, `~/.ssh` (file permissions preserved) | Any OS |
| Shell and terminal | zsh/bash/fish, Neovim, tmux and more, or PowerShell and Windows Terminal | Same family |
| Windows settings | Theme, mouse, keyboard layouts, languages, sounds, notifications, touchpad, clipboard, privacy, Explorer | Windows only |
| Taskbar and Start | Pinned apps, taskbar position | Windows only |
| Power plan | Display and sleep timers, lid and power button, processor limits | Windows only |
| Network drives and proxy | Mapped drives and proxy settings, without passwords | Windows only |
| Scheduled tasks | Your own Task Scheduler tasks; existing ones are never replaced | Windows only |
| Environment variables | The user PATH is merged, not overwritten | Windows |
| Desktop settings | GNOME dconf / macOS Dock and Finder | Same OS |
| Fonts | Fonts installed by the user | Any OS |
| Tweaks | KeyStone tweaks that are switched on | Same OS |

- **File format:** a backup is a single `.ksbak` file (zip + manifest). With a password it is encrypted with AES-256-GCM, using a key derived from the password with scrypt. A wrong password or a corrupted or truncated file is always detected.
- **Existing files are kept:** restore never overwrites a file. The old version is saved as `*.keystone-old`.
- **Sign-ins are not carried over:** passwords and sessions that Windows encrypts for your account cannot be opened after a format, so some apps will ask you to sign in again.
- **Not on the disk you format:** KeyStone warns when the target folder is on the system disk, because a format would erase the backup too.
- **Automatic backup:** daily, weekly or monthly while KeyStone is open, into an `auto` folder. Nobody is there to type a password, so these are not encrypted and only hold items without secrets: the app list, tweaks, bookmarks, fonts, Windows settings, taskbar, power plan, wallpaper, startup programs and the hosts file. They do not replace a full backup before a format.
- **Preview first:** before restoring, you see what will be restored and which app maps to what, for example IINA for PotPlayer or Keka for WinRAR.

### Profiles

Each profile keeps its own selection of apps, tweaks and backup items. App ids are platform independent, so a profile works on every OS. Profiles can be exported and imported as `.ksprofile` files. KeyStone 2.x profiles are migrated automatically on first launch.

- **Save current tweaks** stores the tweaks that are on right now in the profile. The two display-off timers are left out, because a profile keeps on/off and not the chosen time.
- **Apply this profile** sets a computer up in one go. It first shows a plan: the apps that will be installed and where they come from, the tweaks that will be switched on, what is already in place and what is not possible on this system. Untick anything you do not want. Risky tweaks start unticked, and tweaks that need administrator rights are never attempted without them.

![Settings](docs/screenshots/settings.png)

### Troubleshooting

Every job writes a log on your computer (**Settings → Troubleshooting**). *Save report* collects system details and the latest logs in one text file for a bug report, with your user and computer names taken out. Nothing is sent anywhere.

## Installation

Download the file for your system from the [Releases](../../releases) page:

- **Windows:** `KeyStone-<version>-windows-x64.exe`. Requires *App Installer* (winget) from the Microsoft Store.
  The file is not signed yet, so SmartScreen may warn about it.
- **macOS:** `KeyStone-<version>-macos-arm64.zip` (Apple silicon). Install Homebrew first from <https://brew.sh> if you do not have it. The app is unsigned, so right-click it in Finder and choose **Open** the first time.
- **Linux:** `keystone-<version>-linux-x64`. Make it executable with `chmod +x` and run it. The native window needs WebKitGTK (`gir1.2-webkit2-4.1`); without it, KeyStone opens in your browser instead.

Since 3.3.0 each release also has a `SHA256SUMS.txt` to check the download against.

### Run from source

```bash
python -m pip install -e ".[gui]"      # Python 3.10+
python -m keystone                     # native window
python -m keystone --serve             # in the browser (127.0.0.1, with a one-time token)
```

On Linux the native window also needs `sudo apt install python3-gi gir1.2-webkit2-4.1`, or your distro's equivalent.

### Command line

Everything also works without the interface when run from source:

```bash
keystone info                                    # detected system and package managers
keystone list --installed
keystone install vscode git firefox
keystone update                                  # list app updates
keystone update --all                            # or: keystone update git vscode
keystone profile Developer install
keystone profile Developer apply --plan          # apps and tweaks; without --plan it applies them (risky tweaks are skipped)
keystone backup -o /media/usb --password         # encrypted backup
keystone restore backup.ksbak --password --plan  # only show what would happen
keystone tweaks apply show_file_extensions dark_mode
```

## Architecture

```
keystone/
  core/        system detection, paths, process running (cancel + elevation)
  pkg/         winget · brew · apt · dnf · pacman · zypper · flatpak · snap + resolver
  tweaks/      declarative tweak engine (registry / defaults / gsettings / files / commands)
  backup/      .ksbak archive, streaming encryption, backup items
  data/        catalog.json: single source, package ids per platform
  ui/          HTML/CSS/JS interface (no build step), 7 styles × light/dark, TR/EN
  api.py       the one surface the interface calls
  updates.py   which installed apps have a newer version
  setup_plan.py  compares a profile with this computer
  jobs.py      job queue + live event stream
  records.py   job logs on disk, unfinished installs
  app.py       pywebview window (WebView2 / WKWebView / WebKitGTK)
  server.py    browser mode (127.0.0.1 only, Host check, token required)
```

- **Why pywebview:** no browser is bundled as in Electron; each OS's own web engine is used. The file stays small, the app starts fast and the Python logic from 2.x could be reused.
- **Why no build step:** the interface is plain HTML/CSS/JS, so developing or building it does not need Node.js.

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest            # tests never touch a real package manager
python tools/build.py       # single-file build for this OS
python tools/fetch_icons.py # refresh bundled app icons after catalogue changes
python tools/check_catalog.py # find packages and links that are gone (goes online)
```

When a `v*` tag is pushed, GitHub Actions:

1. runs the tests on Windows, macOS and Ubuntu,
2. produces three builds (Windows x64, macOS arm64, Linux x64),
3. attaches them to a GitHub release, with their SHA-256 checksums.

The Windows build is signed when the repository has the secrets `WINDOWS_CERT_PFX` (a base64-encoded .pfx) and `WINDOWS_CERT_PASSWORD`; without them that step is skipped.

## License

MIT
