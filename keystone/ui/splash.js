/* Welcome window. Python drives it through window.Splash (see app.py). */
(function () {
  "use strict";

  let STEPS = ["os", "managers", "rights", "catalog"];
  const ACCENTS = { calm: "#2557D6", console: "#B8F25B", bold: "#5B36F5", apple: "#007AFF", stone: "#12857F", flow: "#FFA81F", stage: "#E8265F" };
  let lang = "tr";
  let version = "";
  let first = false;
  const finished = new Set();

  const $ = (id) => document.getElementById(id);
  const t = (key, vars) => {
    const d = window.I18N[lang] || window.I18N.tr;
    let s = d[key] != null ? d[key] : key;
    for (const k in vars || {}) s = s.split("{" + k + "}").join(vars[k]);
    return s;
  };

  // Same rules as applyAppearance() in app.js, so the window opens in the app's look.
  function appearance(cfg) {
    const style = ACCENTS[cfg.style] ? cfg.style : "calm";
    let theme = cfg.theme || "system";
    if (theme === "system") theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const root = document.documentElement, acc = cfg.accent || ACCENTS[style];
    root.dataset.style = style;
    root.dataset.theme = theme;
    root.lang = lang;
    root.style.setProperty("--accent", acc);
    const m = /^#?([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(acc) || [0, "ff", "ff", "ff"];
    const [r, g, b] = [m[1], m[2], m[3]].map((x) => { const v = parseInt(x, 16) / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    root.style.setProperty("--accent-ink", 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.4 ? "#0E100F" : "#FFFFFF");
  }

  function progress(n) {
    $("fill").style.width = n + "%";
    $("bar").setAttribute("aria-valuenow", n);
    $("pct").textContent = t("sp_scan_tag", { n });
  }

  function proceed() {
    $("go").disabled = true;
    $("skip").disabled = true;
    if (window.pywebview && window.pywebview.api) window.pywebview.api.proceed();
  }

  function render() {
    $("kick").textContent = t(first ? "sp_kick_first" : "sp_kick") + (version ? " · v" + version : "");
    $("title").textContent = t("sp_scanning");
    $("done").textContent = t("sp_done");
    $("lead").textContent = t("sp_lead");
    $("go").textContent = t("sp_go");
    $("skip").textContent = t("sp_skip");
    $("steps").style.setProperty("--n", STEPS.length);
    $("steps").dataset.n = STEPS.length;
    $("steps").innerHTML = STEPS.map((id) =>
      `<div class="col" id="s_${id}"><span class="k">${t("sp_" + id)}</span><span class="v"></span><span class="st"></span></div>`).join("");
    progress(0);
  }

  window.Splash = {
    init(cfg) { if (Array.isArray(cfg.steps) && cfg.steps.length) STEPS = cfg.steps; lang = cfg.lang || "tr"; version = cfg.version || ""; first = !!cfg.first; appearance(cfg); render(); },
    step(id, state, detail, vars) {
      const col = $("s_" + id);
      if (!col) return;
      void col.offsetWidth;      // start from where the column is now, even if it was only just added
      col.className = state === "run" ? "col run" : "col done";
      col.querySelector(".v").textContent = state === "run" ? t("sp_checking") : t(detail, vars);
      const badge = col.querySelector(".st");
      badge.className = state === "lim" ? "st lim" : "st";
      badge.textContent = state === "run" ? "" : t(state === "lim" ? "sp_lim" : "sp_ok");
      if (state !== "run") progress(Math.round(finished.add(id).size / STEPS.length * 100));
    },
    finish(r) {
      $("sum").textContent = [r.managers, t("sp_hidden", { n: r.hidden })].filter(Boolean).join(" · ");
      $("end").setAttribute("aria-hidden", "false");
      $("skip").disabled = true;
      $("w").classList.add("over");
      // Later starts go on by themselves; only the first one waits for the button.
      $("lead").hidden = $("go").hidden = !first;
      $("go").disabled = !first;
      if (first) setTimeout(() => $("go").focus(), 800);
    },
  };

  $("go").addEventListener("click", proceed);
  $("skip").addEventListener("click", proceed);
  render();
})();
