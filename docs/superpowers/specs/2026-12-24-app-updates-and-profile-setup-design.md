# App updates, uninstall and one-click profile setup

**Why:** KeyStone is only opened on format day. Keeping apps up to date, removing them, and setting a PC up from a
profile in one go give it a reason to be opened in between. Scope approved on 2026-12-24.

Measured on a real PC: 20 updates pending (17 catalogue apps, 3 outside it), about 10 s to check.

## Approaches considered

| Way | Trade-off |
|---|---|
| Switch on the unused `upgrade` / `uninstall` branches of the install job | Little code, but they pick the *first* catalogue source, not the installed one, and count "no applicable update" as success |
| Let the interface pass raw package ids | Covers apps outside the catalogue, but any caller could then name any package |
| **A separate change job fed only from what KeyStone itself found** (chosen) | Right source every time, nothing to validate from outside. A little more code; the unused branches go away |

## Design

### Updates
1. Each package manager answers "what is outdated": package key, name, installed and available version.
2. The check runs in the background after the installed-apps scan and again after every job. It never delays start-up.
3. Winget prints a localised table whose columns can be one space apart. Rows are matched against the exact ids from
   `winget export`, never against header words.
4. Apps outside the catalogue are listed too, for managers whose packages are apps (winget, casks, Flatpak, Snap).
   For apt, dnf, pacman, zypper and brew formulae only catalogue apps are shown, otherwise the list fills with libraries.
5. Nothing is updated without a click: one app, or all.
6. A failed check says so. It is never shown as "everything is up to date".
7. An update counts as done only when the manager says it was installed. "No applicable update" is a failure with a reason.

### Uninstall
1. Only for catalogue apps detected as installed. The confirmation names the packages that will be removed.
2. Every installed source of the app is removed, then the installed list is read again; still present means failed.

### Profile setup
1. **Save current tweaks** stores the tweaks that are on now. Ids of other systems already in the profile are kept.
   The two display-off timers are left out: a profile stores on/off, not their chosen duration.
2. **Apply this profile** first shows a plan: apps to install (with their source), equivalents on this system, apps already
   installed, tweaks to switch on, tweaks already on, and what cannot be done here with the reason.
3. Everything that will change has a checkbox. Risky tweaks are marked with their warning and start unticked.
4. Tweaks that need admin are not attempted without it; the plan offers to restart as administrator.
5. On confirmation the plan is worked out again and only ids still in it are used. Tweaks run first, then installs, in the
   existing job queue.
6. A profile's own GitHub apps are used even when another profile is active.

### Interface and command line
- Turkish and English; all seven styles, light and dark.
- `keystone update [ID...] [--all]` and `keystone profile NAME apply [--plan]`. Risky tweaks are skipped there and named.

## Not covered
- Scheduled backups, restoring apps outside the catalogue, package search, job history (later rounds).
- Automatic updates without a click.
- On Arch, updating one app updates the system, because partial upgrades are unsupported there (as installs already do).
