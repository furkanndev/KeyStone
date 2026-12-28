"use strict";
const test = require("node:test"), assert = require("node:assert/strict");
const { start, DEFAULTS } = require("./harness.js");

test("every page draws without an error", async () => {
  const ui = await start();
  for (const v of ["apps", "tweaks", "startup", "os", "backup", "profiles", "settings"]) {
    await ui.click({ nav: v });
    assert.match(ui.html(), /class="page/, v);
    assert.doesNotMatch(ui.html(), /undefined|\[object Object\]|NaN/, v);
  }
});

test("a backup on the disk to be formatted warns and asks before it starts", async () => {
  const ui = await start();
  await ui.click({ nav: "backup" });
  assert.ok(ui.html().includes(ui.i18n.en.bk_disk_warn));
  await ui.click({ act: "start-backup" });
  assert.equal(ui.called("backup_start").length, 0);
  await ui.click({ mres: "0" });
  assert.equal(ui.called("backup_start").length, 0);
  await ui.click({ act: "start-backup" });
  await ui.click({ mres: "1" });
  assert.equal(ui.called("backup_start").length, 1);
});

test("a backup on another disk starts straight away", async () => {
  const ui = await start({ backup_target: { path: "E:\\", system_disk: false } });
  await ui.click({ nav: "backup" });
  assert.ok(!ui.html().includes(ui.i18n.en.bk_disk_warn));
  await ui.click({ act: "start-backup" });
  assert.equal(ui.called("backup_start").length, 1);
});

test("the restore preview names the apps that have to be installed by hand, safely", async () => {
  const ui = await start({
    list_backups: [{ path: "E:\\a.ksbak", name: "a.ksbak", size: 1, mtime: 1, encrypted: false }],
    restore_plan: { ok: true, manifest: { created: "2026-01-01", host: { os: "windows" } }, items: [{ id: "apps", name: { en: "Apps" }, compatible: true }], apps: [], extra: [
      { pm: "winget", id: "Acme.<b>Tool", kind: "", action: "install", part: false },
      { pm: "winget", id: "Microsoft.UI.Xaml", kind: "", action: "install", part: true }, { pm: "brew", id: "rare", kind: "cask", action: "skip" }] },
  });
  await ui.click({ nav: "backup" });
  await ui.click({ bmode: "restore" });
  await ui.click({ rpick: "E:\\a.ksbak" });
  if (!ui.called("restore_plan").length) await ui.click({ act: "analyze" });
  const part = ui.html().split('id="rextra"')[1];
  assert.match(part, /Acme\.&lt;b&gt;Tool/);
  assert.ok(part.includes(ui.i18n.en.a_manual));
  assert.match(part, /data-rextra="winget:Acme[^>]* checked/);
  assert.doesNotMatch(part, /data-rextra="winget:Microsoft.UI.Xaml"[^>]* checked/);
  await ui.click({ act: "start-restore" });
  assert.deepEqual(ui.called("restore_start")[0][4], ["winget:Acme.<b>Tool"]);
});

const LEFT = { interrupted: [{ id: "git", name: "Git" }, { id: "vlc", name: "VLC" }] };

test("an interrupted install goes on only when asked to", async () => {
  const ui = await start(LEFT);
  assert.match(ui.html("#modal"), /Git, VLC/);
  assert.equal(ui.called("interrupted_resume").length, 0);
  await ui.click({ mres: "1" });
  assert.deepEqual(ui.called("interrupted_resume"), [["interrupted_resume", true]]);
});

test("cancelling forgets it, closing the dialog keeps it for next time", async () => {
  const no = await start(LEFT);
  await no.click({ mres: "0" });
  assert.deepEqual(no.called("interrupted_resume"), [["interrupted_resume", false]]);
  const later = await start(LEFT);
  await later.dismiss();
  assert.equal(later.called("interrupted_resume").length, 0);
});

test("settings show the automatic backup interval and save a report", async () => {
  const ui = await start({ error_report: { name: "r.txt", text: "log <x>" } });
  await ui.click({ nav: "settings" });
  assert.match(ui.html(), /data-bk-every="7" aria-pressed="true"/);
  await ui.click({ act: "save-report" });
  assert.match(ui.html("#modal"), /log &lt;x&gt;/);
});

test("a finished job with a failed app is reported as failed", async () => {
  const ui = await start();
  const job = { id: "j", kind: "install", title: "install", progress: 0, items: [{ id: "git", name: "Git", state: "running", note: "" }] };
  await ui.emit({ type: "job", job: { ...job, state: "running" } });
  await ui.emit({ type: "job", job: { ...job, state: "done", progress: 1, items: [{ ...job.items[0], state: "failed", note: "signature" }] } });
  assert.ok(ui.html("#dock").includes(ui.i18n.en.js_failed));
  assert.match(ui.html("#modal"), /Git/);
});

test("two quick changes to a profile are both saved", async () => {
  const pkg = { id: "git", name: "Git", name_tr: "Git", category: "dev", desc: { en: "" }, presets: ["essential"], sources: [], platforms: [], status: "available" };
  const boot = JSON.parse(JSON.stringify(DEFAULTS.bootstrap));
  boot.presets = ["essential"];
  const ui = await start({ bootstrap: boot, get_catalog: { packages: [pkg], scanning: false }, profile_update: {} });
  await ui.click({ preset: "essential" });
  await ui.click({ nav: "backup" });
  await ui.change({ bitem: "fonts" }, false);
  await ui.runTimers();
  const saved = Object.assign({}, ...ui.called("profile_update").map((c) => c[2]));
  assert.deepEqual(saved.apps, ["git"]);
  assert.ok(saved.backup);
});

test("unticking the last backup item leaves nothing ticked", async () => {
  const ui = await start({ profile_update: {} });
  await ui.click({ nav: "backup" });
  assert.match(ui.html(), /data-bitem="fonts" checked/);
  await ui.change({ bitem: "fonts" }, false);
  assert.doesNotMatch(ui.html(), /data-bitem="fonts" checked/);
  assert.match(ui.html(), /data-act="start-backup" data-chosen="0"[^>]*disabled/);
  await ui.click({ nav: "profiles" });
  assert.match(ui.html(), /0 backup/);
  await ui.click({ nav: "backup" });
  await ui.change({ bitem: "fonts" }, true);
  assert.match(ui.html(), /data-bitem="fonts" checked/);
});

const TIMER = { id: "lock_screen_timeout_extend", name: { en: "Display-off" }, desc: { en: "" }, category: "system", risk: "low", warn: {}, admin: false, state: false, current_seconds: 60 };

test("'Never' for the display timer is kept when the switch is used", async () => {
  const boot = JSON.parse(JSON.stringify(DEFAULTS.bootstrap));
  boot.tweak_categories = ["system"];
  const ui = await start({ bootstrap: boot, get_tweaks: [TIMER], set_lock_screen_timeout: { ok: true } });
  await ui.click({ nav: "tweaks" });
  await ui.click({ tcat: "system" }, true);
  await ui.click({ selectTimeout: "0" });
  await ui.change({ tweak: "lock_screen_timeout_extend" }, true);
  assert.equal(ui.called("set_lock_screen_timeout")[0][1], 0);
});

test("tweaks changed while another page is open are read again", async () => {
  const ui = await start();
  await ui.click({ nav: "tweaks" });
  await ui.click({ nav: "profiles" });
  const before = ui.called("get_tweaks").length;
  await ui.emit({ type: "tweaks" });
  await ui.click({ nav: "tweaks" });
  assert.equal(ui.called("get_tweaks").length, before + 1);
});

test("restore remembers what was unticked and needs at least one item", async () => {
  const item = (id) => ({ id, name: { en: id }, desc: { en: "" }, compatible: true });
  const ui = await start({ restore_start: { id: "r" }, restore_plan: { ok: true, manifest: { created: "2026-01-01", host: { os: "windows" } },
    items: [item("apps"), item("fonts")], apps: [], extra: [{ pm: "winget", id: "A.B", kind: "", action: "install", part: false }] },
    list_backups: [{ path: "a", name: "a", size: 1, mtime: 1 }] });
  await ui.click({ nav: "backup" });
  await ui.click({ bmode: "restore" });
  await ui.click({ rpick: "a" });
  await ui.click({ act: "analyze" });
  await ui.change({ ritem: "apps" }, false);
  assert.doesNotMatch(ui.html(), /data-ritem="apps" checked/);
  assert.match(ui.html(), /data-rextra="winget:A.B"[^>]* disabled/);
  await ui.click({ act: "start-restore" });
  assert.deepEqual(ui.called("restore_start")[0].slice(3), [["fonts"], []]);
  await ui.change({ ritem: "fonts" }, false);
  assert.match(ui.html(), /data-act="start-restore" disabled/);
});

test("opening the tweaks page while they are loading does not load them twice", async () => {
  const ui = await start({}, ["get_tweaks"]);
  await ui.click({ nav: "tweaks" });
  assert.equal(ui.called("get_tweaks").length, 1);
  await ui.release();
  assert.match(ui.html(), /id="tq"/);
});
