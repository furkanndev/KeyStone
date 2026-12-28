// Runs the real app.js in Node with a page that only remembers its HTML, and a core that answers from a table.
// No packages: the interface has no build step and its tests should not need one either.
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const UI = path.join(__dirname, "..", "..", "keystone", "ui");

const DEFAULTS = {
  bootstrap: {
    version: "9.9.9", system: { os: "windows", os_name: "Windows 11", arch: "x64", hostname: "pc", is_admin: false }, managers: [],
    settings: { lang: "en", style: "calm", theme: "light", backup_every: 7, restore_point: true, backup_extra_paths: [] },
    profiles: [{ id: "p", name: "P", apps: [], tweaks: [], backup: [], custom_apps: [] }], active: "p", categories: [], presets: [],
    tweak_categories: [], backup_dir: "C:\\Users\\me\\KeyStone-Backups", native_dialogs: false, can_elevate: false, warming: false, update: { state: "idle" },
  },
  get_catalog: { packages: [], scanning: false }, updates_check: { state: "idle", items: [], failed: [], checked: 0 }, job_list: [], preloaded: {},
  get_tweaks: [], startup_list: { supported: false, entries: [] }, list_backups: [], interrupted: [], interrupted_resume: 0, restore_start: { id: "r" },
  backup_items: [{ id: "fonts", name: { en: "Fonts" }, desc: { en: "" }, supported: true, found: { count: 1, size: 8 }, restore_on: "any" }],
  backup_target: { path: "C:\\Users\\me\\KeyStone-Backups", system_disk: true }, backup_start: { id: "j" }, settings_set: (v) => ({ ...DEFAULTS.bootstrap.settings, ...v }),
};

const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };

async function start(answers = {}, held = []) {
  let open;
  const gate = new Promise((r) => { open = r; });
  const timers = Object.assign(new Map(), { n: 0 });
  const calls = [], on = {}, els = {}, table = { ...DEFAULTS, ...answers };
  const element = () => ({
    innerHTML: "", textContent: "", value: "", dataset: {}, hidden: false, scrollTop: 0,
    style: { setProperty() {}, removeProperty() {} }, classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    setAttribute() {}, removeAttribute() {}, addEventListener() {}, appendChild() {}, remove() {}, focus() {}, select() {}, insertAdjacentHTML() {},
    querySelector: () => null, querySelectorAll: () => [], getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
  });
  const ROOTS = ["#main", "#nav", "#syscard", "#dock", "#toasts", "#modal", "#app", "#ver"];
  // Anything else exists only when the HTML drawn so far has that id, as in a real page.
  const query = (sel) => {
    if (ROOTS.includes(sel)) return (els[sel] = els[sel] || element());
    const id = /^#([\w-]+)$/.exec(sel), attr = /^\[([\w-]+)=([\w-]+)\]$/.exec(sel);
    const want = id ? `id="${id[1]}"` : attr ? `${attr[1]}="${attr[2]}"` : null;
    return want && [els["#main"], els["#modal"]].some((e) => e && e.innerHTML.includes(want)) ? (els[sel] = els[sel] || element()) : null;
  };
  const document = {
    querySelector: query, querySelectorAll: () => [], getElementById: (id) => query("#" + id), documentElement: element(), activeElement: null,
    createElement: element, addEventListener: (type, fn) => (on[type] = on[type] || []).push(fn), body: element(), title: "",
  };
  const store = () => ({ getItem: () => null, setItem() {} });
  const win = {
    document, location: { hash: "#token=x", pathname: "/" }, history: { replaceState() {} }, localStorage: store(), sessionStorage: store(),
    matchMedia: () => ({ matches: true, addEventListener() {} }), addEventListener() {}, navigator: {}, console, setTimeout: (fn, ms) => { if (!ms) setImmediate(fn); else timers.set(++timers.n, fn); return timers.n; },
    clearTimeout: (n) => timers.delete(n), requestAnimationFrame() {}, EventSource: function () {},
    fetch: async (url, o) => {
      const name = url.replace("/api/", ""), args = JSON.parse(o.body).args;
      calls.push([name, ...args]);
      if (!(name in table)) return { ok: false, json: async () => ({ error: "no answer for " + name }) };
      if (held.includes(name)) await gate;
      const a = table[name];
      return { ok: true, json: async () => ({ result: JSON.parse(JSON.stringify(typeof a === "function" ? a(...args) : a)) }) };
    },
  };
  win.window = win;
  vm.createContext(win);
  for (const f of ["i18n.js", "app.js"]) vm.runInContext(fs.readFileSync(path.join(UI, f), "utf8"), win, { filename: f });
  await settle();
  return {
    calls, html: (sel = "#main") => (els[sel] || { innerHTML: "" }).innerHTML, i18n: win.I18N,
    called: (name) => calls.filter((c) => c[0] === name),
    emit: async (ev) => { win.KS.emit(ev); await settle(); },
    // Clicks what a user would: the control must be on the page (in the open dialog, if there is one).
    change: async (data, checked) => { on.change.forEach((fn) => fn({ target: { ...element(), dataset: data, checked } })); await settle(); },
    release: async () => { open(); await settle(); },
    runTimers: async () => { const t = [...timers.values()]; timers.clear(); t.forEach((fn) => fn()); await settle(); },
    click: async (data, anywhere) => {
      const attrs = Object.entries(data).map(([k, v]) => `data-${k.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())}="${v}"`);
      const at = ["#modal", "#main", "#nav", "#dock", ...Object.keys(els).filter((s) => !ROOTS.includes(s) && query(s))].map((s) => (els[s] || { innerHTML: "" }).innerHTML).find((h) => attrs.every((a) => h.includes(a)));
      if (!at && !anywhere) throw new Error("not on the page: " + attrs.join(" "));
      const el = { ...element(), dataset: data, matches: () => false };
      el.closest = () => el;
      on.click.forEach((fn) => fn({ target: el, preventDefault() {}, stopPropagation() {} }));
      await settle();
    },
    dismiss: async () => { on.keydown.forEach((fn) => fn({ key: "Escape", preventDefault() {} })); await settle(); },
  };
}
module.exports = { start, DEFAULTS };
