/* KeyStone interface. Plain JS, no build step.
   Talks to the Python core through pywebview (native window) or HTTP+SSE (browser mode). */
(function () {
  "use strict";

  // ------------------------------------------------------------------ transport
  const hashToken = (location.hash.match(/token=([^&]+)/) || [])[1];
  let token = hashToken || sessionStorageGet("ks_token");
  if (hashToken) { sessionStorageSet("ks_token", hashToken); history.replaceState(null, "", location.pathname); }

  function sessionStorageGet(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } }
  function sessionStorageSet(k, v) { try { sessionStorage.setItem(k, v); } catch (e) { /* ignore */ } }
  function localGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function localSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } }

  const native = () => window.pywebview && window.pywebview.api && window.pywebview.api.call;

  async function api(name, ...args) {
    if (native()) return window.pywebview.api.call(name, args);
    const r = await fetch("/api/" + name, {
      method: "POST", headers: { "Content-Type": "application/json", "X-KeyStone-Token": token || "" },
      body: JSON.stringify({ args }),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j.result;
  }

  window.KS = { emit: (ev) => onEvent(ev) };

  function connectEvents() {
    if (native()) return;               // native host pushes through window.KS.emit
    const es = new EventSource("/events?token=" + encodeURIComponent(token || ""));
    es.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (e) { /* ignore */ } };
    es.onerror = () => { es.close(); setTimeout(connectEvents, 2000); };
  }

  // ------------------------------------------------------------------ state
  const S = {
    boot: null, view: localGet("ks_view") || "apps", lang: "tr",
    catalog: [], scanning: false, tweaks: null, tweakBusy: {}, backupItems: null, backups: [],
    jobs: {}, jobOrder: [], logs: {}, dockJob: null, dockOpen: false,
    f: { q: "", cat: "all", show: "all", other: false, layout: localGet("ks_app_layout") || "cards" },
    tf: { q: "", cat: localGet("ks_tweak_cat") || "interface", show: "all", layout: localGet("ks_tweak_layout") || "cards" },
    bmode: "backup", bparts: {}, bform: { folder: "", encrypt: true, pw: "", pw2: "" },
    restore: { path: "", pw: "", plan: null, error: "", loading: false },
    lockTimeoutPanelOpen: true,
    updates: { state: "idle", items: [], failed: [], checked: 0 },
    startup: null, startupBusy: {}, startupIcons: {}, startupSig: {}, startupVt: {}, startupInspecting: false,
    sf: { q: "", show: "all", hideMs: localGet("ks_su_hidems") !== "0" },
  };
  const CAT_ICONS = { interface: "palette", performance: "zap", privacy: "shield", debloat: "sparkles", system: "cpu", developer: "code", maintenance: "tool" };
  const OS_LABEL = { windows: "Windows", macos: "macOS", linux: "Linux" };
  const OS_SHORT = { windows: "W", macos: "M", linux: "L" };
  const STYLES = ["calm", "console", "bold", "apple", "stone", "flow", "stage"];
  const ACCENTS = { calm: "#2557D6", console: "#B8F25B", bold: "#5B36F5", apple: "#007AFF", stone: "#12857F", flow: "#FFA81F", stage: "#E8265F" };
  const VIEW_ORDER = ["apps", "tweaks", "startup", "backup", "profiles", "settings"];
  const SWATCHES = ["", "#2557D6", "#0F7B6C", "#B4441A", "#7C3AED", "#D6336C", "#B8F25B", "#007AFF"];

  const $ = (sel, root = document) => root.querySelector(sel);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function t(key, vars) {
    const d = window.I18N[S.lang] || window.I18N.tr;
    let s = d[key] != null ? d[key] : (window.I18N.en[key] != null ? window.I18N.en[key] : key);
    if (vars) for (const k in vars) s = s.split("{" + k + "}").join(vars[k]);
    return s;
  }
  const L = (obj) => (obj && (obj[S.lang] || obj.en || obj.tr)) || "";
  const profile = () => S.boot.profiles.find((p) => p.id === S.boot.active) || S.boot.profiles[0];
  const fmtSize = (n) => n == null ? "—" : n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(0) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(2) + " GB";
  const fmtDate = (s) => { try { return new Date(typeof s === "number" ? s * 1000 : s).toLocaleString(S.lang === "tr" ? "tr-TR" : "en-GB", { dateStyle: "medium", timeStyle: "short" }); } catch (e) { return s; } };
  const mono = (name) => { const w = name.replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean); return ((w[0] || "?")[0] + (w[1] ? w[1][0] : (w[0] || "?")[1] || "")).toUpperCase(); };
  const hue = (id) => { let h = 0; for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0; return "c" + (h % 4); };

  // ------------------------------------------------------------------ icons
  const IC = {
    apps: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    tweaks: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    backup: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>',
    profiles: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
    check: '<path d="M5 12l5 5 9-10"/>', shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    up: '<path d="M6 15l6-6 6 6"/>', down: '<path d="M6 9l6 6 6-6"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    github: '<path d="M9 19c-5 1.5-5-2.5-7-3m14 6v-3.87a3.37 3.37 0 0 0-.94-2.61c3.14-.35 6.44-1.54 6.44-7A5.44 5.44 0 0 0 20 4.77 5.07 5.07 0 0 0 19.91 1S18.73.65 16 2.48a13.38 13.38 0 0 0-7 0C6.27.65 5.09 1 5.09 1A5.07 5.07 0 0 0 5 4.77a5.44 5.44 0 0 0-1.5 3.78c0 5.42 3.3 6.61 6.44 7A3.37 3.37 0 0 0 9 18.13V22"/>',
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    zap: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
    tool: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.9 0 1.7-.7 1.7-1.6 0-.4-.2-.8-.4-1.1-.3-.4-.5-.9-.5-1.4 0-1 .8-1.9 1.8-1.9H16c3.3 0 6-2.7 6-6 0-5.5-4.5-10-10-10z"/>',
    cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/>',
    sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>',
    play: '<polygon points="5 3 19 12 5 21 5 3"/>',
    update: '<path d="M12 19V6M6 12l6-6 6 6"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    startup: '<path d="M18.4 6.6a8 8 0 1 1-12.8 0"/><path d="M12 2v9"/>',
    refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3"/>',
    camera: '<path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>',
  };
  const icon = (n, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${IC[n] || ""}</svg>`;
  const appIcon = (p) => {
    const src = p.icon_url || (p.icon ? `assets/apps/${p.id}.png` : "");
    if (src) {
      return `<img class="mono-tile app-icon" src="${esc(src)}" alt="" loading="lazy">`;
    }
    return `<span class="mono-tile ${hue(p.id)}">${esc(mono(p.name))}</span>`;
  };

  // ------------------------------------------------------------------ appearance
  function applyAppearance() {
    const s = S.boot.settings;
    const style = STYLES.includes(s.style) ? s.style : "calm";
    let theme = s.theme || "system";
    if (theme === "system") theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const root = document.documentElement;
    root.dataset.style = style;
    root.dataset.theme = theme;
    root.lang = S.lang;
    const acc = s.accent || ACCENTS[style];
    root.style.setProperty("--accent", acc);
    root.style.setProperty("--accent-ink", contrastInk(acc));
  }
  function contrastInk(hex) {
    const m = /^#?([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(hex || "");
    if (!m) return "#fff";
    const [r, g, b] = [m[1], m[2], m[3]].map((x) => { const v = parseInt(x, 16) / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.4 ? "#0E100F" : "#FFFFFF";
  }
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => S.boot && applyAppearance());

  // "Sahne" style only: pointer-driven motion. The dock icons swell toward the cursor, cards tilt in 3D, buttons lean toward it.
  // Everything is CSS custom properties; other styles ignore them and this returns early.
  (function initStageFx() {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let raf = 0, ev = null, card = null, btn = null;
    const clear = (el, props) => { if (el) props.forEach((p) => el.style.removeProperty(p)); };
    const CARD = [" --rx", "--ry", "--mx", "--my"].map((s) => s.trim());
    const BTN = ["--tx", "--ty"];
    function frame() {
      raf = 0;
      if (document.documentElement.dataset.style !== "stage" || !ev) return;
      const nav = document.getElementById("nav");
      if (nav) {
        const nr = nav.getBoundingClientRect();
        const near = ev.clientY > nr.top - 70 && ev.clientY < nr.bottom + 30;
        nav.querySelectorAll(".nav-link").forEach((l) => {
          const cx = nr.left + nav.clientLeft + l.offsetLeft + l.offsetWidth / 2;
          const k = near ? Math.max(0, 1 - Math.abs(ev.clientX - cx) / 120) : 0;
          l.style.setProperty("--s", (1 + 0.65 * k * k).toFixed(3));
        });
      }
      const t = ev.target && ev.target.closest ? ev.target : null;
      const c = t && t.closest(".app-card:not(.dim), .tweak-card, .tcat-card");
      if (c !== card) { clear(card, CARD); card = c; }
      if (c) {
        const r = c.getBoundingClientRect(), x = (ev.clientX - r.left) / r.width, y = (ev.clientY - r.top) / r.height;
        c.style.setProperty("--rx", ((0.5 - y) * 9).toFixed(2) + "deg");
        c.style.setProperty("--ry", ((x - 0.5) * 11).toFixed(2) + "deg");
        c.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
        c.style.setProperty("--my", (y * 100).toFixed(1) + "%");
      }
      const b = t && t.closest(".btn:not(:disabled)");
      if (b !== btn) { clear(btn, BTN); btn = b; }
      if (b) {
        const r = b.getBoundingClientRect();
        b.style.setProperty("--tx", Math.max(-7, Math.min(7, (ev.clientX - (r.left + r.width / 2)) * 0.12)).toFixed(1) + "px");
        b.style.setProperty("--ty", Math.max(-5, Math.min(5, (ev.clientY - (r.top + r.height / 2)) * 0.18)).toFixed(1) + "px");
      }
    }
    document.addEventListener("pointermove", (e) => { ev = e; if (!raf) raf = requestAnimationFrame(frame); }, { passive: true });
    document.addEventListener("pointerleave", () => {
      clear(card, CARD); clear(btn, BTN); card = btn = null;
      document.querySelectorAll("#nav .nav-link").forEach((l) => l.style.removeProperty("--s"));
    });
  })();

  // ------------------------------------------------------------------ boot
  async function boot() {
    if (S.booting) return;
    S.booting = true;
    try {
      S.boot = await api("bootstrap");
    } catch (e) {
      $("#main").innerHTML = `<div class="page"><div class="empty">KeyStone: ${esc(e.message)}</div></div>`;
      return;
    }
    S.lang = S.boot.settings.lang || "tr";
    S.bform.folder = S.boot.backup_dir;
    if (S.boot.initial_view) S.view = S.boot.initial_view;
    applyAppearance();
    connectEvents();
    renderShell();
    $("#app").setAttribute("aria-busy", "false");
    loadCatalog().then(() => api("updates_check")).then(setUpdates);      // in the background; the result arrives as an event
    api("job_list").then((list) => { list.forEach((j) => upsertJob(j)); renderDock(); });
  }

  async function loadCatalog() {
    const r = await api("get_catalog");
    S.catalog = r.packages;
    S.scanning = r.scanning;
    if (S.view === "apps") renderView(); else renderNav();
  }

  // ------------------------------------------------------------------ events
  function onEvent(ev) {
    if (ev.type === "job") {
      const prev = S.jobs[ev.job.id];
      upsertJob(ev.job);
      if (ev.job.state === "running" && (!S.dockJob || (S.jobs[S.dockJob] && !["running", "queued"].includes(S.jobs[S.dockJob].state)))) S.dockJob = ev.job.id;
      if (!prev) { S.dockJob = S.dockJob || ev.job.id; }
      const fin = ["done", "failed", "cancelled"].includes(ev.job.state);
      if (fin && prev && !["done", "failed", "cancelled"].includes(prev.state)) {
        const good = jobOutcome(ev.job) === "done";
        toast(t(good ? "toast_job_done" : "toast_job_failed", { t: jobTitle(ev.job) }), !good);
        if (ev.job.kind === "backup") refreshBackups();
        if (["install", "download"].includes(ev.job.title) && ev.job.state !== "cancelled") showManual(ev.job);
      }
      renderDock();
      if (S.view === "apps" && ev.job.kind === "install") renderList();
      if (S.view === "backup" && ["backup", "restore"].includes(ev.job.kind)) renderView();
    } else if (ev.type === "log") {
      (S.logs[ev.job] = S.logs[ev.job] || []).push(ev.line);
      if (S.logs[ev.job].length > 3000) S.logs[ev.job].splice(0, 500);
      if (ev.job === S.dockJob) appendLog(ev.line);
    } else if (ev.type === "catalog") {
      loadCatalog();
    } else if (ev.type === "updates") {
      setUpdates(ev.updates);
    } else if (ev.type === "update") {
      const prev = S.boot.update || {};
      S.boot.update = ev.update;
      if (ev.update.state === "available" && prev.state !== "available" && S.updToasted !== ev.update.latest) {
        S.updToasted = ev.update.latest;
        toast(t("upd_toast", { v: ev.update.latest }));
      }
      if (ev.update.state === "available" && ev.update.error) toast(t("upd_fail", { e: ev.update.error }), true);
      if (S.view === "settings" && !$("#defdir:focus")) viewSettings();
    } else if (ev.type === "tweaks") {
      S.tweakBusy = {};
      if (S.view === "tweaks") loadTweaks();
    }
  }
  function upsertJob(j) {
    if (!S.jobs[j.id]) S.jobOrder.push(j.id);
    S.jobs[j.id] = j;
  }
  // A job counts as done when some of its items worked; to the user it ended with errors if any of them failed.
  const jobOutcome = (j) => (j.state === "done" && j.items.some((i) => i.state === "failed") ? "failed" : j.state);
  const jobTitle = (j) => t("job_" + (j.kind === "install" ? j.title : j.kind));

  // ------------------------------------------------------------------ shell
  function renderShell() { $("#ver").textContent = "v" + S.boot.version; document.title = "KeyStone " + S.boot.version; renderNav(); renderSys(); renderView(); renderDock(); }

  function renderNav() {
    const p = profile();
    const avail = S.catalog.filter((x) => x.status === "available" || x.status === "installed").length;
    const items = [["apps", avail || ""], ["tweaks", ""], ...(S.boot.system.os === "windows" ? [["startup", ""]] : []),
      ["backup", ""], ["profiles", S.boot.profiles.length], ["settings", ""]];
    $("#nav").innerHTML = items.map(([id, n]) =>
      `<button class="nav-link" data-nav="${id}" ${S.view === id ? 'aria-current="page"' : ""}>` +
      `<span class="ico">${icon(id)}</span><span>${t("nav_" + id)}</span>${n !== "" ? `<span class="count">${n}</span>` : ""}</button>`).join("");
    void p;
  }

  function renderSys() {
    const s = S.boot.system;
    const mg = S.boot.managers.filter((m) => m.available).map((m) => m.label).join(" + ") || "—";
    $("#syscard").innerHTML =
      `<span class="label">${t("this_system")}</span><span class="os">${esc(s.os_name)}</span>` +
      `<span class="mono muted sub">${esc(mg)} · ${esc(s.arch)}</span>` +
      `<span class="${s.is_admin ? "ok" : "muted"} sub" style="font-size:12px;display:flex;gap:6px;align-items:center">${s.is_admin ? icon("check", "i") : ""}${t(s.is_admin ? "admin_yes" : "admin_no")}</span>` +
      (S.boot.can_elevate ? `<button class="btn small" data-act="elevate">${icon("shield")}${t("run_admin")}</button>` : "");
  }

  function go(view) {
    const dir = VIEW_ORDER.indexOf(view) < VIEW_ORDER.indexOf(S.view) ? "back" : "fwd";
    S.view = view;
    localSet("ks_view", view);
    renderNav();
    // page-enter motion (used by styles that animate; harmless elsewhere). Class is dropped again so re-renders don't replay it.
    const m = $("#main");
    m.dataset.dir = dir;
    m.classList.remove("is-entering");
    void m.offsetWidth;
    m.classList.add("is-entering");
    clearTimeout(go._t);
    go._t = setTimeout(() => m.classList.remove("is-entering"), 900);
    renderView();
    m.scrollTop = 0;
  }

  function renderView() {
    renderNav();
    if (S.view === "startup" && S.boot.system.os !== "windows") S.view = "apps";   // stale saved view
    const v = { apps: viewApps, tweaks: viewTweaks, startup: viewStartup, backup: viewBackup, profiles: viewProfiles, settings: viewSettings }[S.view] || viewApps;
    v();
  }

  // ================================================================== APPS
  const isGitHubApp = (p) => Boolean(p.is_github || p.category === "github" || p.custom || (p.sources && p.sources.some((s) => s.pm === "github")));

  function visibleApps() {
    const f = S.f, q = f.q.trim().toLowerCase(), sel = new Set(profile().apps);
    return S.catalog.filter((p) => {
      const here = p.status === "installed" || p.status === "available";
      if (!f.other && !here && p.status !== "needs_manager") return false;
      if (f.cat !== "all") {
        if (f.cat === "github") {
          if (!isGitHubApp(p)) return false;
        } else if (p.category !== f.cat) {
          return false;
        }
      }
      if (f.show === "installed" && p.status !== "installed") return false;
      if (f.show === "selected" && !sel.has(p.id)) return false;
      if (q && !(p.name + " " + p.name_tr + " " + L(p.desc) + " " + p.id + " " + p.sources.map((s) => s.id).join(" ")).toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function viewApps() {
    const here = S.catalog.filter((p) => p.status === "installed" || p.status === "available");
    const inst = here.filter((p) => p.status === "installed").length;
    const pkgInCat = (p, c) => c === "github" ? isGitHubApp(p) : p.category === c;
    const cats = S.boot.categories.filter((c) => S.catalog.some((p) => pkgInCat(p, c) && (S.f.other || p.status !== "unsupported")));
    const bold = document.documentElement.dataset.style === "bold";
    const catCounts = (c) => S.catalog.filter((p) => pkgInCat(p, c) && p.status !== "unsupported").length;
    const catLabel = (c) => {
      if (c === "all") return t("all");
      const label = t("cat_" + c) || c;
      if (c === "github") {
        return `<span style="display:inline-flex;align-items:center;gap:6px"><span style="display:inline-flex;align-items:center;color:var(--accent)">${icon("github", "i-sm")}</span><span>${label}</span></span>`;
      }
      return label;
    };
    $("#main").innerHTML = `<div class="page">
      <div class="page-head">
        <div><h1>${t("apps_title")}</h1><p>${S.scanning ? t("scanning") : t("apps_sub", { n: here.length, i: inst })}</p></div>
        <div style="display:flex;gap:8px;align-items:center">
          <label class="search">${icon("search")}<span class="sr">${t("search")}</span><input id="q" type="search" placeholder="${t("search")}" value="${esc(S.f.q)}" autocomplete="off"><kbd>Ctrl K</kbd></label>
          <button class="btn primary small" data-act="open-add-github" style="height:36px">${icon("plus")}<span>${t("add_github_btn")}</span></button>
        </div>
      </div>
      <div class="toolbar">
        <span class="label-sm">${t("presets")}</span>
        ${S.boot.presets.map((p) => `<button class="chip" data-preset="${p}">${t("preset_" + p)}</button>`).join("")}
        <span class="grow"></span>
        <span class="seg" role="group">${["all", "installed", "updates", "selected"].map((k) => `<button data-show="${k}" aria-pressed="${S.f.show === k}">${t(k === "all" ? "all" : k + "_f")}${k === "updates" ? '<span class="upd-n"></span>' : ""}</button>`).join("")}</span>
        <span class="seg layout-toggle" role="group" aria-label="${t("layout")}">
          <button data-layout="cards" aria-pressed="${S.f.layout === "cards"}" title="${t("layout_cards")}" aria-label="${t("layout_cards")}">${icon("grid")}</button>
          <button data-layout="list" aria-pressed="${S.f.layout === "list"}" title="${t("layout_list")}" aria-label="${t("layout_list")}">${icon("list")}</button>
        </span>
      </div>
      ${bold ? `<div class="catgrid">${["all", ...cats].map((c) => `<button data-cat="${c}" aria-pressed="${S.f.cat === c}"><b>${c === "all" ? here.length : catCounts(c)}</b>${catLabel(c)}</button>`).join("")}</div>`
        : `<div class="toolbar"><span class="seg" role="group">${["all", ...cats].map((c) => `<button data-cat="${c}" aria-pressed="${S.f.cat === c}">${catLabel(c)}</button>`).join("")}</span>
          <span class="grow"></span><label class="check label-sm" style="align-items:center"><input type="checkbox" class="sel" data-other ${S.f.other ? "checked" : ""}>${t("show_all_os")}</label></div>`}
      <section class="panel ${S.f.layout === "cards" ? "cards-mode" : ""}" id="apppanel" aria-label="${t("apps_title")}"><div class="${S.f.layout === "cards" ? "apps-grid" : "list apps"}" id="applist"></div></section>
      <div class="actionbar" id="actionbar"></div>
    </div>`;
    renderList();
    paintUpdateCount();
    const q = $("#q");
    q.addEventListener("input", () => { S.f.q = q.value; renderList(); });
  }

  function statusPill(p, job) {
    if (job) return `<span class="pill accent">${t(job.state !== "running" ? "st_queued" : { upgrade: "st_updating", uninstall: "st_removing" }[job.title] || "st_running")}</span>`;
    if (updateOf(p.id)) return `<span class="pill accent">${t("upd_have")}</span>`;
    if (p.status === "installed") return `<span class="pill ok">${t("st_installed")}</span>`;
    if (p.status === "available") return `<span class="pill">${t("st_available")}</span>`;
    if (p.status === "needs_manager") return `<span class="pill warn">${t("st_needs_manager", { m: p.missing_managers.join("/") })}</span>`;
    return `<span class="pill">${t("st_unsupported")}</span>`;
  }

  function activeInstallStates() {
    const m = {};
    for (const id of S.jobOrder) {
      const j = S.jobs[id];
      if (j.kind !== "install" || !["running", "queued"].includes(j.state)) continue;
      for (const it of j.items) if (it.state === "running" || it.state === "queued") m[it.id] = { state: it.state, title: j.title };
    }
    return m;
  }

  function renderList() {
    const box = $("#applist");
    if (!box) return;
    const panel = $("#apppanel");
    const isCards = S.f.layout === "cards";
    if (panel) panel.classList.toggle("cards-mode", isCards);
    box.className = isCards ? "apps-grid" : "list apps";

    if (S.f.show === "updates") return renderUpdates(box, panel);

    const list = visibleApps(), sel = new Set(profile().apps), js = activeInstallStates(), os = S.boot.system.os;
    if (!list.length) {
      box.innerHTML = `<div class="empty" style="${isCards ? 'grid-column: 1 / -1;' : ''}">${S.scanning && !S.catalog.length ? '<div class="skeleton"></div>' : t("no_results")}</div>`;
      renderActionbar();
      return;
    }

    if (isCards) {
      box.innerHTML = list.map((p) => {
        const usable = p.status === "available" || p.status === "installed";
        const desc = L(p.desc) + (!usable && p.alt ? " · " + t("alt_hint", { a: (S.catalog.find((x) => x.id === p.alt) || {}).name || p.alt }) : "");
        const isRec = p.presets && p.presets.includes("essential");
        const isGh = isGitHubApp(p);
        return `<div class="app-card ${usable ? "" : "dim"} ${sel.has(p.id) ? "on" : ""}" data-pkg="${p.id}" tabindex="0" role="checkbox" aria-checked="${sel.has(p.id)}">
          <div class="card-head">
            ${appIcon(p)}
            <div class="card-headings">
              <div class="card-title-row">
                <span class="card-title">${esc(S.lang === "tr" ? p.name_tr : p.name)}</span>
                ${isGh ? `<span class="tag tag-github">${icon("github", "i-sm")} ${t("github_badge")}</span>` : ""}
                ${p.custom ? `<span class="tag tag-custom">${t("custom_badge")}</span>` : ""}
                ${isRec ? `<span class="tag card-rec" title="${t("recommended")}">★</span>` : ""}
              </div>
              <span class="card-cat">${esc(t("cat_" + p.category) || p.category)}</span>
            </div>
            <input type="checkbox" class="sel" aria-label="${esc(p.name)}" ${sel.has(p.id) ? "checked" : ""} ${usable ? "" : "disabled"} tabindex="-1">
          </div>
          <div class="card-desc" title="${esc(desc)}">${esc(desc)}</div>
          <div class="card-foot">
            <span class="card-src mono ${updateOf(p.id) ? "has-ver" : ""}" title="${p.sources[0] ? esc(p.sources[0].label) : ""}">
              ${updateOf(p.id) ? versionText(updateOf(p.id)) : p.sources[0] ? `<span class="src-tag">${esc(p.sources[0].pm)}</span> ${esc(p.sources[0].label)}` : `<span class="muted">${t("st_unsupported")}</span>`}
            </span>
            <div class="card-actions">
              ${statusPill(p, js[p.id])}${removeButton(p, js[p.id])}
              <button class="info" data-detail="${p.id}" aria-label="${t("sources")}" title="${t("sources")}">${icon("info")}</button>
            </div>
          </div>
        </div>`;
      }).join("");
    } else {
      box.innerHTML = list.map((p) => {
        const usable = p.status === "available" || p.status === "installed";
        const desc = L(p.desc) + (!usable && p.alt ? " · " + t("alt_hint", { a: (S.catalog.find((x) => x.id === p.alt) || {}).name || p.alt }) : "");
        const isGh = isGitHubApp(p);
        return `<div class="row ${usable ? "" : "dim"} ${sel.has(p.id) ? "on" : ""}" data-pkg="${p.id}">
          <input type="checkbox" class="sel" aria-label="${esc(p.name)}" ${sel.has(p.id) ? "checked" : ""} ${usable ? "" : "disabled"}>
          ${appIcon(p)}
          <span class="body"><span class="title">${esc(S.lang === "tr" ? p.name_tr : p.name)}${isGh ? ` <span class="tag tag-github">${icon("github", "i-sm")} ${t("github_badge")}</span>` : ""}${p.custom ? ` <span class="tag tag-custom">${t("custom_badge")}</span>` : ""}</span><span class="desc">${esc(desc)}</span></span>
          <span class="src mono">${updateOf(p.id) ? versionText(updateOf(p.id)) : p.sources[0] ? esc(p.sources[0].label) : ""}</span>
          <span class="plat" aria-label="${t("platforms")}">${["windows", "macos", "linux"].map((o) => `<span class="${p.platforms.includes(o) ? "on" : ""} ${o === os ? "here" : ""}" title="${OS_LABEL[o]}">${OS_SHORT[o]}</span>`).join("")}</span>
          ${statusPill(p, js[p.id])}${removeButton(p, js[p.id])}
          <button class="info" data-detail="${p.id}" aria-label="${t("sources")}">${icon("info")}</button>
        </div>`;
      }).join("");
    }
    renderActionbar();
  }

  function renderActionbar() {
    const bar = $("#actionbar");
    if (!bar) return;
    if (S.f.show === "updates") return renderUpdateBar(bar);
    const ids = selectedUsable();
    const isWin = S.boot.system.os === "windows";
    bar.innerHTML = `<strong>${ids.length ? t("n_selected", { n: ids.length }) : t("none_selected")}</strong>
      <button class="btn ghost small" data-act="select-visible">${t("select_all")}</button>
      ${ids.length ? `<button class="btn ghost small" data-act="clear-apps">${t("clear")}</button>` : ""}
      <span class="grow"></span>
      <button class="btn" data-act="export-script" ${ids.length ? "" : "disabled"}>${t("export_script")}</button>
      ${isWin ? `<button class="btn" data-act="download" ${ids.length ? "" : "disabled"}>${t("download")}</button>` : ""}
      <button class="btn primary" data-act="install" ${ids.length ? "" : "disabled"}>${t("install")}</button>`;
  }

  // ------------------------------------------------------------------ app updates and uninstall
  const updateOf = (id) => S.updates.items.find((u) => u.id === id);
  const versionText = (u) => `<span class="ver" title="${esc(u.packages.join(", "))}">${u.installed ? `<span class="muted">${esc(u.installed)}</span> → ` : ""}${esc(u.latest)}</span>`;
  const noteText = (n) => (window.I18N.en["note_" + n] ? t("note_" + n) : n || "");
  const removeButton = (p, job) => p.status === "installed" && S.f.show === "installed" && !job
    ? `<button class="info danger" data-uninstall="${p.id}" aria-label="${t("uninstall")}: ${esc(p.name)}" title="${t("uninstall")}">${icon("trash")}</button>` : "";

  function setUpdates(u) {
    S.updates = u;
    paintUpdateCount();
    if (S.view === "apps") renderList();
  }
  function paintUpdateCount() {
    const el = $(".upd-n");
    if (el) el.textContent = S.updates.items.length ? ` (${S.updates.items.length})` : "";
  }
  // Why the last attempt failed, until another one is queued.
  function updateFailure(id) {
    for (let i = S.jobOrder.length - 1; i >= 0; i--) {
      const j = S.jobs[S.jobOrder[i]], it = j.title === "upgrade" && j.items.find((x) => x.id === id);
      if (it) return it.state === "failed" ? noteText(it.note) || t("js_failed") : "";
    }
    return "";
  }

  function renderUpdates(box, panel) {
    const U = S.updates, js = activeInstallStates(), q = S.f.q.trim().toLowerCase();
    panel.classList.remove("cards-mode");
    box.className = "list updates";
    const rows = U.items.map((u) => ({ u, p: S.catalog.find((x) => x.id === u.id) })).filter(({ u, p }) =>
      (S.f.cat === "all" || (p && (S.f.cat === "github" ? isGitHubApp(p) : p.category === S.f.cat))) &&
      (!q || (u.name + " " + u.packages.join(" ")).toLowerCase().includes(q)));
    const empty = (title, sub) => `<div class="empty"><strong>${title}</strong>${sub ? `<br><span class="muted">${sub}</span>` : ""}</div>`;
    if (rows.length) {
      box.innerHTML = rows.map(({ u, p }) => {
        const job = js[u.id], why = job ? "" : updateFailure(u.id);
        return `<div class="row upd-row">
          ${p ? appIcon(p) : `<span class="mono-tile ${hue(u.id)}">${esc(mono(u.name))}</span>`}
          <span class="body"><span class="title"><span class="upd-name">${esc(u.name)}</span>${u.outside ? ` <span class="tag">${t("upd_outside")}</span>` : ""}</span>
            <span class="desc ${why ? "err" : ""}">${esc(why || u.packages.join(", "))}</span></span>
          <span class="mono">${versionText(u)}</span>
          ${job ? statusPill(u, job) : `<button class="btn small" data-update="${esc(u.id)}" aria-label="${t("upd_one")}: ${esc(u.name)}">${t("upd_one")}</button>`}
        </div>`;
      }).join("");
    } else if (U.items.length) box.innerHTML = empty(t("no_results"));
    else if (U.state === "error") box.innerHTML = empty(t("upd_error"), t("upd_error_d"));
    else if (U.state === "ready") box.innerHTML = empty(t("upd_none"), U.failed.length ? "" : t("upd_none_d"));
    else box.innerHTML = empty(t("upd_checking"));
    renderActionbar();
  }

  function renderUpdateBar(bar) {
    const U = S.updates, js = activeInstallStates(), todo = U.items.filter((u) => !js[u.id]), checking = U.state === "checking" || U.state === "idle";
    const head = U.items.length ? t("upd_n", { n: U.items.length }) : checking ? "" : t(U.state === "error" ? "upd_error" : "upd_none");
    const sub = [checking ? t("upd_checking") : U.state === "error" && U.items.length ? t("upd_error") : U.checked ? t("upd_checked", { d: fmtDate(U.checked) }) : "",
      U.failed.length ? t("upd_partial", { m: U.failed.join(", ") }) : ""].filter(Boolean).join(" · ");
    bar.innerHTML = `${head ? `<strong>${head}</strong>` : ""}<span class="muted">${esc(sub)}</span><span class="grow"></span>
      <button class="btn" data-act="updates-check" ${checking ? "disabled" : ""}>${icon("refresh", checking ? "i spin" : "i")}${t("upd_recheck")}</button>
      <button class="btn primary" data-act="update-all" ${todo.length ? "" : "disabled"}>${t("upd_all", { n: todo.length })}</button>`;
  }

  async function installUpdates(ids) {
    closeModal();
    const r = await api("updates_install", ids);
    if (r.ok === false) toast(t("upd_fail", { e: r.error }), true);
  }

  async function uninstallApp(id) {
    const r = await api("uninstall_plan", id);
    if (!r.ok) { closeModal(); toast(t("un_missing"), true); return api("scan", true); }
    const sure = await new Promise((res) => {
      modalResolve = res;
      modal(`<h2>${esc(t("un_title", { n: r.name }))}</h2><p style="margin:0">${t("un_sub")}</p>
        <div>${r.packages.map((p) => `<div class="mono">${esc(p)}</div>`).join("")}</div>
        <div class="actions"><button class="btn" data-mres="0">${t("cancel")}</button><button class="btn danger" data-mres="1">${icon("trash")}${t("uninstall")}</button></div>`);
    });
    if (!sure) return;
    const j = await api("uninstall", id);
    if (j.ok === false) toast(t("un_missing"), true);
  }

  async function startInstall() {
    const ids = selectedUsable();
    let dest = "";
    const manual = ids.map((id) => S.catalog.find((x) => x.id === id)).filter((p) =>
      p && !p.sources.some((s) => s.silent) && p.sources.some((s) => s.pm === "url" || s.pm === "github"));
    if (manual.length && S.boot.native_dialogs) {
      if (!(await confirmBox(t("manual_dest_msg", { names: manual.map((p) => p.name).join(", ") })))) return;
      dest = await api("pick_folder", "");
      if (!dest) return;
    }
    return api("install", ids, "install", dest);
  }

  function selectedUsable() {
    const ok = new Set(S.catalog.filter((p) => p.status === "available" || p.status === "installed").map((p) => p.id));
    return profile().apps.filter((id) => ok.has(id));
  }

  let saveTimer = null;
  function saveProfile(values) {
    Object.assign(profile(), values);
    clearTimeout(saveTimer);
    const pid = profile().id, snapshot = { ...values };
    saveTimer = setTimeout(() => api("profile_update", pid, snapshot).catch((e) => toast(e.message, true)), 300);
  }
  function toggleApp(id, on) {
    const set = new Set(profile().apps);
    on ? set.add(id) : set.delete(id);
    saveProfile({ apps: [...set] });
    renderList();
  }

  function showDetail(id) {
    const p = S.catalog.find((x) => x.id === id);
    if (!p) return;
    const isGh = isGitHubApp(p);
    modal(`<div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
      ${appIcon(p)}
      <div>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <h2 style="margin:0">${esc(p.name)}</h2>
          ${isGh ? `<span class="tag tag-github">${icon("github", "i-sm")} ${t("github_badge")}</span>` : ""}
          ${p.custom ? `<span class="tag tag-custom">${t("custom_badge")}</span>` : ""}
        </div>
        <span class="muted" style="font-size:12px">${esc(t("cat_" + p.category) || p.category)}</span>
      </div>
    </div>
    <p style="margin:0">${esc(L(p.long))}</p>
      <div class="field"><span>${t("sources")}</span>${p.sources.length ? p.sources.map((s, i) => `<span class="mono">${i === 0 ? "● " : "○ "}${esc(s.label)}</span>`).join("") : `<span class="muted">${t("st_unsupported")}</span>`}</div>
      <div class="field"><span>${t("platforms")}</span><span>${p.platforms.map((o) => OS_LABEL[o]).join(" · ")}</span></div>
      ${updateOf(p.id) ? `<div class="field"><span>${t("upd_have")}</span><span class="mono">${versionText(updateOf(p.id))}</span></div>` : ""}
      <div class="actions">
        ${p.custom ? `<button class="btn danger" data-act="del-custom-app" data-appid="${p.id}">${icon("trash")} ${t("remove_custom_app")}</button>` : ""}
        ${p.website ? `<button class="btn" data-url="${esc(p.website)}">${t("website")}</button>` : ""}
        ${p.status === "installed" && !activeInstallStates()[p.id] ? `<button class="btn danger" data-uninstall="${p.id}">${icon("trash")}${t("uninstall")}</button>
          ${updateOf(p.id) ? `<button class="btn" data-update="${p.id}">${icon("update")}${t("upd_one")}</button>` : ""}` : ""}
        <button class="btn primary" data-close>${t("close")}</button>
      </div>`);
  }

  function showManual(job) {
    const failed = job.items.filter((i) => i.state === "failed");
    if (!failed.length) return;
    modal(`<h2>${t("manual_title")}</h2><p style="margin:0">${t("manual_sub")}</p>
      <div class="manual-list">${failed.map((i) => {
        const m = (S.catalog.find((x) => x.id === i.id) || {}).manual || {};
        return `<div class="manual-row"><strong>${esc(i.name)}</strong><span class="toolbar">
          ${m.releases ? `<button class="btn small" data-url="${esc(m.releases)}">${t("manual_github")}</button>` : ""}
          ${m.website ? `<button class="btn small primary" data-url="${esc(m.website)}">${t("manual_site")}</button>` : ""}</span></div>`;
      }).join("")}</div>
      <div class="actions"><button class="btn" data-close>${t("close")}</button></div>`);
  }

  function openAddGithubModal() {
    modal(`<h2>${t("add_github_title")}</h2>
      <p style="margin:0 0 14px;color:var(--text-muted);font-size:13px">${t("add_github_sub")}</p>
      <form id="gh_form" style="display:flex;flex-direction:column;gap:12px" onsubmit="return false">
        <label style="display:flex;flex-direction:column;gap:4px">
          <span class="label-sm">${t("repo_label")} *</span>
          <div style="display:flex;gap:6px">
            <input class="input" id="gh_repo" placeholder="${t("repo_ph")}" style="flex:1" autocomplete="off" autofocus>
            <button class="btn small" id="gh_fetch_btn" type="button">${t("fetch_info")}</button>
          </div>
          <span id="gh_status" style="font-size:12px;color:var(--text-muted);min-height:16px"></span>
        </label>
        <div style="display:flex;gap:12px;align-items:flex-end">
          <div id="gh_icon_preview" style="width:44px;height:44px;min-width:44px;border-radius:10px;background:var(--surface-2);border:1px solid var(--border);display:flex;align-items:center;justify-content:center;overflow:hidden">
            ${icon("github", "i")}
          </div>
          <div style="flex:1;display:grid;grid-template-columns:1fr 1fr;gap:10px">
            <label style="display:flex;flex-direction:column;gap:4px">
              <span class="label-sm">${t("app_name")}</span>
              <input class="input" id="gh_name" placeholder="${t("app_name")}">
            </label>
            <label style="display:flex;flex-direction:column;gap:4px">
              <span class="label-sm">${t("category")}</span>
              <div class="input" style="display:flex;align-items:center;gap:8px;background:var(--surface-2);color:var(--text);font-weight:500;cursor:default">
                <span style="display:inline-flex;align-items:center;color:var(--accent)">${icon("github", "i-sm")}</span>
                <span>${t("cat_github")}</span>
              </div>
              <input type="hidden" id="gh_cat" value="github">
            </label>
          </div>
        </div>
        <label style="display:flex;flex-direction:column;gap:4px">
          <span class="label-sm">${t("app_desc")}</span>
          <input class="input" id="gh_desc" placeholder="${t("app_desc")}">
        </label>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
          <label style="display:flex;flex-direction:column;gap:4px">
            <span class="label-sm">${t("asset_pattern")}</span>
            <input class="input" id="gh_asset" placeholder="örn. setup.*\\.exe$">
          </label>
          <label style="display:flex;flex-direction:column;gap:4px">
            <span class="label-sm">${t("silent_args")}</span>
            <input class="input" id="gh_silent" placeholder="örn. /S veya /quiet">
          </label>
        </div>
        <label style="display:flex;flex-direction:column;gap:4px">
          <span class="label-sm">${t("target_profile")}</span>
          <select class="input" id="gh_profile" style="cursor:pointer">
            ${S.boot.profiles.map((p) => `<option value="${p.id}" ${p.id === S.boot.active ? "selected" : ""}>${esc(p.name)}${p.id === S.boot.active ? ` (${t("active")})` : ""}</option>`).join("")}
          </select>
        </label>
        <div class="actions" style="margin-top:14px">
          <button class="btn" type="button" data-close>${t("cancel")}</button>
          <button class="btn primary" id="gh_submit_btn" type="button">${t("add_app_btn")}</button>
        </div>
      </form>`);

    const repoInput = $("#gh_repo");
    const nameInput = $("#gh_name");
    const descInput = $("#gh_desc");
    const assetInput = $("#gh_asset");
    const silentInput = $("#gh_silent");
    const statusSpan = $("#gh_status");
    const fetchBtn = $("#gh_fetch_btn");
    const submitBtn = $("#gh_submit_btn");
    const profileSelect = $("#gh_profile");
    let currentIconUrl = "";

    const updateIconPreview = (url) => {
      currentIconUrl = url || "";
      const box = $("#gh_icon_preview");
      if (!box) return;
      if (currentIconUrl) {
        box.innerHTML = `<img src="${esc(currentIconUrl)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:8px">`;
      } else {
        box.innerHTML = icon("github", "i");
      }
    };

    const doFetch = async () => {
      const val = repoInput.value.trim();
      if (!val) return;
      statusSpan.textContent = t("fetching");
      statusSpan.style.color = "var(--text-muted)";
      try {
        const r = await api("fetch_github_repo", val, S.lang);
        if (r && r.ok) {
          if (r.name) nameInput.value = r.name;
          if (r.desc) descInput.value = r.desc;
          updateIconPreview(r.icon_url || "");
          if (r.asset_name) {
            statusSpan.textContent = t("found_asset", { f: r.asset_name });
            statusSpan.style.color = "var(--ok)";
          } else {
            statusSpan.textContent = r.repo;
          }
        } else {
          statusSpan.textContent = r.error || t("invalid_repo");
          statusSpan.style.color = "var(--warn)";
        }
      } catch (err) {
        statusSpan.textContent = err.message || "";
        statusSpan.style.color = "var(--err)";
      }
    };

    fetchBtn.onclick = doFetch;
    repoInput.addEventListener("blur", () => { if (repoInput.value.trim() && (!nameInput.value.trim() || !descInput.value.trim())) doFetch(); });
    repoInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); doFetch(); } });

    submitBtn.onclick = async () => {
      const repo = repoInput.value.trim();
      if (!repo) {
        statusSpan.textContent = t("invalid_repo");
        statusSpan.style.color = "var(--err)";
        repoInput.focus();
        return;
      }
      const targetPid = profileSelect ? profileSelect.value : S.boot.active;
      submitBtn.disabled = true;
      try {
        const res = await api("add_github_app", repo, nameInput.value.trim(), descInput.value.trim(),
                              "github", assetInput.value.trim(), silentInput.value.trim(), currentIconUrl, S.lang, targetPid);
        if (res && res.ok) {
          closeModal();
          const pObj = S.boot.profiles.find((x) => x.id === targetPid);
          const pName = pObj ? pObj.name : "";
          toast(t("app_added_to_profile_toast", { name: res.app.name, profile: pName }));
          await refreshBoot();
          await loadCatalog();
          renderList();
        } else {
          statusSpan.textContent = res.error || t("invalid_repo");
          statusSpan.style.color = "var(--err)";
          submitBtn.disabled = false;
        }
      } catch (err) {
        statusSpan.textContent = err.message || "Error";
        statusSpan.style.color = "var(--err)";
        submitBtn.disabled = false;
      }
    };
  }

  async function exportScript() {
    const r = await api("export_script", selectedUsable());
    const name = "keystone-install" + r.ext;
    if (S.boot.native_dialogs) {
      const p = await api("save_text", name, r.text);
      if (p) toast(t("saved_to", { p }));
      return;
    }
    modal(`<h2>${t("export_script")}</h2><pre class="log" style="max-height:50vh;border-radius:8px">${esc(r.text)}</pre>
      <div class="actions"><button class="btn" data-act="copy-script">${t("copy")}</button><button class="btn primary" data-close>${t("close")}</button></div>`);
    $("[data-act=copy-script]").onclick = () => navigator.clipboard.writeText(r.text).then(() => toast(t("copied")));
  }

  // ================================================================== TWEAKS
  async function loadTweaks() {
    S.tweaks = await api("get_tweaks");
    if (S.view === "tweaks") viewTweaks();
  }

  function filteredTweaks() {
    if (!S.tweaks) return [];
    const q = (S.tf.q || "").trim().toLowerCase();
    const show = S.tf.show || "all";
    return S.tweaks.filter((x) => {
      if (show === "active" && !x.state) return false;
      if (show === "admin" && !x.admin) return false;
      if (q) {
        const text = (x.id + " " + (x.name ? x.name.tr + " " + x.name.en : "") + " " +
                      (x.desc ? x.desc.tr + " " + x.desc.en : "") + " " +
                      (x.warn ? x.warn.tr + " " + x.warn.en : "") + " " +
                      x.category + " " + t("tcat_" + x.category)).toLowerCase();
        if (!text.includes(q)) return false;
      }
      return true;
    });
  }

  function viewTweaks() {
    if (!S.tweaks) {
      $("#main").innerHTML = `<div class="page"><div class="page-head"><div><h1>${t("tweaks_title")}</h1></div></div>${'<div class="skeleton"></div>'.repeat(4)}</div>`;
      loadTweaks();
      return;
    }

    const totalTweaks = S.tweaks.length;
    const activeTweaks = S.tweaks.filter((x) => x.state === true).length;
    const isCards = S.tf.layout !== "list";

    $("#main").innerHTML = `<div class="page tweaks-page">
      <div class="tweaks-deck">
        <div class="tweaks-hero">
          <div class="tweaks-hero-info">
            <div class="tweaks-pill-row">
              <span class="tweaks-os-tag">${OS_LABEL[S.boot.system.os]}</span>
              <span class="tweaks-stat-chip ${S.boot.admin ? "admin-on" : ""}">
                ${icon("shield", "i-sm")} <span>${S.boot.admin ? t("admin_yes") : t("admin_no")}</span>
              </span>
            </div>
            <h1>${t("tweaks_title")}</h1>
            <p class="tweaks-subtitle">${t("tweaks_stat_summary", { n: totalTweaks, a: activeTweaks })}</p>
          </div>
          <div class="tweaks-hero-actions">
            <label class="search tweaks-search">
              ${icon("search")}
              <span class="sr">${t("search")}</span>
              <input id="tq" type="search" placeholder="${t("search_tweaks")}" value="${esc(S.tf.q)}" autocomplete="off">
              <button class="search-clear-btn" data-act="clear-tweaks-search-input" title="${t("clear")}" ${S.tf.q ? "" : "hidden"}>✕</button>
              <kbd>Ctrl K</kbd>
            </label>
          </div>
        </div>

        <div class="tweaks-filter-bar">
          <div class="tweaks-status-filters">
            <span class="seg" role="group">
              <button data-tshow="all" aria-pressed="${S.tf.show === "all"}">${t("all")}</button>
              <button data-tshow="active" aria-pressed="${S.tf.show === "active"}">${t("filter_active")}</button>
              <button data-tshow="admin" aria-pressed="${S.tf.show === "admin"}">${t("admin_needed")}</button>
            </span>
          </div>
          <span class="grow"></span>
          <div class="tweaks-layout-filters">
            <span class="seg layout-toggle" role="group" aria-label="${t("layout")}">
              <button data-tlayout="cards" aria-pressed="${isCards}" title="${t("layout_cards")}" aria-label="${t("layout_cards")}">${icon("grid")}</button>
              <button data-tlayout="list" aria-pressed="${!isCards}" title="${t("layout_list")}" aria-label="${t("layout_list")}">${icon("list")}</button>
            </span>
          </div>
        </div>
      </div>

      <div id="tweaks-content" class="tweaks-content-wrap"></div>
    </div>`;

    renderTweaksList();

    const tq = $("#tq");
    if (tq) {
      tq.addEventListener("input", () => {
        S.tf.q = tq.value;
        renderTweaksList();
        const clearBtn = $("[data-act=clear-tweaks-search-input]");
        if (clearBtn) clearBtn.hidden = !tq.value;
      });
    }

    if (S.boot && S.boot.target_tweak) {
      const targetId = S.boot.target_tweak;
      S.boot.target_tweak = null;
      if (isLockId(targetId)) {
        S.lockTimeoutPanelOpen = true;
      }
      setTimeout(() => {
        const row = $(`[data-tweak-row="${targetId}"]`);
        if (row) {
          row.scrollIntoView({ behavior: "smooth", block: "center" });
          row.classList.add("tweak-focus-glow");
          setTimeout(() => row.classList.remove("tweak-focus-glow"), 3500);
        }
      }, 100);
    }
  }

  function renderTweaksList() {
    const box = $("#tweaks-content");
    if (!box) return;
    const list = filteredTweaks();
    const q = (S.tf.q || "").trim();
    if (!list.length) {
      box.innerHTML = `<div class="tweaks-empty-state">
        <div class="empty-icon">${icon("search")}</div>
        <h3>${t("no_tweaks_title")}</h3>
        <p>${q ? t("no_tweaks_sub", { q }) : t("no_results")}</p>
        <button class="btn primary small" data-act="clear-tweaks-search">${t("reset_tweak_filter")}</button>
      </div>`;
      return;
    }

    const allCats = S.boot.tweak_categories.filter((c) => S.tweaks.some((x) => x.category === c));
    const isCards = S.tf.layout !== "list";

    if (isCards) {
      const matchingCats = allCats.filter((c) => list.some((x) => x.category === c));
      let selectedCat = S.tf.cat;
      if (!matchingCats.includes(selectedCat)) {
        selectedCat = matchingCats[0] || allCats[0];
        S.tf.cat = selectedCat;
      }

      const catTweaks = list.filter((x) => x.category === selectedCat);
      const catActiveCount = catTweaks.filter((x) => x.state === true).length;

      box.innerHTML = `
        <div class="tcat-cards-grid" role="region" aria-label="${t("categories")}">
          ${allCats.map((c) => {
            const cTweaks = list.filter((x) => x.category === c);
            const isMatch = matchingCats.includes(c);
            return tcatCard(c, cTweaks, c === selectedCat, isMatch);
          }).join("")}
        </div>

        <div class="tcat-features-deck" id="cat-features-deck">
          <div class="tcat-features-header">
            <div class="tcat-features-title-wrap">
              <span class="tcat-features-icon c-${selectedCat}">${icon(CAT_ICONS[selectedCat] || "tweaks")}</span>
              <div>
                <h2 class="tcat-features-title">${t("showing_category", { cat: t("tcat_" + selectedCat) })}</h2>
                <p class="tcat-features-sub">${t("tcat_desc_" + selectedCat) || ""} · ${t("active_ratio", { a: catActiveCount, t: catTweaks.length })}</p>
              </div>
            </div>
          </div>
          <div class="tweaks-grid">
            ${catTweaks.map(tweakCard).join("")}
          </div>
        </div>
      `;
    } else {
      const catsToShow = allCats.filter((c) => list.some((x) => x.category === c));
      box.innerHTML = catsToShow.map((c) => {
        const catTweaks = list.filter((x) => x.category === c);
        const activeCount = catTweaks.filter((x) => x.state === true).length;
        return `<section class="tweak-list-group" id="tcat-${c}" aria-label="${t("tcat_" + c)}">
          <div class="tcat-list-header">
            <span class="tcat-icon-badge c-${c}">${icon(CAT_ICONS[c] || "tweaks", "i-sm")}</span>
            <h2 class="tcat-list-title">${t("tcat_" + c)}</h2>
            <span class="tcat-count-badge">${activeCount} / ${catTweaks.length}</span>
          </div>
          <div class="panel">
            <div class="list">
              ${catTweaks.map(tweakListRow).join("")}
            </div>
          </div>
        </section>`;
      }).join("");
    }
  }

  function tcatCard(c, cTweaks, isSelected, isMatch) {
    const total = cTweaks.length;
    const active = cTweaks.filter((x) => x.state === true).length;
    const allCount = S.tweaks.filter((x) => x.category === c).length;
    const allActive = S.tweaks.filter((x) => x.category === c && x.state === true).length;
    const pct = allCount ? Math.round((allActive / allCount) * 100) : 0;

    return `<div class="tcat-card ${isSelected ? "is-selected" : ""} ${isMatch ? "" : "dim"}" data-tcat-card="${c}" role="button" tabindex="0" aria-pressed="${isSelected}">
      <div class="tcat-card-top">
        <span class="tcat-card-icon c-${c}">${icon(CAT_ICONS[c] || "tweaks")}</span>
        <span class="tcat-card-badge ${allActive ? "has-active" : ""}" title="${allActive} / ${allCount} ${t("tweak_active")}">${allActive} / ${allCount}</span>
      </div>
      <div class="tcat-card-body">
        <h3 class="tcat-card-name">${t("tcat_" + c)}</h3>
        <p class="tcat-card-desc">${t("tcat_desc_" + c) || ""}</p>
      </div>
      <div class="tcat-card-foot">
        <span class="tcat-card-indicator">
          <span class="indicator-arrow">${isSelected ? "▲" : "▼"}</span>
          <span>${t("open_features")}</span>
        </span>
        <div class="tcat-card-meter" title="${pct}% ${t("tweak_active")}">
          <div class="tcat-card-meter-fill" style="width:${pct}%"></div>
        </div>
      </div>
    </div>`;
  }

  function tweakListRow(x) {
    const busy = S.tweakBusy[x.id];
    const isLockTimeout = isLockId(x.id);
    const active = x.state === true;

    const badges = [
      x.admin ? `<span class="tag admin-tag">${icon("shield", "i-sm")} <span>${t("admin_needed")}</span></span>` : "",
      x.risk === "high" || x.risk === "medium" ? `<span class="tag warn">⚠ ${t(x.risk === "high" ? "risky_high" : "risky")}</span>` : "",
      x.restart ? `<span class="tag restart-tag">↻ ${t("restart_note", { x: x.restart })}</span>` : "",
      x.recommended ? `<span class="tag rec-tag">★ ${t("recommended")}</span>` : "",
    ].filter(Boolean).join("");

    let curStr = "";
    let isOpen = false;
    let selSec = 1800;
    let isCustom = false;
    let customVal = 30;

    if (isLockTimeout) {
      const curSec = x.current_seconds !== undefined ? x.current_seconds : 1800;
      curStr = formatTimeout(curSec);
      selSec = S.lockTimeoutSelected;
      if (selSec === undefined) selSec = TIMEOUT_PRESETS.some((p) => p.sec === curSec) ? curSec : "custom";
      customVal = S.lockTimeoutCustom || (curSec ? Math.max(1, Math.round(curSec / 60)) : 30);
      isCustom = selSec === "custom";
      isOpen = S.lockTimeoutPanelOpen !== false;
    }

    let ctl;
    if (x.id === "reboot_to_bios_script") {
      ctl = `<button class="btn small primary tcard-download-btn" data-act="download-bios-script" title="${t("download_script")}">
        ${icon("download", "i-sm")} <span>${t("download_script")}</span>
      </button>`;
    } else if (isLockTimeout) {
      ctl = `<button class="btn small tcard-cfg-btn" data-toggle-timeout-panel title="${t("configure")}">
        <span>${esc(curStr)}</span> <span class="cfg-arrow">${isOpen ? "▲" : "▼"}</span>
      </button>`;
    } else if (x.action) {
      ctl = `<button class="btn small tcard-run-btn" data-tweak-run="${x.id}" ${busy ? "disabled" : ""} title="${t("run")}">
        ${icon("play", "i-sm")} <span>${t("run")}</span>
      </button>`;
    } else if (x.state === null) {
      ctl = `<span class="toolbar tcard-split">
        <button class="btn small" data-tweak-do="${x.id}" data-a="revert">${t("revert")}</button>
        <button class="btn small primary" data-tweak-do="${x.id}" data-a="apply">${t("apply")}</button>
      </span>`;
    } else {
      ctl = `<input type="checkbox" class="sw tcard-sw" role="switch" data-tweak="${x.id}" aria-label="${esc(L(x.name))}" ${x.state ? "checked" : ""} ${busy ? 'disabled data-busy="true"' : ""}>`;
    }

    const subPanel = isLockTimeout && isOpen ? `
      <div class="lock-timeout-panel" style="margin: 8px 16px 12px;">
        <div class="lt-header">
          <span class="lt-title">${t("select_timeout_preset")}:</span>
          <span class="lt-cur">${t("current_setting")}: <b>${esc(curStr)}</b></span>
        </div>
        <div class="seg lt-presets">
          ${TIMEOUT_PRESETS.map((p) => `<button data-select-timeout="${p.sec}" aria-pressed="${selSec === p.sec}">${esc(presetLabel(p))}</button>`).join("")}
          <button data-select-timeout="custom" aria-pressed="${isCustom}">${t("custom")}...</button>
        </div>
        ${isCustom ? `
          <div class="lt-custom">
            <label>${t("custom_duration")}:</label>
            <input type="number" min="1" max="1440" value="${customVal}" id="lock-timeout-custom-val" class="input">
            <span class="label-sm">${t("minutes")}</span>
          </div>
        ` : ""}
        <div class="lt-actions">
          <button class="btn small primary" data-apply-timeout>${t("apply_timeout")}</button>
          <button class="btn small" data-close-timeout-panel>${t("hide_panel")}</button>
        </div>
      </div>` : "";

    return `<div class="tweak-list-item ${active ? "is-active" : ""}" data-tweak-row="${x.id}">
      <div class="row tweak-list-row">
        <span class="tcard-status-dot ${active ? "on" : (x.action ? "act" : "off")}"></span>
        <span class="body">
          <span class="title">${esc(L(x.name))} ${badges}</span>
          <span class="desc">${esc(L(x.desc))}</span>
          ${x.warn && x.warn.tr ? `<span class="desc warn-note">⚠ ${esc(L(x.warn))}</span>` : ""}
        </span>
        <span class="ctl-wrap">${ctl}</span>
      </div>
      ${subPanel}
    </div>`;
  }

  const TIMEOUT_PRESETS = [
    { sec: 60, label_tr: "1 dk (Varsayılan)", label_en: "1 min (Default)" },
    { sec: 300, label_tr: "5 dk", label_en: "5 min" },
    { sec: 600, label_tr: "10 dk", label_en: "10 min" },
    { sec: 900, label_tr: "15 dk", label_en: "15 min" },
    { sec: 1800, label_tr: "30 dk (Tavsiye edilen)", label_en: "30 min (Recommended)" },
    { sec: 3600, label_tr: "1 saat", label_en: "1 hour" },
    { sec: 0, label_tr: "Asla (Kapanmasın)", label_en: "Never" },
  ];

  const isLockId = (id) => id === "lock_screen_timeout_extend" || id === "mac_display_sleep";
  const osDefaultSec = () => (S.boot.system.os === "macos" ? 600 : 60);
  function presetLabel(p) {
    const lbl = S.lang === "tr" ? p.label_tr : p.label_en;
    return p.sec === 60 && osDefaultSec() !== 60 ? lbl.replace(/ \((Varsayılan|Default)\)/, "") : lbl;
  }

  function formatTimeout(sec) {
    if (sec === 0) return t("timeout_never");
    if (sec < 60) return sec + " s";
    if (sec % 3600 === 0) return (sec / 3600) + (S.lang === "tr" ? " saat" : " hr");
    if (sec >= 3600) {
      const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
      return h + (S.lang === "tr" ? " sa " : " hr ") + (m ? m + (S.lang === "tr" ? " dk" : " min") : "");
    }
    return Math.round(sec / 60) + (S.lang === "tr" ? " dk" : " min");
  }

  function tweakCard(x) {
    const busy = S.tweakBusy[x.id];
    const isLockTimeout = isLockId(x.id);
    const active = x.state === true;

    const badges = [
      x.admin ? `<span class="tag admin-tag" title="${t("admin_needed")}">${icon("shield", "i-sm")} <span>${t("admin_needed")}</span></span>` : "",
      x.risk === "high" || x.risk === "medium" ? `<span class="tag warn" title="${t(x.risk === "high" ? "risky_high" : "risky")}">⚠ ${t(x.risk === "high" ? "risky_high" : "risky")}</span>` : "",
      x.restart ? `<span class="tag restart-tag" title="${t("restart_note", { x: x.restart })}">↻ ${t("restart_note", { x: x.restart })}</span>` : "",
      x.recommended ? `<span class="tag rec-tag">★ ${t("recommended")}</span>` : "",
    ].filter(Boolean).join("");

    let curStr = "";
    let isOpen = false;
    let selSec = 1800;
    let isCustom = false;
    let customVal = 30;

    if (isLockTimeout) {
      const curSec = x.current_seconds !== undefined ? x.current_seconds : 1800;
      curStr = formatTimeout(curSec);
      selSec = S.lockTimeoutSelected;
      if (selSec === undefined) {
        selSec = TIMEOUT_PRESETS.some((p) => p.sec === curSec) ? curSec : "custom";
      }
      customVal = S.lockTimeoutCustom || (curSec ? Math.max(1, Math.round(curSec / 60)) : 30);
      isCustom = selSec === "custom";
      isOpen = S.lockTimeoutPanelOpen !== false;
    }

    let ctl;
    if (x.id === "reboot_to_bios_script") {
      ctl = `<button class="btn small primary tcard-download-btn" data-act="download-bios-script" title="${t("download_script")}">
        ${icon("download", "i-sm")} <span>${t("download_script")}</span>
      </button>`;
    } else if (isLockTimeout) {
      ctl = `<button class="btn small tcard-cfg-btn" data-toggle-timeout-panel title="${t("configure")}">
        <span>${esc(curStr)}</span> <span class="cfg-arrow">${isOpen ? "▲" : "▼"}</span>
      </button>`;
    } else if (x.action) {
      ctl = `<button class="btn small tcard-run-btn" data-tweak-run="${x.id}" ${busy ? "disabled" : ""} title="${t("run")}">
        ${icon("play", "i-sm")} <span>${t("run")}</span>
      </button>`;
    } else if (x.state === null) {
      ctl = `<span class="toolbar tcard-split">
        <button class="btn small" data-tweak-do="${x.id}" data-a="revert">${t("revert")}</button>
        <button class="btn small primary" data-tweak-do="${x.id}" data-a="apply">${t("apply")}</button>
      </span>`;
    } else {
      ctl = `<label class="tcard-sw-wrap" title="${active ? t("tweak_active") : t("tweak_inactive")}">
        <input type="checkbox" class="sw tcard-sw" role="switch" data-tweak="${x.id}" aria-label="${esc(L(x.name))}" ${x.state ? "checked" : ""} ${busy ? 'disabled data-busy="true"' : ""}>
      </label>`;
    }

    const subPanel = isLockTimeout && isOpen ? `
      <div class="lock-timeout-panel">
        <div class="lt-header">
          <span class="lt-title">${t("select_timeout_preset")}:</span>
          <span class="lt-cur">${t("current_setting")}: <b>${esc(curStr)}</b></span>
        </div>
        <div class="seg lt-presets">
          ${TIMEOUT_PRESETS.map((p) => `<button data-select-timeout="${p.sec}" aria-pressed="${selSec === p.sec}">${esc(presetLabel(p))}</button>`).join("")}
          <button data-select-timeout="custom" aria-pressed="${isCustom}">${t("custom")}...</button>
        </div>
        ${isCustom ? `
          <div class="lt-custom">
            <label>${t("custom_duration")}:</label>
            <input type="number" min="1" max="1440" value="${customVal}" id="lock-timeout-custom-val" class="input">
            <span class="label-sm">${t("minutes")}</span>
          </div>
        ` : ""}
        <div class="lt-actions">
          <button class="btn small primary" data-apply-timeout>${t("apply_timeout")}</button>
          <button class="btn small" data-close-timeout-panel>${t("hide_panel")}</button>
        </div>
      </div>` : "";

    return `<div class="tweak-card ${active ? "is-active" : ""} ${x.action ? "is-action" : ""} ${busy ? "is-busy" : ""}" data-tweak-row="${x.id}">
      <div class="tcard-top">
        <div class="tcard-title-group">
          <div class="tcard-header-bar">
            <span class="tcard-status-dot ${active ? "on" : (x.action ? "act" : "off")}"></span>
            <h3 class="tcard-title">${esc(L(x.name))}</h3>
          </div>
          ${badges ? `<div class="tcard-badges">${badges}</div>` : ""}
        </div>
        <div class="tcard-ctl">${ctl}</div>
      </div>
      <p class="tcard-desc">${esc(L(x.desc))}</p>
      ${x.warn && x.warn.tr ? `<div class="tcard-warn-banner"><span class="warn-sym">⚠</span><span>${esc(L(x.warn))}</span></div>` : ""}
      ${subPanel}
      <div class="tcard-foot">
        <span class="tcard-state-pill ${active ? "on" : (x.action ? "act" : "off")}">
          <span class="state-dot"></span>
          <span>${active ? t("tweak_active") : (x.id === "reboot_to_bios_script" ? t("tweak_downloadable") : (x.action ? t("tweak_action") : t("tweak_inactive")))}</span>
        </span>
        <span class="tcard-cat-name">${t("tcat_" + x.category)}</span>
      </div>
    </div>`;
  }

  function warnBox(x) {
    return new Promise((res) => {
      modalResolve = res;
      modal(`<h2>${esc(L(x.name))}</h2>
        <p style="margin:0"><span class="tag warn">${t(x.risk === "high" ? "risky_high" : "risky")}</span></p>
        <p style="margin:8px 0">⚠ ${esc(x.warn && x.warn.tr ? L(x.warn) : t("risky_confirm"))}</p>
        <p class="muted" style="margin:0">${t("risky_ask")}</p>
        <div class="actions"><button class="btn" data-mres="0">${t("cancel")}</button><button class="btn primary" data-mres="1">${t("apply_anyway")}</button></div>`);
    });
  }

  function adminConfirmBox(x) {
    return new Promise((res) => {
      modalResolve = res;
      modal(`<h2>${t("admin_needed_title")}</h2>
        <p style="margin:8px 0">${esc(t("admin_needed_confirm", { name: L(x.name) }))}</p>
        <div class="actions"><button class="btn" data-mres="0">${t("cancel")}</button><button class="btn primary" data-mres="1">${t("admin_relaunch_btn")}</button></div>`);
    });
  }

  async function runTweak(id, action) {
    const x = S.tweaks.find((y) => y.id === id);
    if (!x) return;
    if (id === "reboot_to_bios_script") {
      const btn = $("[data-act=download-bios-script]");
      if (btn) btn.click();
      return;
    }
    if (x.admin && S.boot.can_elevate) {
      const ok = await adminConfirmBox(x);
      if (ok) {
        await api("relaunch_admin", x.id, "tweaks");
      } else {
        viewTweaks();
      }
      return;
    }
    if (action === "apply" && (x.risk === "high" || x.risk === "medium") && !(await warnBox(x))) { viewTweaks(); return; }
    S.tweakBusy[id] = true;
    if (!x.action && x.state !== null) x.state = action === "apply";
    viewTweaks();
    if (isLockId(id)) {
      const sec = action === "apply"
        ? (S.lockTimeoutSelected && S.lockTimeoutSelected !== "custom" ? S.lockTimeoutSelected : (S.lockTimeoutCustom ? S.lockTimeoutCustom * 60 : 1800))
        : 60;
      const r = await api("set_lock_screen_timeout", sec, action !== "apply");
      if (r && r.ok === false) toast(r.error || "error", true);
      S.tweakBusy[id] = false;
      await loadTweaks();
      return;
    }
    await api("tweaks_run", [id], action);
  }

  // ================================================================== STARTUP
  const SU_KINDS = ["registry", "folder", "task", "service", "logon"];
  const suSig = (x) => S.startupSig[x.id] || null;

  async function loadStartup() {
    S.startupLoading = true;
    try { S.startup = await api("startup_list"); } catch (e) { S.startup = { supported: false, entries: [], snapshot: {}, error: e.message }; }
    S.startupLoading = false;
    if (S.view === "startup") viewStartup();
    const ids = S.startup.entries.map((x) => x.id);
    if (!ids.length) return;
    api("startup_icons", ids).then((r) => { Object.assign(S.startupIcons, r); if (S.view === "startup") renderStartupList(); }).catch(() => { /* icons are optional */ });
    const need = ids.filter((id) => !(id in S.startupSig));
    if (!need.length) return;
    S.startupInspecting = true;
    if (S.view === "startup") viewStartup();
    try {
      const r = await api("startup_inspect", need);
      for (const id of need) S.startupSig[id] = r[id] || null;     // null = could not be judged: stays visible
    } catch (e) {
      for (const id of need) S.startupSig[id] = null;
    }
    S.startupInspecting = false;
    if (S.view === "startup") viewStartup();
  }

  function suHidden(x) {
    if (!S.sf.hideMs) return false;
    if (x.suspicious) return false;       // a changed logon point is never tucked away, whoever signed its target
    const sig = suSig(x);
    if (sig) return !!sig.microsoft;
    // Not judged yet: keep the long Microsoft lists out of sight while signatures are being checked.
    return S.startupInspecting && ["task", "service", "logon"].includes(x.kind) && !(x.id in S.startupSig);
  }

  const suChanged = (x) => { const sn = (S.startup && S.startup.snapshot) || {}; return (sn.added || []).includes(x.id) || (sn.changed || []).includes(x.id); };

  function filteredStartup() {
    const q = S.sf.q.trim().toLowerCase();
    return (S.startup ? S.startup.entries : []).filter((x) => {
      if (suHidden(x)) return false;
      if (S.sf.show === "enabled" && !x.enabled) return false;
      if (S.sf.show === "disabled" && x.enabled) return false;
      if (S.sf.show === "admin" && !(x.needs_admin || x.runs_elevated)) return false;
      if (S.sf.show === "changed" && !suChanged(x)) return false;
      const sig = suSig(x);
      return !q || (x.name + " " + x.command + " " + x.location + " " + (sig ? sig.publisher : "")).toLowerCase().includes(q);
    });
  }

  function viewStartup() {
    if (!S.startup) {
      $("#main").innerHTML = `<div class="page"><div class="page-head"><div><h1>${t("startup_title")}</h1></div></div>${'<div class="skeleton"></div>'.repeat(4)}</div>`;
      if (!S.startupLoading) loadStartup();
      return;
    }
    const all = S.startup.entries;
    const sn = S.startup.snapshot || {};
    const nChanged = all.filter((x) => !suHidden(x) && suChanged(x)).length;     // the count matches what the filter shows
    const hiddenMs = all.filter((x) => S.sf.hideMs && suSig(x) && suSig(x).microsoft).length;
    const filters = ["all", "enabled", "disabled", "admin"].concat(sn.has ? ["changed"] : []);
    $("#main").innerHTML = `<div class="page">
      <div class="page-head">
        <div><h1>${t("startup_title")}</h1><p>${S.startup.supported ? t("startup_sub", { a: all.filter((x) => x.enabled).length, n: all.length }) : t("startup_unsupported")}</p></div>
        <div style="display:flex;gap:8px;align-items:center">
          <label class="search">${icon("search")}<span class="sr">${t("search")}</span><input id="sq" type="search" placeholder="${t("search")}" value="${esc(S.sf.q)}" autocomplete="off"><kbd>Ctrl K</kbd></label>
          <button class="btn small" data-act="startup-refresh" style="height:36px" title="${t("startup_refresh")}">${icon("refresh", "i-sm")}<span>${t("startup_refresh")}</span></button>
        </div>
      </div>
      <div class="toolbar su-toolbar">
        <span class="seg" role="group">${filters.map((k) => `<button data-sshow="${k}" aria-pressed="${S.sf.show === k}">${t("startup_f_" + k)}${k === "changed" ? ` (${nChanged})` : ""}</button>`).join("")}</span>
        <label class="su-switch"><input type="checkbox" class="sw" data-su-hidems ${S.sf.hideMs ? "checked" : ""}><span>${t("startup_hide_ms")}${hiddenMs ? ` <span class="muted">· ${t("startup_hidden_n", { n: hiddenMs })}</span>` : ""}</span></label>
        <span class="grow"></span>
        ${S.boot.system.is_admin ? "" : `<span class="label-sm">${icon("shield", "i-sm")} ${t("admin_no")}</span>`}
      </div>
      <div class="su-snap">
        <span class="su-snap-info">${icon("camera", "i-sm")} ${sn.has ? t("startup_snap_info", { d: fmtDate(sn.time), n: sn.count }) : t("startup_snap_none")}</span>
        <button class="btn small" data-act="startup-snapshot" title="${t("startup_snap_tip")}">${t("startup_snap_save")}</button>
      </div>
      ${(sn.removed || []).length ? `<details class="su-removed"><summary>${t("startup_removed", { n: sn.removed.length })}</summary><ul>${sn.removed.map((r) => `<li><b>${esc(r.name)}</b> <span class="muted">${esc(r.location)}</span></li>`).join("")}</ul></details>` : ""}
      ${S.startupInspecting ? `<p class="label-sm su-checking-note">${icon("refresh", "i-sm")} ${t("startup_checking_note")}</p>` : ""}
      <div id="startup-content"></div>
      <p class="label-sm" style="margin:14px 2px 0">${t("startup_note")}</p>
    </div>`;
    renderStartupList();
    const sq = $("#sq");
    if (sq) sq.addEventListener("input", () => { S.sf.q = sq.value; renderStartupList(); });
  }

  function renderStartupList() {
    const box = $("#startup-content");
    if (!box) return;
    const list = filteredStartup();
    if (!list.length) {
      box.innerHTML = `<div class="tweaks-empty-state"><div class="empty-icon">${icon("search")}</div><h3>${t("startup_empty")}</h3></div>`;
      return;
    }
    box.innerHTML = SU_KINDS.map((k) => {
      const rows = list.filter((x) => x.kind === k);
      if (!rows.length) return "";
      return `<section class="su-group" aria-label="${t("startup_g_" + k)}">
        <div class="su-head">
          <span class="su-head-ico">${icon("startup", "i-sm")}</span>
          <h2>${t("startup_g_" + k)}</h2>
          <span class="su-count">${rows.filter((x) => x.enabled).length} / ${rows.length}</span>
        </div>
        ${k === "logon" ? `<p class="label-sm su-group-note">${t("startup_logon_note")}</p>` : ""}
        <div class="su-list">${rows.map(startupRow).join("")}</div>
      </section>`;
    }).join("");
  }

  function suSigTag(x) {
    const sig = suSig(x);
    if (!sig) return x.id in S.startupSig || !S.startupInspecting ? "" : `<span class="tag su-checking">${t("startup_checking")}</span>`;
    if (sig.microsoft) return `<span class="tag ok-tag" title="${t("startup_signed_by", { n: "Microsoft" })}">✓ Microsoft</span>`;
    if (sig.signature === "valid") return `<span class="tag ok-tag" title="${esc(t("startup_signed_by", { n: sig.publisher || "?" }))}">✓ ${esc(sig.publisher || t("startup_signed"))}</span>`;
    if (sig.signature === "unsigned") return `<span class="tag warn">${t("startup_unsigned")}</span>`;
    if (sig.signature === "invalid") return `<span class="tag err-tag">⚠ ${t("startup_badsig")}</span>`;
    return "";
  }

  function suVtBadge(x) {
    const r = S.startupVt[x.id];
    if (!r) return "";
    if (r === "loading") return `<span class="su-vt">${t("startup_vt_loading")}</span>`;
    if (r.ok) {
      const cls = r.malicious > 0 ? "err" : r.suspicious > 0 ? "warn" : "ok";
      return `<button class="su-vt ${cls}" data-url="${esc(r.link)}" title="${t("startup_vt_open")}">VT ${r.malicious + r.suspicious} / ${r.total}</button>`;
    }
    if (r.error === "not_found") return `<button class="su-vt" data-url="${esc(r.link)}" title="${t("startup_vt_open")}">${t("startup_vt_unknown")}</button>`;
    return `<span class="su-vt warn">${esc(suVtError(r))}</span>`;
  }

  function suVtError(r) {
    const e = r.error;
    if (e === "rate_limit") return t("startup_vt_rate", { s: r.retry_after || 60 });
    if (e === "bad_key") return t("startup_vt_badkey");
    if (e === "network") return t("startup_vt_network");
    if (e === "no_file") return t("startup_no_file");
    if (e === "no_data") return t("startup_vt_nodata");
    if (e === "disabled" || e === "no_key") return t("startup_vt_off");
    return e || t("startup_failed");
  }

  function startupRow(x) {
    const busy = S.startupBusy[x.id];
    const sn = (S.startup && S.startup.snapshot) || {};
    const ico = S.startupIcons[x.id]
      ? `<img class="su-ico" src="${esc(S.startupIcons[x.id])}" alt="" loading="lazy">`
      : `<span class="su-ico su-tile ${hue(x.id)}">${esc(mono(x.name))}</span>`;
    const tags = [
      (sn.added || []).includes(x.id) ? `<span class="tag new-tag">${t("startup_new")}</span>` : "",
      (sn.changed || []).includes(x.id) ? `<span class="tag new-tag">${t("startup_changed")}</span>` : "",
      x.kind === "logon" ? "" : `<span class="tag">${t(x.scope === "machine" ? "startup_machine" : "startup_user")}</span>`,
      suSigTag(x),
      x.suspicious ? `<span class="tag err-tag">⚠ ${t("startup_suspicious")}</span>` : "",
      x.needs_admin ? `<span class="tag admin-tag" title="${t("startup_needs_admin_tip")}">${icon("shield", "i-sm")} <span>${t("admin_needed")}</span></span>` : "",
      x.runs_elevated ? `<span class="tag admin-tag" title="${t("startup_elevated_tip")}">${icon("shield", "i-sm")} <span>${t("startup_elevated")}</span></span>` : "",
      x.protected ? `<span class="tag warn" title="${t("startup_protected_" + x.protected)}">🔒 ${t("startup_protected")}</span>` : "",
      x.exists === false ? `<span class="tag warn">⚠ ${t("startup_missing")}</span>` : "",
      x.readonly ? `<span class="tag">${t("startup_readonly")}</span>` : "",
      x.kind === "registry" && !x.can_toggle ? `<span class="tag">${t("startup_once")}</span>` : "",
    ].filter(Boolean).join("");
    const acts = [
      x.can_file ? `<button class="btn small ghost su-act" data-startup-reveal="${esc(x.id)}" data-what="file" title="${t("startup_open_file_tip")}">${icon("folder", "i-sm")}<span>${t("startup_open_file")}</span></button>` : "",
      x.can_registry ? `<button class="btn small ghost su-act" data-startup-reveal="${esc(x.id)}" data-what="registry" title="${t("startup_open_reg_tip")}">${icon("key", "i-sm")}<span>${t("startup_open_reg")}</span></button>` : "",
      x.can_file ? `<button class="btn small ghost su-act" data-startup-vt="${esc(x.id)}" title="${S.boot.settings.vt_enabled && S.boot.settings.vt_key_set ? t("startup_vt_tip_on") : t("startup_vt_tip_off")}">${icon("scan", "i-sm")}<span>VirusTotal</span></button>` : "",
      suVtBadge(x),
    ].filter(Boolean).join("");
    let ctl = "";
    if (x.kind === "service") {
      ctl = `<select class="su-select" data-startup-start="${esc(x.id)}" aria-label="${t("startup_start_type")}" ${x.protected || busy ? "disabled" : ""}>
        ${["auto", "manual", "disabled"].map((m) => `<option value="${m}" ${x.start === m ? "selected" : ""}>${t("startup_start_" + m)}${m === "auto" && x.delayed ? " · " + t("startup_delayed") : ""}</option>`).join("")}
      </select>`;
    } else if (x.can_toggle) {
      ctl = `<button class="btn small" data-startup-del="${esc(x.id)}" ${busy ? "disabled" : ""} title="${t("startup_del")}" aria-label="${t("startup_del")}">${icon("trash", "i-sm")}</button>
        <input type="checkbox" class="sw" role="switch" data-startup-toggle="${esc(x.id)}" aria-label="${esc(x.name)}" ${x.enabled ? "checked" : ""} ${busy ? 'disabled data-busy="true"' : ""}>`;
    } else if (!x.readonly) {
      ctl = `<button class="btn small" data-startup-del="${esc(x.id)}" ${busy ? "disabled" : ""} title="${t("startup_del")}" aria-label="${t("startup_del")}">${icon("trash", "i-sm")}</button><span class="su-sw-gap"></span>`;
    }
    return `<div class="su-row ${x.enabled ? "" : "is-off"}" data-startup-row="${esc(x.id)}">
      ${ico}
      <div class="su-body">
        <div class="su-title"><span class="su-name">${esc(x.name)}</span>${tags}</div>
        ${x.description ? `<div class="su-desc" title="${esc(x.description)}">${esc(x.description)}</div>` : ""}
        <div class="su-cmd" title="${esc(x.command)}">${esc(x.command)}</div>
        <div class="su-loc">${esc(x.location)}${x.note ? " · " + esc(x.note) : ""}</div>
        ${acts ? `<div class="su-acts">${acts}</div>` : ""}
      </div>
      <div class="su-ctl">${ctl}</div>
    </div>`;
  }

  async function startupFail(err, reason) {
    if (err === "admin") {
      if (S.boot.can_elevate && await confirmBox(t("startup_admin_confirm"))) await api("relaunch_admin", "", "startup");
      else if (!S.boot.can_elevate) toast(t("startup_admin_needed"), true);
      return;
    }
    if (err === "protected") return toast(t("startup_protected_" + (reason || "system")), true);
    if (err === "readonly") return toast(t("startup_readonly_msg"), true);
    if (err === "no_file") return toast(t("startup_no_file"), true);
    toast(err === "not_found" ? t("startup_gone") : (err || t("startup_failed")), true);
  }

  function suUpdateSub() {
    const p = $(".page-head p");
    if (p && S.startup) p.textContent = t("startup_sub", { a: S.startup.entries.filter((y) => y.enabled).length, n: S.startup.entries.length });
  }

  // Microsoft's own entries used to be kept out of the list; now that they can be shown, changing one asks first.
  async function suConfirmMs(x) {
    const sig = suSig(x);
    return !(sig && sig.microsoft) || confirmBox(t("startup_ms_confirm", { n: x.name }));
  }

  async function startupToggle(id, on) {
    const x = S.startup && S.startup.entries.find((y) => y.id === id);
    if (!x) return;
    if (!(await suConfirmMs(x))) { renderStartupList(); return; }
    S.startupBusy[id] = true; x.enabled = on; renderStartupList();
    let r;
    try { r = await api("startup_set_enabled", id, on); } catch (e) { r = { ok: false, error: e.message }; }
    delete S.startupBusy[id];
    if (!r.ok) { x.enabled = !on; renderStartupList(); await startupFail(r.error, r.reason); if (r.error === "not_found") loadStartup(); return; }
    renderStartupList();
    if (S.view === "startup") suUpdateSub();
    toast(t(on ? "startup_on" : "startup_off", { n: x.name }));
  }

  async function startupSetStart(id, mode) {
    const x = S.startup && S.startup.entries.find((y) => y.id === id);
    if (!x || x.start === mode) return;
    const sig = suSig(x);
    if (sig && sig.microsoft && !(await confirmBox(t("startup_ms_service_confirm", { n: x.name })))) { renderStartupList(); return; }
    S.startupBusy[id] = true; renderStartupList();
    let r;
    try { r = await api("startup_set_start", id, mode); } catch (e) { r = { ok: false, error: e.message }; }
    delete S.startupBusy[id];
    if (!r.ok) { renderStartupList(); await startupFail(r.error, r.reason); return; }
    x.start = mode; x.enabled = mode === "auto";
    renderStartupList();
    if (S.view === "startup") suUpdateSub();
    toast(t("startup_start_set", { n: x.name, m: t("startup_start_" + mode) }));
  }

  async function startupDelete(id) {
    const x = S.startup && S.startup.entries.find((y) => y.id === id);
    if (!x || !(await confirmBox(t("startup_del_confirm", { n: x.name })))) return;
    if (!(await suConfirmMs(x))) return;
    S.startupBusy[id] = true; renderStartupList();
    let r;
    try { r = await api("startup_delete", id); } catch (e) { r = { ok: false, error: e.message }; }
    delete S.startupBusy[id];
    if (!r.ok) { renderStartupList(); return startupFail(r.error, r.reason); }
    toast(t("startup_deleted", { n: x.name }));
    S.startup = null; viewStartup();
  }

  async function startupReveal(id, what) {
    let r;
    try { r = await api("startup_reveal", id, what); } catch (e) { r = { ok: false, error: e.message }; }
    if (!r.ok) return startupFail(r.error);
    if (what === "registry") toast(t("startup_reg_opening"));
  }

  async function startupVt(id) {
    const s = S.boot.settings;
    if (!(s.vt_enabled && s.vt_key_set)) {
      // No lookup allowed: hash locally and open the VirusTotal page in the browser; nothing is sent from here.
      let r;
      try { r = await api("startup_vt_url", id); } catch (e) { r = { ok: false, error: e.message }; }
      if (r.ok) return api("open_url", r.url);
      return startupFail(r.error);
    }
    S.startupVt[id] = "loading"; renderStartupList();
    let r;
    try { r = await api("startup_vt_lookup", id); } catch (e) { r = { ok: false, error: e.message }; }
    if (!r.ok && r.error !== "not_found") { delete S.startupVt[id]; renderStartupList(); toast(suVtError(r), true); return; }
    S.startupVt[id] = r; renderStartupList();
  }

  async function startupSnapshot() {
    const r = await api("startup_snapshot_save", "");
    if (!r.ok) return toast(r.error || t("startup_failed"), true);
    toast(t("startup_snap_saved", { n: r.count }));
    S.startup = null; viewStartup();
  }

  // ================================================================== BACKUP
  async function refreshBackups() {
    try { S.backups = await api("list_backups", S.bform.folder); } catch (e) { S.backups = []; }
    if (S.view === "backup") viewBackup();
  }

  function viewBackup() {
    if (!S.backupItems) {
      $("#main").innerHTML = `<div class="page"><div class="page-head"><div><h1>${t("backup_title")}</h1><p>${t("backup_sub")}</p></div></div>${'<div class="skeleton"></div>'.repeat(4)}</div>`;
      api("backup_items").then((r) => { S.backupItems = r; refreshBackups(); });
      return;
    }
    $("#main").innerHTML = `<div class="page">
      <div class="page-head"><div><h1>${t("backup_title")}</h1><p>${t("backup_sub")}</p></div>
        <span class="seg" role="group"><button data-bmode="backup" aria-pressed="${S.bmode === "backup"}">${t("mode_backup")}</button><button data-bmode="restore" aria-pressed="${S.bmode === "restore"}">${t("mode_restore")}</button></span></div>
      ${S.bmode === "backup" ? backupPane() : restorePane()}
    </div>`;
    bindBackupInputs();
  }

  const partIds = (i) => ((i.found && i.found.parts) || []).map((x) => x.id);
  const partsOn = (i) => S.bparts[i.id] || partIds(i);
  const partsSize = (i) => {
    const ps = (i.found && i.found.parts) || [];
    if (!ps.length || !S.bparts[i.id]) return i.found.size || 0;
    return ps.filter((x) => S.bparts[i.id].includes(x.id)).reduce((a, x) => a + (x.size || 0), 0);
  };

  function partsBox(item) {
    return new Promise((res) => {
      modalResolve = res;
      const on = new Set(partsOn(item));
      const groups = {};
      item.found.parts.forEach((p) => (groups[p.group || ""] = groups[p.group || ""] || []).push(p));
      const body = Object.entries(groups).map(([g, ps]) => `${g ? `<div class="muted" style="margin:10px 0 4px;font-weight:600">${esc(g)}</div>` : ""}
        ${ps.map((p) => `<label class="check" style="padding:3px 0"><input type="checkbox" data-part="${esc(p.id)}" ${on.has(p.id) ? "checked" : ""}>
          <span>${esc(typeof p.name === "string" ? p.name : L(p.name))} <small class="mono muted">${fmtSize(p.size)}</small></span></label>`).join("")}`).join("");
      modal(`<h2>${esc(L(item.name))}</h2><p style="margin:0" class="muted">${t("parts_hint")}</p>
        <div id="partslist" style="max-height:52vh;overflow:auto;margin:8px 0">${body}</div>
        <div class="actions"><button class="btn ghost small" data-pres="all">${t("select_all")}</button><button class="btn ghost small" data-pres="none">${t("clear")}</button>
        <span class="grow"></span><button class="btn" data-pres="cancel">${t("cancel")}</button><button class="btn primary" data-pres="ok">${t("apply_sel")}</button></div>`);
    });
  }

  const compatLabel = (r) => t(r === "any" ? "any_os" : r === "family" ? "same_family" : "same_os");

  function backupPane() {
    const sel = new Set(profile().backup.length ? profile().backup : S.backupItems.filter((i) => i.found && !i.heavy).map((i) => i.id));
    const usable = S.backupItems.filter((i) => i.supported && i.found);
    const chosen = usable.filter((i) => sel.has(i.id));
    const size = chosen.reduce((a, i) => a + partsSize(i), 0);
    const running = Object.values(S.jobs).some((j) => j.kind === "backup" && ["running", "queued"].includes(j.state));
    const pwBad = S.bform.encrypt && (S.bform.pw.length < 1 || S.bform.pw !== S.bform.pw2);
    return `<div class="split"><section class="primary cards" aria-label="${t("mode_backup")}">
      ${S.backupItems.map((i) => {
        const ok = i.supported && i.found, on = ok && sel.has(i.id);
        const detail = !i.supported ? t("not_on_os") : !i.found ? t("none_found") : [i.found.count != null ? i.found.count : "", i.found.detail || ""].filter(Boolean).join(" · ") || L(i.desc);
        return `<label class="card ${on ? "on" : ""} ${ok ? "" : "off"}" title="${esc(L(i.desc))}">
          <span class="head"><input type="checkbox" class="sel" data-bitem="${i.id}" ${on ? "checked" : ""} ${ok ? "" : "disabled"}><span class="name">${esc(L(i.name))}</span><span class="mono muted">${ok ? fmtSize(i.found.size === null ? null : partsSize(i)) : ""}</span></span>
          <span class="detail">${esc(detail)}</span>
          ${ok && partIds(i).length > 1 ? `<span class="tags"><button type="button" class="btn small" data-parts="${i.id}">${t("choose_parts")}</button>
            <span class="mono muted">${t("n_of_m", { a: partsOn(i).length, b: partIds(i).length })}</span></span>` : ""}
          <span class="tags"><span class="tag">${compatLabel(i.restore_on)}</span>${i.sensitive ? `<span class="tag warn">${t("sensitive")}</span>` : ""}${i.needs_admin && !S.boot.system.is_admin ? `<span class="tag admin-tag">${icon("shield", "i-sm")} <span>${t("admin_needed")}</span></span>` : ""}</span></label>`;
      }).join("")}
    </section>
    <aside class="sidepanel" aria-label="${t("mode_backup")}">
      <div class="field"><span>${t("target_folder")}</span><span class="toolbar" style="flex-wrap:nowrap">
        <input class="input mono grow" id="bfolder" value="${esc(S.bform.folder)}" aria-label="${t("target_folder")}">
        ${S.boot.native_dialogs ? `<button class="btn small" data-act="pick-folder">${t("change")}</button>` : ""}</span></div>
      <hr>
      <div class="kv"><span class="muted">${t("selected_items")}</span><strong>${chosen.length} / ${usable.length}</strong></div>
      <div class="kv"><span class="muted">${t("est_size")}</span><strong>${fmtSize(size)}</strong></div>
      <div class="kv"><span class="muted">${t("format")}</span><span class="mono">.ksbak</span></div>
      <hr>
      <label class="check"><input type="checkbox" class="sw" id="benc" ${S.bform.encrypt ? "checked" : ""}><span><strong>${t("encrypt")}</strong><small>${t("encrypt_hint")}</small></span></label>
      ${S.bform.encrypt ? `<label class="field"><span>${t("password")}</span><input class="input" type="password" id="bpw" value="${esc(S.bform.pw)}" autocomplete="new-password"></label>
        <label class="field"><span>${t("password2")}</span><input class="input" type="password" id="bpw2" value="${esc(S.bform.pw2)}" autocomplete="new-password"></label>
        <small id="pwmis" style="color:var(--err)" ${S.bform.pw2 && S.bform.pw !== S.bform.pw2 ? "" : "hidden"}>${t("pw_mismatch")}</small>` : ""}
      <button class="btn primary" data-act="start-backup" data-chosen="${chosen.length}" data-running="${running}" ${!chosen.length || pwBad || running ? "disabled" : ""}>${running ? icon("backup", "i spin") : ""}${t("start_backup")}</button>
      <hr>
      <div class="field"><span>${t("recent")}</span>${S.backups.length ? S.backups.slice(0, 5).map((b) => `<div class="kv" style="font-size:13px">
        <button class="btn ghost small" style="padding:0;height:auto" data-open="${esc(b.path)}">${esc(b.host ? b.host.hostname + " · " + fmtDate(b.mtime) : b.name)}</button>
        <span class="muted">${b.encrypted ? icon("lock") : ""}${fmtSize(b.size)}</span></div>`).join("") : `<span class="muted" style="font-size:13px">${t("no_backups")}</span>`}</div>
    </aside></div>`;
  }

  function restorePane() {
    const R = S.restore, plan = R.plan;
    let body = "";
    if (plan) {
      const m = plan.manifest, src = m.host || {};
      body = `<div class="panel" style="padding:16px"><strong>${esc(t("restore_from", { h: src.hostname || "?", os: src.os_name || src.os, d: fmtDate(m.created) }))}</strong></div>
      <section class="cards">${plan.items.map((i) => `<label class="card ${i.compatible ? "on" : "off"}">
        <span class="head"><input type="checkbox" class="sel" data-ritem="${i.id}" ${i.compatible && !(R.skip || []).includes(i.id) ? "checked" : ""} ${i.compatible ? "" : "disabled"}>
        <span class="name">${esc(L(i.name))}</span></span>
        <span class="detail">${i.compatible ? t("compatible") : t("incompatible")}${i.backup && i.backup.count != null ? " · " + i.backup.count : ""}</span></label>`).join("")}</section>
      ${plan.apps.length ? `<section><h2 class="group-title">${t("apps_map")}</h2><div class="panel" style="overflow-x:auto"><table class="map">
        <thead><tr><th>${t("from_backup")} (${esc(OS_LABEL[src.os] || "")})</th><th></th><th>${t("on_this")} (${OS_LABEL[S.boot.system.os]})</th><th>${t("action")}</th></tr></thead>
        <tbody>${plan.apps.map((a) => { const nm = (id) => (S.catalog.find((x) => x.id === id) || { name: id }).name;
          return `<tr><td>${esc(nm(a.from))}</td><td class="muted">→</td><td>${a.to ? esc(nm(a.to)) : "—"}</td>
          <td><span class="pill ${a.action === "install" ? "ok" : a.action === "alternative" ? "warn" : ""}">${t("a_" + a.action)}</span></td></tr>`; }).join("")}</tbody></table></div></section>` : ""}
      <p class="muted" style="margin:0">${t("restore_note")}</p>
      <div class="toolbar"><span class="grow"></span><button class="btn primary" data-act="start-restore">${t("start_restore")}</button></div>`;
    }
    return `<div class="sidepanel">
      <div class="field"><span>${t("choose_backup")}</span><span class="toolbar" style="flex-wrap:nowrap">
        <input class="input mono grow" id="rpath" placeholder="${t("path_ph")}" value="${esc(R.path)}">
        ${S.boot.native_dialogs ? `<button class="btn small" data-act="pick-backup">${t("browse")}</button>` : ""}</span></div>
      ${S.backups.length ? `<div class="toolbar">${S.backups.slice(0, 6).map((b) => `<button class="chip" data-rpick="${esc(b.path)}" aria-pressed="${R.path === b.path}">${b.encrypted ? "🔒 " : ""}${esc(b.host ? b.host.hostname : b.name)} · ${esc(fmtDate(b.mtime))}</button>`).join("")}</div>` : ""}
      <label class="field"><span>${t("password_if_any")}</span><input class="input" type="password" id="rpw" value="${esc(R.pw)}" autocomplete="current-password"></label>
      <button class="btn ${plan ? "" : "primary"} open-backup" data-act="analyze" ${R.path ? "" : "disabled"}>${R.loading ? icon("backup", "i spin") : icon("search")}${t("analyze")}</button>
      <small class="muted">${t("analyze_hint")}</small>
      ${R.error ? `<small style="color:var(--err)">${esc(R.error === "password" ? t("wrong_pw") : R.error)}</small>` : ""}
    </div>${body}`;
  }

  // Some items (drivers) only work elevated: offer to relaunch instead of letting them fail.
  async function elevateForBackup(ids) {
    const items = (S.bmode === "restore" ? S.restore.plan.items : S.backupItems).filter((i) => ids.includes(i.id) && i.needs_admin);
    if (!items.length || !S.boot.can_elevate) return false;
    if (await confirmBox(t("backup_admin_confirm", { names: items.map((i) => L(i.name)).join(", ") }))) await api("relaunch_admin", "", "backup");
    return true;
  }

  function bindBackupInputs() {
    const on = (id, fn) => { const el = $("#" + id); if (el) el.addEventListener("input", fn); };
    on("bfolder", (e) => { S.bform.folder = e.target.value; });
    $("#bfolder") && $("#bfolder").addEventListener("change", refreshBackups);
    on("bpw", (e) => { S.bform.pw = e.target.value; });
    on("bpw2", (e) => { S.bform.pw2 = e.target.value; });
    on("rpath", (e) => { S.restore.path = e.target.value; S.restore.plan = null; $("[data-act=analyze]").disabled = !e.target.value; });
    on("rpw", (e) => { S.restore.pw = e.target.value; });
  }

  async function analyze() {
    const R = S.restore;
    R.loading = true; R.error = ""; viewBackup();
    const r = await api("restore_plan", R.path, R.pw);
    R.loading = false;
    if (r.ok) { R.plan = r; R.skip = []; } else { R.plan = null; R.error = r.error; }
    viewBackup();
  }

  // ================================================================== PROFILES
  function viewProfiles() {
    $("#main").innerHTML = `<div class="page">
      <div class="page-head"><div><h1>${t("profiles_title")}</h1><p>${t("profiles_sub")}</p></div>
        <span class="toolbar">${S.boot.native_dialogs ? `<button class="btn" data-act="import-profile">${t("import")}</button>` : ""}<button class="btn primary" data-act="new-profile">${t("new_profile")}</button></span></div>
      <section class="cards">${S.boot.profiles.map((p) => {
        const act = p.id === S.boot.active;
        const ghCount = (p.custom_apps || []).length;
        const countText = ghCount > 0
          ? t("p_counts_with_gh", { a: p.apps.length, gh: ghCount, t: p.tweaks.length, b: p.backup.length })
          : t("p_counts", { a: p.apps.length, t: p.tweaks.length, b: p.backup.length });
        const repoList = ghCount > 0 ? (p.custom_apps || []).map((ca) => ca.name).join(", ") : "";
        return `<div class="card ${act ? "on" : ""}" style="cursor:default">
          <span class="head"><span class="tile">${esc(mono(p.name))}</span><span class="name">${esc(p.name)}</span>${act ? `<span class="pill accent">${t("active")}</span>` : ""}</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span class="muted" style="font-size:13px">${countText}</span>
            ${ghCount > 0 ? `<button type="button" class="info-icon-btn" data-pinfo="${p.id}" title="${esc(t("added_repos_tooltip", { list: repoList }))}" aria-label="${esc(t("added_repos_tooltip", { list: repoList }))}">${icon("info", "i-sm")}</button>` : ""}
          </div>
          <span class="toolbar"><button class="btn small primary" data-pact="apply" data-pid="${p.id}">${icon("play")}${t("pl_apply")}</button>
            <button class="btn small" data-pact="save-tweaks" data-pid="${p.id}">${t("pl_save")}</button></span>
          <span class="toolbar">${act ? "" : `<button class="btn small" data-pact="activate" data-pid="${p.id}">${t("activate")}</button>`}
            <button class="btn small" data-pact="rename" data-pid="${p.id}">${t("rename")}</button>
            <button class="btn small" data-pact="duplicate" data-pid="${p.id}">${t("duplicate")}</button>
            ${S.boot.native_dialogs ? `<button class="btn small" data-pact="export" data-pid="${p.id}">${t("export")}</button>` : ""}
            ${S.boot.profiles.length > 1 ? `<button class="btn small danger" data-pact="delete" data-pid="${p.id}">${t("del")}</button>` : ""}</span>
        </div>`;
      }).join("")}</section></div>`;
  }

  async function refreshBoot() {
    const b = await api("bootstrap");
    S.boot.profiles = b.profiles; S.boot.active = b.active; S.boot.settings = b.settings; S.boot.backup_dir = b.backup_dir;
  }

  // What applying a profile would do, with a checkbox for everything that changes something. Risky tweaks start unticked.
  async function planProfile(pid) {
    // Until a running job ends, the plan would offer again what that job is already doing.
    if (Object.values(S.jobs).some((j) => ["install", "tweaks", "restore"].includes(j.kind) && ["running", "queued"].includes(j.state)) || S.planStarting) return toast(t("pl_busy"), true);
    modal(`<p style="margin:0" id="plan-loading">${t("pl_loading")}</p><div class="skeleton"></div><div class="actions"><button class="btn" data-close>${t("cancel")}</button></div>`);
    let P;
    try { P = await api("profile_plan", pid); } catch (e) { closeModal(); throw e; }
    if (!$("#plan-loading")) return;                 // closed while waiting
    if (!P.ok) { closeModal(); return toast(P.error === "scanning" ? t("pl_scanning") : P.error, true); }
    const apps = P.apps.filter((a) => ["install", "alternative"].includes(a.action));
    const tweaks = P.tweaks.filter((x) => x.action === "apply"), admin = P.tweaks.filter((x) => x.action === "needs_admin");
    const ready = [...P.apps.filter((a) => a.action === "installed").map((a) => a.to_name || a.name), ...P.tweaks.filter((x) => x.action === "active").map((x) => L(x.name))];
    const reason = (r) => t("pl_r_" + r.action, { n: r.to_name || "", m: (r.managers || []).join("/") });
    const blocked = [...P.apps.filter((a) => ["duplicate", "needs_manager", "unsupported", "unknown"].includes(a.action)).map((a) => [a.name, reason(a)]),
      ...P.tweaks.filter((x) => ["skip", "other_os", "unknown"].includes(x.action)).map((x) => [L(x.name), reason(x)])];
    const group = (key, n, body) => n ? `<section><h3 class="group-title">${t(key, { n })}</h3>${body}</section>` : "";
    const fold = (key, n, body) => n ? `<details><summary>${t(key, { n })}</summary><div class="muted">${body}</div></details>` : "";
    const restarts = [...new Set(tweaks.map((x) => x.restart).filter(Boolean))];
    const body = [
      group("pl_apps", apps.length, apps.map((a) => `<label class="check"><input type="checkbox" data-pl-app="${esc(a.id)}" checked>
        <span><strong>${esc(a.to_name || a.name)}</strong>${a.to_name ? ` <span class="muted">${esc(t("pl_for", { n: a.name }))}</span>` : ""}${a.asks ? ` <span class="tag warn">${t("pl_asks")}</span>` : ""}${a.custom ? ` <span class="tag">${t("custom_badge")}</span>` : ""}
        <small class="mono">${esc(a.source)}</small></span></label>`).join("")),
      group("pl_tweaks", tweaks.length, tweaks.map((x) => `<label class="check"><input type="checkbox" data-pl-tweak="${esc(x.id)}" ${x.risk === "low" ? "checked" : ""}>
        <span><strong>${esc(L(x.name))}</strong>${x.risk !== "low" ? ` <span class="tag warn">${t(x.risk === "high" ? "risky_high" : "risky")}</span><small>${esc(L(x.warn) || t("risky_confirm"))}</small>` : ""}</span></label>`).join("")
        + (restarts.length ? `<small class="muted">${esc(t("restart_note", { x: restarts.join(", ") }))}</small>` : "")),
      group("pl_admin", admin.length, `<p class="muted" style="margin:0 0 8px">${esc(admin.map((x) => L(x.name)).join(", "))}<br>${t("pl_admin_d")}</p>
        <button class="btn small" data-act="elevate">${icon("shield")}${t("admin_relaunch_btn")}</button>`),
      fold("pl_ready", ready.length, esc(ready.join(", "))),
      fold("pl_blocked", blocked.length, blocked.map(([n, why]) => `<div>${esc(n)}: ${esc(why)}</div>`).join("")),
    ].join("");
    const todo = apps.length + tweaks.length;
    const lead = todo ? t("pl_sub") : !P.apps.length && !P.tweaks.length ? t("pl_empty") : !admin.length && !blocked.length ? t("pl_same") : "";
    modal(`<h2>${esc(t("pl_title", { n: P.name }))}</h2>${lead ? `<p class="muted" style="margin:0">${lead}</p>` : ""}
      <div class="plan">${body}</div>
      <div class="actions"><button class="btn" data-close>${t(todo ? "cancel" : "close")}</button>${todo ? `<button class="btn primary" data-act="plan-run" data-pid="${esc(P.id)}"></button>` : ""}</div>`);
    countPlan();
  }
  const planTicked = (attr) => [...document.querySelectorAll(`.plan [data-pl-${attr}]:checked`)].map((c) => c.getAttribute("data-pl-" + attr));
  function countPlan() {
    const btn = $("[data-act=plan-run]"), n = planTicked("app").length + planTicked("tweak").length;
    if (btn) { btn.textContent = t("pl_run", { n }); btn.disabled = !n; }
  }
  async function runPlan(pid) {
    if (S.planStarting) return;
    const apps = planTicked("app"), tweaks = planTicked("tweak");
    S.planStarting = true;                           // the plan is checked once more first, which can take a while
    modal(`<p style="margin:0" id="plan-starting">${t("pl_starting")}</p><div class="skeleton"></div>`);
    let r;
    try { r = await api("profile_apply", pid, apps, tweaks); }
    finally { S.planStarting = false; if ($("#plan-starting")) closeModal(); }
    if (!r.ok) return toast(r.error === "scanning" ? t("pl_scanning") : t("pl_same"), true);
    r.jobs.forEach((j) => { if (!S.jobs[j.id]) upsertJob(j); });
    S.dockJob = r.jobs[0].id;
    S.dockOpen = true;
    renderDock();
  }
  async function saveTweaksToProfile(p) {
    if (p.tweaks.length && !(await confirmBox(t("pl_save_confirm", { n: p.name })))) return;
    modal(`<p style="margin:0" id="tweaks-reading">${t("pl_reading")}</p><div class="skeleton"></div>`);
    let r;
    try { r = await api("profile_save_tweaks", p.id); } finally { if ($("#tweaks-reading")) closeModal(); }
    if (!r.ok) return toast(r.error, true);
    await refreshBoot();
    if (S.view === "profiles") viewProfiles();
    toast(t("pl_saved", { n: r.count }));
  }

  async function profileAction(act, pid) {
    const p = S.boot.profiles.find((x) => x.id === pid);
    if (act === "apply") return planProfile(pid);
    if (act === "save-tweaks") return saveTweaksToProfile(p);
    if (act === "activate") await api("profile_activate", pid);
    else if (act === "rename") { const n = await promptBox(t("rename"), p.name); if (!n) return; await api("profile_update", pid, { name: n }); }
    else if (act === "duplicate") await api("profile_create", p.name + " 2", pid);
    else if (act === "delete") { if (!(await confirmBox(t("del_confirm", { n: p.name })))) return; await api("profile_delete", pid); }
    else if (act === "export") { const r = await api("profile_export", pid); if (r) toast(t("saved_to", { p: r })); return; }
    await refreshBoot();
    await loadCatalog();
    renderView();
  }

  // ================================================================== SETTINGS
  function stylePreview(s) {
    const P = {
      calm: ["#F4F5F7", "#E3E5E9", "#FFFFFF", "#2557D6", "#C9CED6"],
      console: ["#0E100F", "#262A27", "#121513", "#B8F25B", "#3A403B"],
      bold: ["#F3F1FF", "#FFFFFF", "#FFFFFF", "#5B36F5", "#FFC93C"],
      apple: ["#E9E9EE", "#F2F2F7", "#FFFFFF", "#34C759", "#D1D1D6"],
      stone: ["#E3E6E8", "#D9DDE0", "#F4F5F6", "#12857F", "#9FA8AE"],
      flow: ["#ECEEF6", "#FFFFFF", "#FFFFFF", "#FFA81F", "#B4B9D2"],
      stage: ["#F6DDE8", "#FFFFFF", "#FFFFFF", "#E8265F", "#B9C9EE"],
    }[s];
    const radius = s === "console" ? "0" : s === "bold" ? "6px" : "3px";
    const row = (on) => `<span class="r"><i style="background:${P[4]}"></i>${s === "apple" ? `<i style="width:14px;height:8px;border-radius:4px;background:${on ? P[3] : P[4]}"></i>` : `<i style="width:8px;height:8px;border-radius:${radius};background:${on ? P[3] : "transparent"};border:1px solid ${P[4]}"></i>`}</span>`;
    return `<span class="pv" style="background:${P[0]}"><span class="s" style="background:${s === "bold" ? P[0] : P[1]}"><i style="background:${P[3]};width:70%"></i><i style="background:${P[4]}"></i><i style="background:${P[4]}"></i></span>
      <span class="m" style="background:${P[0]}"><span style="background:${P[2]};border-radius:${radius};padding:5px;display:flex;flex-direction:column;gap:5px">${row(true)}${row(false)}${row(true)}</span></span></span>`;
  }

  function viewSettings() {
    const s = S.boot.settings, sys = S.boot.system;
    $("#main").innerHTML = `<div class="page"><div class="page-head"><div><h1>${t("settings_title")}</h1></div></div>
      <div class="settings">
        <section><h2>${t("style")}</h2><div class="stylegrid">${STYLES.map((st) => `<button class="stylecard" data-set-style="${st}" aria-pressed="${(s.style || "calm") === st}">
          ${stylePreview(st)}<b>${t("st_" + st)}</b><small>${t("st_" + st + "_d")}</small></button>`).join("")}</div></section>
        <section class="grouped">
          <div class="gr"><span class="t">${t("theme")}</span><span class="seg">${["system", "light", "dark"].map((k) => `<button data-set-theme="${k}" aria-pressed="${(s.theme || "system") === k}">${t("th_" + k)}</button>`).join("")}</span></div>
          <div class="gr"><span class="t">${t("language")}</span><span class="seg"><button data-lang="tr" aria-pressed="${S.lang === "tr"}">Türkçe</button><button data-lang="en" aria-pressed="${S.lang === "en"}">English</button></span></div>
          <div class="gr"><span class="t">${t("accent")}</span><span class="swatches">${SWATCHES.map((c) => `<button class="swatch" data-accent="${c}" aria-pressed="${(s.accent || "") === c}" aria-label="${c || "auto"}" style="background:${c || ACCENTS[s.style || "calm"]}"></button>`).join("")}</span></div>
          ${sys.os === "linux" ? `<div class="gr"><span class="t">${t("linux_pref")}<small>${t("pref_hint")}</small></span><span class="seg"><button data-prefer="native" aria-pressed="${s.prefer !== "flatpak"}">${t("pref_native")}</button><button data-prefer="flatpak" aria-pressed="${s.prefer === "flatpak"}">${t("pref_flatpak")}</button></span></div>` : ""}
          <div class="gr"><span class="t">${t("default_folder")}</span><input class="input mono" id="defdir" style="width:min(360px,100%)" value="${esc(s.backup_dir || S.boot.backup_dir)}">${S.boot.native_dialogs ? `<button class="btn small" data-act="pick-default">${t("change")}</button>` : ""}</div>
        </section>
        ${sys.os === "windows" ? `<section><h2>${t("vt_title")}</h2><div class="grouped">
          <div class="gr"><span class="t">${t("vt_enable")}<small>${t("vt_enable_hint")}</small></span><input type="checkbox" class="sw" role="switch" id="vten" ${s.vt_enabled ? "checked" : ""}></div>
          <div class="gr"><span class="t">${t("vt_key")}<small>${t("vt_key_hint")}</small></span><input class="input mono" id="vtkey" type="password" autocomplete="off" spellcheck="false" placeholder="${s.vt_key_set ? t("vt_key_saved") : t("vt_key_ph")}" style="width:min(360px,100%)">${s.vt_key_set ? `<button class="btn small" data-act="vt-clear">${t("vt_key_clear")}</button>` : ""}</div>
        </div></section>` : ""}
        <section><h2>${t("bk_set_title")}</h2><div class="grouped">
          <div class="gr" style="align-items:flex-start"><span class="t">${t("bk_extra")}<small>${t("bk_extra_hint")}</small></span>
            <span style="display:flex;flex-direction:column;gap:6px;align-items:stretch;min-width:min(420px,100%)">
              ${(s.backup_extra_paths || []).map((p, i) => `<span class="gr-line" style="display:flex;gap:6px;align-items:center"><span class="mono grow" style="overflow-wrap:anywhere">${esc(p)}</span><button class="btn small ghost" data-act="bk-extra-del" data-i="${i}" aria-label="${t("remove_custom_app")}">✕</button></span>`).join("") || `<span class="muted">${t("bk_extra_none")}</span>`}
              <span style="display:flex;gap:6px"><input class="input mono" id="bkextra" placeholder="${t("bk_extra_ph")}" style="flex:1">${S.boot.native_dialogs ? `<button class="btn small" data-act="bk-extra-pick">${t("change")}</button>` : ""}<button class="btn small" data-act="bk-extra-add">${t("bk_extra_add")}</button></span>
            </span></div>
          <div class="gr"><span class="t">${t("bk_keep")}<small>${t("bk_keep_hint")}</small></span><input class="input mono" id="bkkeep" type="number" min="0" max="999" value="${s.backup_keep || 0}" style="width:90px"></div>
        </div></section>
        <section><h2>${t("upd_title")}</h2><div class="grouped">
          <div class="gr"><span class="t" id="upd-line">${updateLine()}${S.boot.update && S.boot.update.state === "available" && !S.boot.update.can_self_update ? `<small>${t("upd_manual_note")}</small>` : ""}</span><span>${updateButtons()}</span></div>
          <div class="gr"><span class="t">${t("upd_auto")}<small>${t("upd_auto_hint")}</small></span><input type="checkbox" class="sw" role="switch" id="updauto" ${s.auto_update !== false ? "checked" : ""}></div>
          <div class="gr"><span class="t">${t("upd_auto_install")}<small>${t("upd_auto_install_hint")}</small></span><input type="checkbox" class="sw" role="switch" id="updinst" ${s.auto_update_install ? "checked" : ""}></div>
        </div></section>
        <section><h2>${t("managers")}</h2><div class="grouped">${S.boot.managers.map((m) => `<div class="gr"><span class="t">${esc(m.label)}</span><span class="pill ${m.available ? "ok" : ""}">${m.available ? icon("check") : t("missing")}</span></div>`).join("")}</div></section>
        <section><h2>${t("about")}</h2><div class="grouped">
          <div class="gr"><span class="t">${t("version")}</span><span class="mono">KeyStone ${esc(S.boot.version)}</span></div>
          <div class="gr"><span class="t">${t("this_system")}</span><span class="mono">${esc(sys.os_name)} · ${esc(sys.arch)} · ${esc(sys.hostname)}</span></div>
        </div></section>
      </div></div>`;
    const bk = $("#bkkeep");
    if (bk) bk.addEventListener("change", () => setSetting({ backup_keep: Math.max(0, parseInt(bk.value, 10) || 0) }).then(() => toast(t("toast_saved"))));
    const ua = $("#updauto"), ui = $("#updinst");
    if (ua) ua.addEventListener("change", () => setSetting({ auto_update: ua.checked }));
    if (ui) ui.addEventListener("change", async () => {
      if (ui.checked && !(await confirmBox(t("upd_auto_install_hint")))) { ui.checked = false; return; }
      setSetting({ auto_update_install: ui.checked });
    });
    const vten = $("#vten");
    if (vten) vten.addEventListener("change", async () => {
      if (vten.checked && !(await confirmBox(t("vt_consent")))) { vten.checked = false; return; }
      setSetting({ vt_enabled: vten.checked });
    });
    const vtkey = $("#vtkey");
    if (vtkey) vtkey.addEventListener("change", () => { const v = vtkey.value.trim(); if (v) setSetting({ vt_api_key: v }).then(() => toast(t("toast_saved"))); });
    const dd = $("#defdir");
    dd.addEventListener("change", () => setSetting({ backup_dir: dd.value.trim() }).then(refreshBoot).then(() => { S.bform.folder = S.boot.backup_dir; }));
  }

  function updateLine() {
    const u = S.boot.update || {};
    switch (u.state) {
      case "checking": return t("upd_checking");
      case "available": return t("upd_avail", { v: esc(u.latest) }) + (u.error ? `<small class="bad">${t("upd_fail", { e: esc(u.error) })}</small>` : "");
      case "downloading": return t("upd_downloading", { p: Math.round((u.progress || 0) * 100) });
      case "installing": return t("upd_installing");
      case "restarting": return t("upd_restarting");
      case "current": return t("upd_current");
      case "error": return `${esc(u.error || "")}`;
      default: return "KeyStone " + esc(S.boot.version);
    }
  }
  function updateButtons() {
    const u = S.boot.update || {};
    if (u.state === "available") return `<button class="btn small primary" data-act="upd-install">${t(u.can_self_update ? "upd_install" : "upd_download")}</button>`;
    const busy = ["checking", "downloading", "installing", "restarting"].includes(u.state);
    return `<button class="btn small" data-act="upd-check" ${busy ? "disabled" : ""}>${t("upd_check")}</button>`;
  }

  async function setSetting(values) {
    S.boot.settings = await api("settings_set", values);
    if (values.lang) S.lang = values.lang;
    applyAppearance();
    renderShell();
  }

  // ================================================================== DOCK (jobs + log)
  function renderDock() {
    const dock = $("#dock");
    const j = S.jobs[S.dockJob];
    if (!j) { dock.hidden = true; return; }
    dock.hidden = false;
    const active = ["running", "queued"].includes(j.state);
    const queued = Object.values(S.jobs).filter((x) => x.state === "queued").length;
    const done = j.items.filter((i) => ["done", "failed", "skipped"].includes(i.state)).length;
    dock.innerHTML = `<div class="dock-bar">
      <span class="t">${jobTitle(j)} · ${t("js_" + jobOutcome(j))}${queued && j.state !== "queued" ? ` <span class="muted">(+${queued})</span>` : ""}</span>
      <span class="mono muted">${done}/${j.items.length}</span>
      <span class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(j.progress * 100)}"><i style="width:${Math.round(j.progress * 100)}%"></i></span>
      ${active ? `<button class="btn small" data-act="cancel-job">${t("stop")}</button>` : `<button class="btn small ghost" data-act="dismiss-job">${t("dismiss")}</button>`}
      <button class="btn small ghost" data-act="toggle-dock" aria-expanded="${S.dockOpen}">${icon(S.dockOpen ? "down" : "up")}${t("show_log")}</button>
    </div>
    ${S.dockOpen ? `<div class="dock-body"><div class="dock-items">${j.items.map((i) => `<div><span class="st ${i.state}">${{ done: "✓", failed: "✗", running: "●", queued: "·", skipped: "↷" }[i.state] || "·"}</span>
      <span class="nm">${esc(typeof i.name === "object" ? L(i.name) : i.name)}</span><span class="note">${esc(noteText(i.note) !== i.note || (i.note || "").length < 30 ? noteText(i.note) : "")}</span></div>`).join("")}</div>
      <pre class="log" id="log"></pre></div>` : ""}`;
    if (S.dockOpen) {
      const log = $("#log");
      log.innerHTML = (S.logs[j.id] || []).slice(-1500).map(fmtLine).join("");
      log.scrollTop = log.scrollHeight;
      if (!S.logs[j.id]) api("job_log", j.id).then((lines) => { S.logs[j.id] = lines; if (S.dockJob === j.id && $("#log")) { $("#log").innerHTML = lines.map(fmtLine).join(""); $("#log").scrollTop = 1e9; } });
    }
  }
  function fmtLine(l) {
    const cls = l.startsWith("$ ") ? "cmd" : /^(✓|→)/.test(l) ? "good" : /^(✗|error|E:|Error)/i.test(l) ? "bad" : "";
    return `<span class="${cls}">${esc(l)}</span>\n`;
  }
  function appendLog(line) {
    const log = $("#log");
    if (!log) return;
    const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
    log.insertAdjacentHTML("beforeend", fmtLine(line));
    if (stick) log.scrollTop = log.scrollHeight;
  }

  // ================================================================== overlays
  function toast(msg, err) {
    const el = document.createElement("div");
    el.className = "toast" + (err ? " err" : "");
    el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }
  let modalResolve = null;
  function modal(html) {
    $("#modal").innerHTML = `<div class="modal" role="dialog" aria-modal="true">${html}</div>`;
    const first = $("#modal").querySelector("input, button");
    first && first.focus();
  }
  function closeModal(value) {
    $("#modal").innerHTML = "";
    if (modalResolve) { const r = modalResolve; modalResolve = null; r(value); }
  }
  function confirmBox(msg) {
    return new Promise((res) => { modalResolve = res; modal(`<p style="margin:0">${esc(msg)}</p><div class="actions"><button class="btn" data-mres="0">${t("cancel")}</button><button class="btn primary" data-mres="1">OK</button></div>`); });
  }
  function promptBox(title, value) {
    return new Promise((res) => {
      modalResolve = res;
      modal(`<h2>${esc(title)}</h2><input class="input" id="pval" value="${esc(value || "")}"><div class="actions"><button class="btn" data-mres="">${t("cancel")}</button><button class="btn primary" data-mres="ok">${t("save")}</button></div>`);
      const i = $("#pval"); i.select();
      i.addEventListener("keydown", (e) => { if (e.key === "Enter") closeModal(i.value.trim()); });
    });
  }

  // ================================================================== delegated input
  document.addEventListener("click", async (e) => {
    const el = e.target.closest("[data-nav],[data-act],[data-update],[data-uninstall],[data-preset],[data-show],[data-cat],[data-tcat],[data-tcat-card],[data-tshow],[data-layout],[data-tlayout],[data-detail],[data-url],[data-close],[data-parts],[data-pres],[data-mres],[data-bmode],[data-rpick],[data-open],[data-pact],[data-set-style],[data-set-theme],[data-lang],[data-accent],[data-prefer],[data-tweak-run],[data-tweak-do],[data-startup-del],[data-startup-reveal],[data-startup-vt],[data-sshow],[data-toggle-timeout-panel],[data-close-timeout-panel],[data-select-timeout],[data-apply-timeout],.row[data-pkg],.app-card[data-pkg],.tweak-card[data-tweak-row],.tweak-list-item[data-tweak-row]");
    if (!el) { if (e.target.id === "modal") closeModal(); return; }
    const d = el.dataset;
    try {
      if (d.nav) return go(d.nav);
      if (d.update) return installUpdates([d.update]);
      if (d.uninstall) return uninstallApp(d.uninstall);
      if (d.layout) {
        S.f.layout = d.layout;
        localSet("ks_app_layout", d.layout);
        return viewApps();
      }
      if (d.tlayout) {
        S.tf.layout = d.tlayout;
        localSet("ks_tweak_layout", d.tlayout);
        return viewTweaks();
      }
      if (d.tcatCard) {
        S.tf.cat = d.tcatCard;
        localSet("ks_tweak_cat", d.tcatCard);
        renderTweaksList();
        const deck = $("#cat-features-deck");
        if (deck) deck.scrollIntoView({ behavior: "smooth", block: "nearest" });
        return;
      }
      if (d.tcat) { S.tf.cat = d.tcat; return viewTweaks(); }
      if (d.tshow) { S.tf.show = d.tshow; return viewTweaks(); }
      if (el.matches(".tweak-card[data-tweak-row], .tweak-list-item[data-tweak-row]")) {
        if (e.target.closest("button, input, select, a, .seg, .lock-timeout-panel, [data-toggle-timeout-panel]")) return;
        const sw = el.querySelector(".sw[data-tweak]");
        if (sw && !sw.disabled) {
          sw.checked = !sw.checked;
          return runTweak(sw.dataset.tweak, sw.checked ? "apply" : "revert");
        }
      }
      if (d.toggleTimeoutPanel !== undefined) {
        S.lockTimeoutPanelOpen = !S.lockTimeoutPanelOpen;
        return viewTweaks();
      }
      if (d.closeTimeoutPanel !== undefined) {
        S.lockTimeoutPanelOpen = false;
        return viewTweaks();
      }
      if (d.selectTimeout !== undefined) {
        const inp = $("#lock-timeout-custom-val");
        if (inp) S.lockTimeoutCustom = parseInt(inp.value, 10) || 30;
        S.lockTimeoutSelected = d.selectTimeout === "custom" ? "custom" : parseInt(d.selectTimeout, 10);
        return viewTweaks();
      }
      if (d.applyTimeout !== undefined) {
        let sec = 1800;
        if (S.lockTimeoutSelected === "custom") {
          const inp = $("#lock-timeout-custom-val");
          const mins = Math.max(1, Math.min(1440, parseInt(inp ? inp.value : "30", 10) || 30));
          S.lockTimeoutCustom = mins;
          sec = mins * 60;
        } else if (S.lockTimeoutSelected !== undefined) {
          sec = S.lockTimeoutSelected;
        }
        S.tweakBusy[(S.boot.system.os === "macos" ? "mac_display_sleep" : "lock_screen_timeout_extend")] = true;
        viewTweaks();
        const r = await api("set_lock_screen_timeout", sec, false);
        S.tweakBusy[(S.boot.system.os === "macos" ? "mac_display_sleep" : "lock_screen_timeout_extend")] = false;
        S.lockTimeoutPanelOpen = false;
        await loadTweaks();
        return r && r.ok === false ? toast(r.error || "error", true) : toast(t("toast_saved"));
      }
      if (d.parts) {
        e.preventDefault();
        const item = S.backupItems.find((x) => x.id === d.parts);
        const r = await partsBox(item);
        if (r) { S.bparts[item.id] = r.length === partIds(item).length ? undefined : r; if (!r.length) { const base = profile().backup.length ? profile().backup : S.backupItems.filter((x) => x.found && !x.heavy).map((x) => x.id); saveProfile({ backup: base.filter((x) => x !== item.id) }); } viewBackup(); }
        return;
      }
      if (d.pres) {
        if (d.pres === "all" || d.pres === "none") { document.querySelectorAll("#partslist [data-part]").forEach((c) => (c.checked = d.pres === "all")); return; }
        return closeModal(d.pres === "ok" ? [...document.querySelectorAll("#partslist [data-part]:checked")].map((c) => c.dataset.part) : null);
      }
      if (d.mres !== undefined) return closeModal(d.mres === "ok" ? ($("#pval") || {}).value : d.mres === "1");
      if (d.close !== undefined) return closeModal();
      if (d.url) return api("open_url", d.url);
      if (d.detail) { e.stopPropagation(); return showDetail(d.detail); }
      if (d.preset) {
        const ids = S.catalog.filter((p) => p.presets.includes(d.preset) && (p.status === "available" || p.status === "installed")).map((p) => p.id);
        saveProfile({ apps: [...new Set([...profile().apps, ...ids])] });
        return renderList();
      }
      if (d.show) { S.f.show = d.show; return viewApps(); }
      if (d.cat) { S.f.cat = d.cat; return viewApps(); }
      if (el.matches(".row[data-pkg], .app-card[data-pkg]")) {
        if (e.target.closest(".info, [data-detail], a, button")) return;
        const cb = el.querySelector(".sel");
        if (!cb || cb.disabled) return;
        if (e.target !== cb) cb.checked = !cb.checked;
        return toggleApp(d.pkg, cb.checked);
      }
      if (d.bmode) { S.bmode = d.bmode; return viewBackup(); }
      if (d.rpick) { S.restore.path = d.rpick; S.restore.plan = null; S.restore.error = ""; return viewBackup(); }
      if (d.open) return api("open_path", d.open);
      if (d.pact) return profileAction(d.pact, d.pid);
      if (d.pinfo) {
        const p = S.boot.profiles.find((x) => x.id === d.pinfo);
        if (p && p.custom_apps && p.custom_apps.length) {
          modal(`<h2>${esc(p.name)} · ${t("github_repos")}</h2>
            <div style="display:flex;flex-direction:column;gap:8px;margin-top:14px">
              ${p.custom_apps.map((ca) => `<div style="display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:var(--surface-2);border-radius:6px;border:1px solid var(--border)">
                <div style="display:flex;align-items:center;gap:8px">
                  <span style="display:inline-flex;align-items:center;color:var(--accent)">${icon("github", "i-sm")}</span>
                  <strong style="font-size:13px">${esc(ca.name)}</strong>
                </div>
                ${ca.website ? `<button class="btn small" data-url="${esc(ca.website)}">${t("website")}</button>` : ""}
              </div>`).join("")}
            </div>
            <div class="actions" style="margin-top:16px"><button class="btn primary" data-close>${t("close")}</button></div>`);
        }
        return;
      }
      if (d.setStyle) return setSetting({ style: d.setStyle, accent: "" });
      if (d.setTheme) return setSetting({ theme: d.setTheme });
      if (d.lang) return setSetting({ lang: d.lang });
      if (d.accent !== undefined && el.classList.contains("swatch")) return setSetting({ accent: d.accent });
      if (d.prefer) return setSetting({ prefer: d.prefer });
      if (d.startupDel) return startupDelete(d.startupDel);
      if (d.startupReveal) return startupReveal(d.startupReveal, d.what);
      if (d.startupVt) return startupVt(d.startupVt);
      if (d.sshow) { S.sf.show = d.sshow; return viewStartup(); }
      if (d.tweakRun) return runTweak(d.tweakRun, "apply");
      if (d.tweakDo) return runTweak(d.tweakDo, d.a);
      switch (d.act) {
        case "clear-tweaks-search": {
          S.tf.q = ""; S.tf.cat = "all"; S.tf.show = "all";
          return viewTweaks();
        }
        case "clear-tweaks-search-input": {
          S.tf.q = "";
          const tq = $("#tq");
          if (tq) { tq.value = ""; tq.focus(); }
          el.hidden = true;
          return renderTweaksList();
        }
        case "startup-refresh": S.startup = null; S.startupSig = {}; S.startupVt = {}; return viewStartup();
        case "startup-snapshot": return startupSnapshot();
        case "vt-clear": return setSetting({ vt_api_key: "" });
        case "bk-extra-add": case "bk-extra-pick": {
          let v = $("#bkextra").value.trim();
          if (d.act === "bk-extra-pick") v = (await api("pick_folder", "")) || "";
          if (!v) return;
          const cur = S.boot.settings.backup_extra_paths || [];
          if (!cur.includes(v)) { S.backupItems = null; await setSetting({ backup_extra_paths: [...cur, v] }); }
          return;
        }
        case "bk-extra-del": {
          const cur = (S.boot.settings.backup_extra_paths || []).filter((_, i) => i !== Number(d.i));
          S.backupItems = null;
          return setSetting({ backup_extra_paths: cur });
        }
        case "upd-check": S.boot.update = { ...(S.boot.update || {}), state: "checking" }; if (S.view === "settings") viewSettings(); return api("update_check", true);
        case "upd-install": return api("update_install").then((r) => { if (r && r.ok === false) toast(t("upd_fail", { e: r.error }), true); });
        case "open-add-github": return openAddGithubModal();
        case "download-bios-script": {
          try {
            const res = await api("generate_bios_script");
            if (res && res.ok) {
              if (res.saved) {
                toast(t("bios_script_saved", { path: res.path }));
              } else if (res.content) {
                const blob = new Blob([res.content], { type: "application/bat" });
                const u = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = u;
                a.download = res.filename || "BIOS_Yeniden_Baslat.bat";
                document.body.appendChild(a);
                a.click();
                a.remove();
                URL.revokeObjectURL(u);
                toast(t("bios_script_downloaded"));
              }
            }
          } catch (err) {
            toast(err.message || String(err));
          }
          return;
        }
        case "del-custom-app": {
          const appName = (S.catalog.find((x) => x.id === d.appid) || {}).name || d.appid;
          if (!(await confirmBox(t("del_confirm", { n: appName })))) return;
          await api("remove_custom_app", d.appid);
          closeModal();
          toast(t("app_removed_toast"));
          await refreshBoot();
          await loadCatalog();
          return renderList();
        }
        case "updates-check": return api("updates_check").then(setUpdates);
        case "update-all": return installUpdates(S.updates.items.map((u) => u.id));
        case "plan-run": return runPlan(d.pid);
        case "install": return startInstall();
        case "download": { let dest = ""; if (S.boot.native_dialogs) { dest = await api("pick_folder", ""); if (!dest) return; } return api("install", selectedUsable(), "download", dest); }
        case "export-script": return exportScript();
        case "select-visible": saveProfile({ apps: [...new Set([...profile().apps, ...visibleApps().filter((p) => p.status === "available" || p.status === "installed").map((p) => p.id)])] }); return renderList();
        case "clear-apps": saveProfile({ apps: [] }); return renderList();
        case "elevate": return api("relaunch_admin", "", S.view || "apps");
        case "pick-folder": { const f = await api("pick_folder", S.bform.folder); if (f) { S.bform.folder = f; refreshBackups(); } return; }
        case "pick-default": { const f = await api("pick_folder", ""); if (f) { await setSetting({ backup_dir: f }); await refreshBoot(); S.bform.folder = S.boot.backup_dir; viewSettings(); } return; }
        case "pick-backup": { const f = await api("pick_backup"); if (f) { S.restore.path = f; S.restore.plan = null; viewBackup(); } return; }
        case "start-backup": {
          const ids = S.backupItems.filter((i) => i.supported && i.found && (profile().backup.length ? profile().backup.includes(i.id) : !i.heavy)).map((i) => i.id);
          const parts = {};
          ids.forEach((id) => { if (S.bparts[id]) parts[id] = S.bparts[id]; });
          if (await elevateForBackup(ids)) return;
          await api("backup_start", ids, S.bform.folder, S.bform.encrypt ? S.bform.pw : "", parts);
          S.dockOpen = true; S.bform.pw = S.bform.pw2 = ""; return viewBackup();
        }
        case "analyze": return analyze();
        case "start-restore": {
          const ids = [...document.querySelectorAll("[data-ritem]")].filter((c) => c.checked).map((c) => c.dataset.ritem);
          if (await elevateForBackup(ids)) return;
          await api("restore_start", S.restore.path, S.restore.pw, ids);
          S.dockOpen = true; return renderDock();
        }
        case "new-profile": { const n = await promptBox(t("new_profile"), ""); if (!n) return; await api("profile_create", n, ""); await refreshBoot(); await loadCatalog(); return renderView(); }
        case "import-profile": { const p = await api("profile_import"); if (p) { await refreshBoot(); await loadCatalog(); renderView(); } return; }
        case "cancel-job": return api("job_cancel", S.dockJob);
        case "dismiss-job": S.dockJob = null; S.dockOpen = false; return renderDock();
        case "toggle-dock": S.dockOpen = !S.dockOpen; return renderDock();
      }
    } catch (err) { toast(err.message || String(err), true); }
  });

  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset.plApp || el.dataset.plTweak) return countPlan();
    if (el.dataset.tweak) return runTweak(el.dataset.tweak, el.checked ? "apply" : "revert");
    if (el.dataset.startupToggle) return startupToggle(el.dataset.startupToggle, el.checked);
    if (el.dataset.startupStart) return startupSetStart(el.dataset.startupStart, el.value);
    if (el.dataset.suHidems !== undefined) { S.sf.hideMs = el.checked; localSet("ks_su_hidems", el.checked ? "1" : "0"); return viewStartup(); }
    if (el.dataset.other !== undefined) { S.f.other = el.checked; return viewApps(); }
    if (el.dataset.bitem) {
      const base = profile().backup.length ? profile().backup : S.backupItems.filter((i) => i.found && !i.heavy).map((i) => i.id);
      const set = new Set(base);
      el.checked ? set.add(el.dataset.bitem) : set.delete(el.dataset.bitem);
      saveProfile({ backup: [...set] });
      return viewBackup();
    }
    if (el.id === "benc") { S.bform.encrypt = el.checked; return viewBackup(); }
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (S.view === "tweaks") {
        setTimeout(() => $("#tq") && $("#tq").focus(), 0);
      } else if (S.view === "startup") {
        setTimeout(() => $("#sq") && $("#sq").focus(), 0);
      } else {
        if (S.view !== "apps") go("apps");
        setTimeout(() => $("#q") && $("#q").focus(), 0);
      }
    }
    if (e.key === "Escape") {
      if ($("#modal").innerHTML) { closeModal(); return; }
      if (S.view === "tweaks" && S.tf.q) {
        S.tf.q = "";
        const tq = $("#tq");
        if (tq) { tq.value = ""; tq.blur(); }
        const clearBtn = $("[data-act=clear-tweaks-search-input]");
        if (clearBtn) clearBtn.hidden = true;
        renderTweaksList();
      }
    }
    if ((e.key === " " || e.key === "Enter") && document.activeElement &&
        (document.activeElement.classList.contains("app-card") ||
         document.activeElement.classList.contains("tweak-card") ||
         document.activeElement.classList.contains("tcat-card") ||
         document.activeElement.classList.contains("tweak-list-item"))) {
      e.preventDefault();
      document.activeElement.click();
    }
  });
  document.addEventListener("input", (e) => {
    // re-validate backup button as passwords are typed without re-rendering the inputs
    if (["bpw", "bpw2"].includes(e.target.id)) {
      const btn = $("[data-act=start-backup]"), mis = $("#pwmis");
      const bad = !S.bform.pw || S.bform.pw !== S.bform.pw2;
      if (btn) btn.disabled = bad || btn.dataset.chosen === "0" || btn.dataset.running === "true";
      if (mis) mis.hidden = !(S.bform.pw2 && S.bform.pw !== S.bform.pw2);
    }
  });

  // ------------------------------------------------------------------ start
  if (native()) boot();
  else if (token || !("pywebview" in window)) {
    // In the native window pywebview injects its bridge slightly after load.
    let waited = 0;
    const tick = () => { if (native() || token || waited > 1500) boot(); else { waited += 50; setTimeout(tick, 50); } };
    tick();
  }
  window.addEventListener("pywebviewready", () => { if (!S.boot) boot(); });
})();
