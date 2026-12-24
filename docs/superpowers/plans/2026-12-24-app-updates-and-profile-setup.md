# App updates and profile setup: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans, task by task.

**Goal:** List and install app updates, uninstall apps, and set a PC up from a profile after showing a plan.

**Architecture:** Package managers gain `outdated()`. The API turns it into update entries that keep their sources on the
server side; a new change job runs upgrade / uninstall for those entries. A new `setup_plan` module compares a profile with
the live system.

**Tech stack:** Python 3.10+, plain JS, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-24-app-updates-and-profile-setup-design.md`

## Global constraints
- Tests never touch a real package manager, registry or installed app.
- Every new interface string exists in `tr` and `en`.
- No version bump, commit, tag or push as part of this work.

## Review focus
- Turkish winget headers, single-space columns, truncated ids: rows still parsed (task 1).
- An app with several sources where the second is installed: that one is upgraded / removed (task 2).
- The check fails or times out: shown as an error, not as "up to date" (task 2).
- An imported profile naming unknown ids or tweaks of another OS: listed as skipped, never run (task 3).
- Confirming a plan that has gone stale: ids no longer in it are ignored (task 3).

### Task 1: `outdated()` per package manager
**Files:** `keystone/pkg/{base,windows,macos,linux}.py`, test `tests/test_updates.py`

**Produces:** `Outdated(source: Source, name: str, installed: str, latest: str)`;
`PackageManager.outdated() -> list[Outdated]` (raises `CheckFailed` when it cannot tell); `lists_app(source) -> bool`;
`change_result(code: int) -> tuple[bool, str]`.

- [x] Failing tests on captured output for each manager, then the implementation.

### Task 2: update list, change job, API
**Files:** `keystone/updates.py` (new), `keystone/jobs.py`, `keystone/api.py`, `keystone/__main__.py`, test `tests/test_updates.py`

**Produces:** `updates.collect(info, managers, custom_apps) -> (entries, failed_labels)`;
`JobManager.change(mode: "upgrade" | "uninstall", entries)`;
API `updates_status()`, `updates_check()`, `updates_install(ids)`, `uninstall_plan(app_id)`, `uninstall(app_id)`; event `updates`.

- [x] Failing tests: right source, unknown id refused, failed check, finished items leave the list, still-installed is a failure.
- [x] Remove the unused upgrade / uninstall branches from the install job.

### Task 3: profile plan and apply
**Files:** `keystone/setup_plan.py` (new), `keystone/api.py`, `keystone/jobs.py`, `keystone/__main__.py`, test `tests/test_setup_plan.py`

**Produces:** `build(info, managers, installed, profile, prefer, backends) -> {"apps", "tweaks"}`;
`capture_tweaks(info, current_ids, backends) -> list[str]`; API `profile_save_tweaks(pid)`, `profile_plan(pid)`,
`profile_apply(pid, apps, tweaks)`; `JobManager.install(..., custom=None)`.

- [x] Failing tests, then the implementation.

### Task 4: interface
**Files:** `keystone/ui/{app.js,i18n.js,styles.css}`, test `tests/test_i18n.py`

- [x] Updates filter, version on cards, uninstall, plan window, save tweaks. Test: both languages have the same keys and
  every key used in `app.js` exists.
- [x] Check in the running app: seven styles, light and dark, narrow window.

### Task 5: README, full test run, review
