/* FreeHour single-page app - vanilla JavaScript, no build step.
 *
 * Security note: every piece of text from the server or the user is inserted
 * with textContent (via the h() helper), never innerHTML, so activity titles,
 * usernames or tags can never inject script (XSS). Only fixed SVG icons written
 * in this file are parsed as markup.
 */
(function () {
  "use strict";

  const app = document.getElementById("app");
  const state = { user: null, meta: null, shown: [], ctx: null };

  /* ------------------------------------------------------------ helpers */
  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") el.className = value;
      else if (key === "style") {
        for (const [prop, v] of Object.entries(value)) {
          if (prop.startsWith("--")) el.style.setProperty(prop, v);
          else el.style[prop] = v;
        }
      } else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  }

  function svg(markup) {   // fixed, trusted markup only - never user data
    return document.importNode(new DOMParser().parseFromString(markup, "image/svg+xml").documentElement, true);
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: { "X-FreeHour": "1" }, credentials: "same-origin" };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const res = await fetch(path, init);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function toast(message, kind = "ok", action = null) {
    const t = h("div", { class: "toast" + (kind === "error" ? " error" : "") }, message);
    if (action) {
      t.append(" ", h("button", { type: "button", class: "why-toggle", onclick: () => { action.run(); t.remove(); } }, action.label));
    }
    document.getElementById("toasts").append(t);
    setTimeout(() => t.remove(), action ? 6500 : 3800);
  }

  let closeCurrentModal = null;
  function openModal(content, label) {
    if (closeCurrentModal) closeCurrentModal();
    const root = document.getElementById("modal-root");
    const previous = document.activeElement;
    const background = [...document.body.children].filter((el) => el !== root && el.tagName !== "SCRIPT");
    const inertBefore = background.map((el) => el.inert);
    let closed = false;
    const close = () => {
      if (closed) return;
      closed = true;
      root.replaceChildren();
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("focusin", onFocus);
      background.forEach((el, i) => { el.inert = inertBefore[i]; });
      closeCurrentModal = null;
      if (previous && previous.isConnected) previous.focus();
    };
    const focusable = () => [...dialog.querySelectorAll('button, a[href], input, select, textarea, [tabindex]')]
      .filter((el) => !el.disabled && el.tabIndex >= 0 && el.getClientRects().length);
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); close(); }
      if (e.key !== "Tab") return;
      const controls = focusable();
      const first = controls[0] || dialog;
      const last = controls[controls.length - 1] || dialog;
      if (e.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
        e.preventDefault(); first.focus();
      }
    };
    const onFocus = (e) => { if (!dialog.contains(e.target)) (focusable()[0] || dialog).focus(); };
    const closeBtn = h("button", { type: "button", class: "close", "aria-label": "Close", onclick: close }, "✕");
    const dialog = h("div", { class: "modal glass", role: "dialog", "aria-modal": "true", "aria-label": label, tabindex: "-1" }, closeBtn, content);
    const backdrop = h("div", { class: "modal-backdrop", onclick: (e) => { if (e.target === backdrop) close(); } }, dialog);
    root.replaceChildren(backdrop);
    background.forEach((el) => { el.inert = true; });
    closeCurrentModal = close;
    document.addEventListener("keydown", onKey);
    document.addEventListener("focusin", onFocus);
    closeBtn.focus();
    return close;
  }

  const go = (path) => { location.hash = "#" + path; };
  const cat = (key) => (state.meta && state.meta.categories[key]) || { label: key, colour: "#5fe3cc" };
  const duration = (m) => (m < 60 ? `${m} min` : m >= 600 ? "full day" : `${+(m / 60).toFixed(1)} h`);
  const cost = (c) => (c === 0 ? "Free" : `¥${c}`);
  const SETTING = { indoor: "🏠 Indoor", outdoor: "🌳 Outdoor", either: "↔ In or out" };
  const ENERGY = { 1: "😌 Chill", 2: "🙂 Moderate", 3: "⚡ Active" };

  /* -------------------------------------------- Uiverse component builders */
  const HEART_OUTLINE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="svg-outline"><path d="M17.5,1.917a6.4,6.4,0,0,0-5.5,3.3,6.4,6.4,0,0,0-5.5-3.3A6.8,6.8,0,0,0,0,8.967c0,4.547,4.786,9.513,8.8,12.88a4.974,4.974,0,0,0,6.4,0C19.214,18.48,24,13.514,24,8.967A6.8,6.8,0,0,0,17.5,1.917Zm-3.585,18.4a2.973,2.973,0,0,1-3.83,0C4.947,16.006,2,11.87,2,8.967a4.8,4.8,0,0,1,4.5-5.05A4.8,4.8,0,0,1,11,8.967a1,1,0,0,0,2,0,4.8,4.8,0,0,1,4.5-5.05A4.8,4.8,0,0,1,22,8.967C22,11.87,19.053,16.006,13.915,20.313Z"/></svg>';
  const HEART_FILLED = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="svg-filled"><path d="M17.5,1.917a6.4,6.4,0,0,0-5.5,3.3,6.4,6.4,0,0,0-5.5-3.3A6.8,6.8,0,0,0,0,8.967c0,4.547,4.786,9.513,8.8,12.88a4.974,4.974,0,0,0,6.4,0C19.214,18.48,24,13.514,24,8.967A6.8,6.8,0,0,0,17.5,1.917Z"/></svg>';
  const CELEBRATE = '<svg xmlns="http://www.w3.org/2000/svg" class="svg-celebrate" width="70" height="70" viewBox="0 0 100 100"><polygon points="10,10 20,20"/><polygon points="10,50 20,50"/><polygon points="20,80 30,70"/><polygon points="90,10 80,20"/><polygon points="90,50 80,50"/><polygon points="80,80 70,70"/></svg>';
  const BOOKMARK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><g><path d="M27 4v27a1 1 0 0 1-1.625.781L16 24.281l-9.375 7.5A1 1 0 0 1 5 31V4a4 4 0 0 1 4-4h14a4 4 0 0 1 4 4z"/></g></svg>';
  const STAR = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path pathLength="360" d="M12,17.27L18.18,21L16.54,13.97L22,9.24L14.81,8.62L12,2L9.19,8.62L2,9.24L7.45,13.97L5.82,21L12,17.27Z"/></svg>';
  const ORB = '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100"><defs><mask id="uv-orb-clipping"><polygon points="0,0 100,0 100,100 0,100" fill="black"/><polygon points="25,25 75,25 50,75" fill="white"/><polygon points="50,25 75,75 25,75" fill="white"/><polygon points="35,35 65,35 50,65" fill="white"/><polygon points="35,35 65,35 50,65" fill="white"/><polygon points="35,35 65,35 50,65" fill="white"/><polygon points="35,35 65,35 50,65" fill="white"/></mask></defs></svg>';

  function spaceButton(label, onClick, type = "button") {
    return h("button", { type, class: "uv-space-btn", onclick: onClick },
      h("strong", {}, label),
      h("div", { class: "uv-stars-wrap" }, h("div", { class: "uv-stars" })),
      h("div", { class: "uv-glow" }, h("div", { class: "uv-circle" }), h("div", { class: "uv-circle" })));
  }

  function learnMore(label, onClick, width) {
    return h("button", { type: "button", class: "uv-learn-more", onclick: onClick, style: width ? { "--uv-lm-width": width } : null },
      h("span", { class: "circle", "aria-hidden": "true" }, h("span", { class: "icon arrow" })),
      h("span", { class: "button-text" }, label));
  }

  function heart(checked, onChange, label) {
    const input = h("input", { type: "checkbox", class: "checkbox", "aria-label": label });
    input.checked = !!checked;
    input.addEventListener("change", () => onChange(input.checked, input));
    return h("div", { class: "uv-heart", title: "Like" }, input,
      h("div", { class: "svg-container" }, svg(HEART_OUTLINE), svg(HEART_FILLED), svg(CELEBRATE)));
  }

  function bookmark(checked, onChange, label) {
    const input = h("input", { type: "checkbox", "aria-label": label });
    input.checked = !!checked;
    input.addEventListener("change", () => onChange(input.checked, input));
    return h("label", { class: "uv-bookmark", title: "Save for later" }, input, h("div", { class: "bookmark" }, svg(BOOKMARK)));
  }

  let ratingSeq = 0;
  function starRating(value, onChange, readonly = false) {
    const name = `rating-${++ratingSeq}`;
    const wrap = h("div", { class: "uv-rating" + (readonly ? " readonly" : ""), role: "radiogroup", "aria-label": readonly ? `Rated ${value} out of 5` : "Your rating" });
    for (let v = 5; v >= 1; v--) {            // DOM 5..1, shown 1..5 (row-reverse)
      const id = `${name}-${v}`;
      const input = h("input", { type: "radio", name, id, value: v, "aria-label": `${v} star${v > 1 ? "s" : ""}` });
      if (Math.round(value) === v) input.checked = true;
      if (readonly) input.disabled = true;
      input.addEventListener("change", () => onChange && onChange(v));
      wrap.append(input, h("label", { for: id, title: `${v} / 5` }, svg(STAR)));
    }
    return wrap;
  }

  let groupSeq = 0;
  function glassGroup(label, options, value, onChange) {
    const name = `group-${++groupSeq}`;
    const wrap = h("div", { class: "uv-glass-group", role: "radiogroup", "aria-label": label, style: { "--n": options.length } });
    options.forEach((o, i) => {
      const id = `${name}-${i}`;
      const input = h("input", { type: "radio", name, id });
      if (String(o.value) === String(value)) { input.checked = true; wrap.style.setProperty("--i", i); }
      input.addEventListener("change", () => { wrap.style.setProperty("--i", i); onChange(o.value); });
      wrap.append(input, h("label", { for: id, title: o.title || null }, o.label, o.title ? h("span", { class: "sr-only" }, o.title) : null));
    });
    wrap.append(h("div", { class: "uv-glider", "aria-hidden": "true" }));
    return wrap;
  }

  function uvSwitch(checked, onChange, label) {
    const input = h("input", { type: "checkbox", role: "switch", "aria-label": label });
    input.checked = !!checked;
    input.addEventListener("change", () => onChange(input.checked, input));
    return h("label", { class: "uv-switch" }, input, h("span", { class: "slider" }));
  }

  function wordsLoader(prefix, words) {
    const list = words.slice(0, 4);
    return h("div", { class: "uv-words-loader", role: "status", "aria-label": `${prefix} ${list.join(", ")}` },
      h("div", { class: "loader" }, h("p", { style: { margin: "0" } }, prefix),
        h("div", { class: "words" }, [...list, list[0]].map((w) => h("span", { class: "word" }, w)))));
  }

  let fieldSeq = 0;
  function field(label, type, autocomplete) {
    const id = `field-${++fieldSeq}`;
    const input = h("input", { type, id, required: true, autocomplete, "aria-label": label, spellcheck: "false" });
    const lab = h("label", { for: id }, [...label].map((ch, i) => h("span", { style: { transitionDelay: `${i * 40}ms` } }, ch === " " ? " " : ch)));
    return { wrap: h("div", { class: "uv-field" }, input, lab), input };
  }

  const orb = () => h("div", { class: "uv-orb", "aria-hidden": "true" }, svg(ORB), h("div", { class: "box" }));

  /* ------------------------------------------------------------ chrome */
  function renderNav(path) {
    const nav = document.getElementById("nav");
    const links = state.user && state.user.onboarded
      ? [["/discover", "Discover"], ["/explore", "Explore"], ["/profile", "Profile"], ["/how", "How it works"], ["/insights", "Insights"]]
      : [["/how", "How it works"], ["/insights", "Insights"], ["/login", state.user ? "Set up" : "Sign in"]];
    const items = [];
    links.forEach(([href, text], i) => {
      if (i) items.push(h("span", { class: "sep", "aria-hidden": "true" }));
      items.push(h("a", { href: "#" + href, class: href === path ? "active" : null, "aria-current": href === path ? "page" : null }, text));
    });
    nav.replaceChildren(...items);
    const chip = document.getElementById("user-chip");
    if (!state.user) { chip.replaceChildren(); return; }
    chip.replaceChildren(
      h("span", { class: "avatar", "aria-hidden": "true" }, state.user.username.slice(0, 1).toUpperCase()),
      h("span", {}, state.user.username),
      h("button", { type: "button", class: "icon-btn", onclick: logout, title: "Sign out" }, "Sign out"));
  }

  async function logout() {
    await api("/api/logout", { method: "POST" }).catch(() => {});
    state.user = null;
    toast("Signed out. See you next free hour!");
    go("/login");
  }

  /* ------------------------------------------------------------ login */
  function viewLogin() {
    let mode = "login";
    const user = field("Username", "text", "username");
    const pass = field("Password", "password", "current-password");
    const err = h("p", { class: "form-error", role: "alert" });
    const hint = h("p", { class: "faint", hidden: true }, "3–20 letters, numbers or _ · password of at least 8 characters");
    const submit = spaceButton("Sign in", null, "submit");
    const tabs = glassGroup("Account", [{ value: "login", label: "Sign in" }, { value: "register", label: "Create account" }], "login", (v) => {
      mode = v;
      submit.querySelector("strong").textContent = v === "login" ? "Sign in" : "Create account";
      pass.input.setAttribute("autocomplete", v === "login" ? "current-password" : "new-password");
      hint.hidden = v === "login";
      err.textContent = "";
    });

    async function demo() {
      try {
        state.user = (await api("/api/demo", { method: "POST" })).user;
        toast("Welcome! You are using the shared demo account.");
        go(state.user.onboarded ? "/discover" : "/onboarding");
      } catch (e) { err.textContent = e.message; }
    }

    const form = h("form", { class: "glass auth-card", novalidate: true }, h("p", { class: "eyebrow" }, "Welcome"),
      h("h2", {}, "Find your next free hour"), h("p", { class: "muted" }, "Sign in or create an account in seconds."),
      tabs, user.wrap, pass.wrap, hint, err,
      h("div", { class: "auth-actions" }, submit, h("div", { class: "or" }, "or"), learnMore("Try the demo account", demo, "17rem")),
      h("p", { class: "faint", style: { marginTop: "1.1rem" } },
        "FreeHour stores only a username, a salted password hash and what you choose to tell it. Download or delete your data any time."));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      submit.disabled = true;
      try {
        const data = await api(mode === "login" ? "/api/login" : "/api/register", {
          method: "POST", body: { username: user.input.value.trim(), password: pass.input.value },
        });
        state.user = data.user;
        go(state.user.onboarded ? "/discover" : "/onboarding");
      } catch (ex) { err.textContent = ex.message; } finally { submit.disabled = false; }
    });

    const hero = h("section", { class: "hero" }, orb(),
      h("p", { class: "eyebrow" }, "Thematic Project · Group 8"),
      h("h1", {}, "What should ", h("span", { class: "gradient-text" }, "I do?")),
      h("p", { class: "lead" }, "FreeHour turns spare time into something worth doing. Tell it how long you have, your budget, the weather and who you are with — it recommends activities around Wuhan and explains every pick."),
      h("div", { class: "feature-chips" }, h("span", {}, "🧭 Context-aware"), h("span", {}, "🧠 Hybrid recommender"),
        h("span", {}, "💬 Explains every pick"), h("span", {}, "🔒 You control your data")));
    return h("div", { class: "landing-wrap" }, hero, form);
  }

  /* ------------------------------------------------------------ onboarding */
  function viewOnboarding() {
    const data = { consent: true, tags: new Set(), prefs: { energy: null, setting: "any", budget: "any" }, ratings: {} };
    const box = h("section", { class: "wizard glass panel" });
    const steps = [consentStep, interestsStep, prefsStep, rateStep];
    let index = 0;

    const render = () => {
      box.replaceChildren(
        h("div", { class: "progress", role: "progressbar", "aria-label": "Setup progress", "aria-valuemin": 1, "aria-valuemax": steps.length, "aria-valuenow": index + 1 },
          h("div", { style: { width: `${((index + 1) / steps.length) * 100}%` } })),
        steps[index]());
    };
    const next = () => { index += 1; render(); window.scrollTo({ top: 0 }); };
    const back = () => { index -= 1; render(); };
    const backBtn = () => h("button", { type: "button", class: "btn-plain", onclick: back }, "← Back");

    async function finish(button) {
      if (button) button.disabled = true;
      const payload = data.consent
        ? { consent: true, tags: [...data.tags], prefs: data.prefs, ratings: data.ratings }
        : { consent: false, tags: [], prefs: {}, ratings: {} };      // data minimisation
      try {
        state.user = (await api("/api/onboarding", { method: "POST", body: payload })).user;
        toast(data.consent ? "Profile ready — here are your first ideas!" : "All set. Personalisation is off; you can turn it on in Profile.");
        go("/discover");
      } catch (e) { toast(e.message, "error"); if (button) button.disabled = false; }
    }

    function consentStep() {
      // Consent must be an active, equal choice - nothing is pre-selected (no "pre-ticked box").
      const yes = spaceButton("Yes, personalise", () => { data.consent = true; next(); });
      const no = learnMore("No thanks", () => { data.consent = false; finish(null); }, "12rem");
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 1 of 4 · Your choice"),
        h("h2", {}, "Should FreeHour personalise your suggestions?"),
        h("p", { class: "muted" }, "If you agree, FreeHour uses the interests you choose, your ratings and your likes to estimate what you will enjoy. It never asks for your real name, age, gender, contacts or location."),
        h("ul", { class: "data-list" },
          h("li", {}, "Used: interest tags, ratings, likes and saves, three simple preferences."),
          h("li", {}, "Not collected: real name, demographics, contacts, GPS location."),
          h("li", {}, "Your controls: switch personalisation off, edit or delete tags, download or delete everything — any time, in Profile.")),
        h("div", { class: "consent-box" }, h("div", {},
          h("strong", {}, "Your choice — both options work."),
          h("p", { class: "faint", style: { margin: "0.2rem 0 0" } }, "“No thanks” shows popular ideas that fit your situation without using a profile. You can change your mind at any time in Profile."))),
        h("div", { class: "wizard-nav" }, no, yes));
    }

    function interestsStep() {
      const count = h("span", { class: "faint" });
      const cont = spaceButton("Continue", next);
      const update = () => { count.textContent = `${data.tags.size} selected (choose at least 3)`; cont.disabled = data.tags.size < 3; };
      const groups = state.meta.tag_groups.map((g) => h("div", { class: "tag-group" }, h("h4", {}, `${g.icon} ${g.name}`),
        h("div", { class: "chips" }, g.tags.map((t) => {
          const chip = h("button", { type: "button", class: "chip", "aria-pressed": data.tags.has(t) ? "true" : "false" }, `#${t}`);
          chip.addEventListener("click", () => {
            if (data.tags.has(t)) data.tags.delete(t);
            else if (data.tags.size < 15) data.tags.add(t);
            else toast("You can pick up to 15 tags");
            chip.setAttribute("aria-pressed", data.tags.has(t) ? "true" : "false");
            update();
          });
          return chip;
        }))));
      update();
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 2 of 4 · Interests"), h("h2", {}, "What do you enjoy?"),
        h("p", { class: "muted" }, "Pick 3–15 tags. They become your starting profile, which you can edit later."),
        groups, h("div", { class: "wizard-nav" }, backBtn(), h("div", { class: "row" }, count, cont)));
    }

    function prefsStep() {
      const p = data.prefs;
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 3 of 4 · Preferences"), h("h2", {}, "A little about your style"),
        h("p", { class: "muted" }, "These are soft preferences: they nudge suggestions but never hide anything."),
        h("span", { class: "field-label" }, "Usual energy level"),
        glassGroup("Energy", [{ value: 1, label: "Chill" }, { value: 2, label: "Moderate" }, { value: 3, label: "Active" }, { value: "", label: "No preference" }], p.energy || "", (v) => { p.energy = v === "" ? null : v; }),
        h("div", { style: { height: "1rem" } }),
        h("span", { class: "field-label" }, "Indoors or outdoors?"),
        glassGroup("Setting", [{ value: "indoor", label: "Indoors" }, { value: "outdoor", label: "Outdoors" }, { value: "any", label: "Either" }], p.setting, (v) => { p.setting = v; }),
        h("div", { style: { height: "1rem" } }),
        h("span", { class: "field-label" }, "Typical budget"),
        glassGroup("Budget", [{ value: "free", label: "Free" }, { value: "low", label: "≤ ¥50" }, { value: "medium", label: "≤ ¥150" }, { value: "any", label: "Any" }], p.budget, (v) => { p.budget = v; }),
        h("div", { class: "wizard-nav" }, backBtn(), spaceButton("Continue", next)));
    }

    function rateStep() {
      const done = spaceButton("Show me ideas", () => finish(done));
      const items = state.meta.quick_rate.map((a) => h("div", { class: "item", style: { "--cat": cat(a.category).colour } },
        h("div", { class: "row", style: { marginBottom: "0.5rem", flexWrap: "nowrap" } },
          h("div", { class: "emoji-bubble", style: { width: "40px", height: "40px", fontSize: "1.25rem" }, "aria-hidden": "true" }, a.emoji),
          h("strong", { style: { fontSize: "0.9rem", lineHeight: "1.25" } }, a.title)),
        starRating(data.ratings[a.id] || 0, (v) => { data.ratings[a.id] = v; })));
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 4 of 4 · Optional"), h("h2", {}, "Tried any of these?"),
        h("p", { class: "muted" }, "Rate the ones you have done. Each rating helps the “people like you” part of FreeHour. Skip any you have not tried."),
        h("div", { class: "quick-rate" }, items),
        h("div", { class: "wizard-nav" }, backBtn(), done));
    }

    render();
    return h("div", {}, box);
  }

  /* ------------------------------------------------------------ discover */
  const CTX_KEY = "freehour.context";
  function loadContext() {
    const defaults = { minutes: 120, budget: 150, company: "solo", energy: 0, weather: "sunny",
      time_of_day: state.meta.defaults.time_of_day, setting: "any", prefer_eco: false, limit_screen: false,
      accessible_only: false, include_done: false, adventurous: 0.3 };
    try { return { ...defaults, ...JSON.parse(localStorage.getItem(CTX_KEY) || "{}") }; } catch (e) { return defaults; }
  }
  function saveContext() { try { localStorage.setItem(CTX_KEY, JSON.stringify(state.ctx)); } catch (e) { /* ignore */ } }

  function viewDiscover() {
    state.ctx = state.ctx || loadContext();
    const ctx = state.ctx;
    const set = (key) => (v) => { ctx[key] = v; saveContext(); };
    const results = h("section", { "aria-live": "polite", "aria-busy": "false" });

    const group = (title, key, options) => h("div", { class: "ctx" }, h("span", { class: "field-label" }, title), glassGroup(title, options, ctx[key], set(key)));
    const toggle = (text, key) => h("div", { class: "toggle-row" }, h("span", {}, text), uvSwitch(ctx[key], set(key), text));
    const range = h("input", { type: "range", min: 0, max: 100, value: Math.round(ctx.adventurous * 100), "aria-label": "Familiar or surprising" });
    range.addEventListener("input", () => { ctx.adventurous = range.value / 100; saveContext(); });

    const panel = h("aside", { class: "glass context-panel", "aria-label": "Your situation" },
      h("p", { class: "eyebrow" }, "Right now"), h("h3", {}, "What’s your situation?"),
      group("Time available", "minutes", [{ value: 30, label: "30m" }, { value: 60, label: "1h" }, { value: 120, label: "2h" }, { value: 240, label: "4h" }, { value: 720, label: "Day" }]),
      group("Budget", "budget", [{ value: 0, label: "Free" }, { value: 50, label: "¥50" }, { value: 150, label: "¥150" }, { value: 100000, label: "Any" }]),
      group("Who with", "company", [{ value: "solo", label: "Solo" }, { value: "friends", label: "Friends" }, { value: "date", label: "Date" }, { value: "family", label: "Family" }]),
      group("Energy", "energy", [{ value: 1, label: "Chill" }, { value: 2, label: "Mid" }, { value: 3, label: "Active" }, { value: 0, label: "Any" }]),
      group("Weather", "weather", [{ value: "sunny", label: "☀️", title: "Sunny" }, { value: "cloudy", label: "☁️", title: "Cloudy" }, { value: "rainy", label: "🌧️", title: "Rainy" }, { value: "hot", label: "🥵", title: "Hot" }, { value: "cold", label: "🥶", title: "Cold" }]),
      group("Time of day", "time_of_day", [{ value: "morning", label: "Morn" , title: "Morning" }, { value: "afternoon", label: "Aft", title: "Afternoon" }, { value: "evening", label: "Eve", title: "Evening" }, { value: "night", label: "Night" }]),
      h("div", { class: "toggles" }, toggle("🌱 Low-carbon first", "prefer_eco"), toggle("📵 Less screen time", "limit_screen"),
        toggle("♿ Step-free only", "accessible_only"), toggle("🔁 Include things I’ve done", "include_done")),
      h("span", { class: "field-label" }, "Familiar ↔ Surprise me"),
      h("div", { class: "range-row" }, h("span", {}, "Familiar"), range, h("span", {}, "Surprise")),
      h("div", { class: "cta-center" }, spaceButton("Find something to do", () => find(false))));

    const hour = new Date().getHours();
    const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    results.append(h("div", { class: "glass panel empty" }, h("div", { class: "big" }, "🧭"),
      h("h3", {}, "Set your situation, then press “Find something to do”."),
      h("p", { class: "muted" }, "FreeHour filters the activity catalogue using your situation, ranks suggestions and explains each pick.")));

    const WORDS = ["hikes", "museums", "hot pot", "board games", "sunsets", "karaoke", "galleries", "street food"];
    async function find(more) {
      if (!more) state.shown = [];
      results.setAttribute("aria-busy", "true");
      const words = [...WORDS].sort(() => Math.random() - 0.5);
      results.replaceChildren(h("div", { class: "loader-wrap" }, wordsLoader("finding", words)));
      const started = performance.now();
      try {
        const data = await api("/api/recommendations", { method: "POST", body: { context: ctx, exclude: state.shown } });
        await sleep(Math.max(0, 1100 - (performance.now() - started)));
        data.items.forEach((i) => state.shown.push(i.activity.id));
        renderResults(data, more);
      } catch (e) {
        if (e.status === 401) { state.user = null; go("/login"); return; }
        results.replaceChildren(h("div", { class: "glass panel empty" }, h("h3", {}, "Something went wrong"), h("p", { class: "muted" }, e.message)));
      } finally { results.setAttribute("aria-busy", "false"); }
    }

    function renderResults(data, more) {
      const parts = [];
      const summary = [duration(ctx.minutes), ctx.budget >= 100000 ? "any budget" : ctx.budget === 0 ? "free" : `≤ ¥${ctx.budget}`,
        ctx.company === "solo" ? "on my own" : `with ${ctx.company === "date" ? "a date" : ctx.company}`, `${ctx.weather} ${ctx.time_of_day}`].join(" · ");
      parts.push(h("div", { class: "results-head" },
        h("div", {}, h("h2", {}, data.items.length ? `${data.items.length} ideas for right now` : "Nothing fits… yet"), h("p", { class: "faint" }, summary)),
        data.items.length ? learnMore("Show more ideas", () => find(true), "15rem") : null));
      if (data.mode === "popular") {
        parts.push(h("div", { class: "banner" }, "🔒", h("span", {}, "Personalisation is off, so these are popular ideas that fit your situation. ",
          h("a", { href: "#/profile" }, "Turn it on in Profile"), " for suggestions based on your interests.")));
      }
      if (data.relaxed.length) {
        parts.push(h("div", { class: "banner" }, "🪄", h("span", {}, `Only a few activities matched exactly, so we relaxed: ${data.relaxed.join(", ")}. Budget, weather safety, season and accessibility are never relaxed.`)));
      }
      if (data.mode === "personalised" && data.items.length) {
        parts.push(h("div", { class: "banner info" }, "🧠", h("span", {}, `Selected from ${data.candidates} matching activities using your interests, activity ratings and aggregate ratings.`)));
      }
      if (!data.items.length) {
        parts.push(h("div", { class: "glass panel empty" }, h("div", { class: "big" }, more ? "🎉" : "🌧️"),
          h("h3", {}, more ? "You have seen every activity that fits!" : "No activity fits this exact situation"),
          h("p", { class: "muted" }, "Try a longer time window, a bigger budget or different weather.")));
      } else {
        parts.push(h("div", { class: "cards" }, data.items.map((item, i) => {
          const card = recCard(item);
          card.style.animationDelay = `${i * 70}ms`;
          return card;
        })));
      }
      results.replaceChildren(...parts);
      if (more) results.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    return h("div", {}, h("div", { class: "page-head" },
      h("div", {}, h("p", { class: "eyebrow" }, `${greet}, ${state.user.username}`), h("h2", {}, "What should you do with your free time?"))),
      h("div", { class: "discover" }, panel, results));
  }

  function metaChips(a) {
    return h("div", { class: "meta-chips" }, h("span", {}, `⏱ ${duration(a.duration_min)}`), h("span", {}, cost(a.cost_cny)),
      h("span", {}, SETTING[a.setting]), h("span", {}, ENERGY[a.energy]),
      a.accessible ? h("span", {}, "♿ Step-free") : null, a.eco ? h("span", {}, "🌱 Low-carbon") : null);
  }

  function recCard(item) {
    const a = item.activity;
    const c = cat(a.category);
    const card = h("article", { class: "rec-card" + (item.exploration ? " explore" : ""), style: { "--cat": c.colour } });
    const reasons = item.reasons;
    const panelId = `why-${a.id}-${Math.random().toString(36).slice(2, 7)}`;
    const comps = item.components;
    const bars = [["Your interests", comps.content], ["People like you", comps.collaborative],
      ["Aggregate rating", comps.popularity], ["Fits right now", comps.context]];
    const panel = h("div", { class: "why-panel", id: panelId },
      reasons.length > 3 ? h("ul", { class: "reasons" }, reasons.slice(3).map((r) => h("li", {}, r))) : null,
      h("p", { class: "faint", style: { margin: "0.55rem 0 0.25rem" } }, "How this score was built (0–100):"),
      bars.map(([label, v]) => h("div", { class: "bar-row" }, h("span", {}, label),
        h("div", { class: "bar" }, h("div", { style: { width: v === null ? "0%" : `${Math.round(v * 100)}%` } })),
        h("span", {}, v === null ? "—" : Math.round(v * 100)))));
    const why = h("button", { type: "button", class: "why-toggle", "aria-expanded": "false", "aria-controls": panelId }, "Why this? ▾");
    why.addEventListener("click", () => {
      const open = panel.classList.toggle("open");
      why.setAttribute("aria-expanded", String(open));
      why.textContent = open ? "Hide details ▴" : "Why this? ▾";
    });
    card.append(
      h("div", { class: "card-top" }, h("div", { class: "emoji-bubble", "aria-hidden": "true" }, a.emoji),
        h("div", {}, h("div", { class: "card-cat" }, c.label + (item.exploration ? " · something different" : "")), h("h3", { class: "card-title" }, a.title)),
        h("div", { class: "match-ring", style: { "--p": item.match }, title: "Match: how well this fits your taste and your situation" },
          h("span", {}, `${item.match}%`, h("small", {}, "MATCH")))),
      h("p", { class: "card-desc" }, a.description), metaChips(a),
      h("ul", { class: "reasons" }, reasons.slice(0, 3).map((r) => h("li", { class: r.startsWith("Something different") ? "explore-reason" : null }, r))),
      why, panel, cardActions(a, () => {
        card.style.transition = "opacity .4s, transform .4s";
        card.style.opacity = "0";
        card.style.transform = "scale(.96)";
        setTimeout(() => card.remove(), 420);
      }));
    return card;
  }

  async function sendFeedback(a, action) {
    const res = await api("/api/feedback", { method: "POST", body: { activity_id: a.id, action } });
    a.state = { ...(a.state || {}), ...res.state };
    return res.state;
  }

  function cardActions(a, onDismiss) {
    const st = a.state || {};
    const like = heart(st.reaction === "like", async (on, input) => {
      try { await sendFeedback(a, on ? "like" : "unlike"); toast(on ? "Like saved." : "Like removed."); }
      catch (e) { input.checked = !on; toast(e.message, "error"); }
    }, `Like ${a.title}`);
    const save = bookmark(st.saved, async (on, input) => {
      try { await sendFeedback(a, on ? "save" : "unsave"); toast(on ? "Saved for later (see Profile)." : "Removed from saved."); }
      catch (e) { input.checked = !on; toast(e.message, "error"); }
    }, `Save ${a.title}`);
    const nope = h("button", { type: "button", class: "icon-btn", title: "Not for me" }, "👎 Not for me");
    nope.addEventListener("click", async () => {
      try {
        await sendFeedback(a, "dislike");
        if (onDismiss && state.user.personalised) onDismiss();
        toast(state.user.personalised ? "Hidden from personalised suggestions." : "Preference saved for personalised suggestions.", "ok", { label: "Undo", run: () => sendFeedback(a, "undislike").then(() => toast("Preference removed.")) });
      } catch (e) { toast(e.message, "error"); }
    });
    const done = h("button", { type: "button", class: "icon-btn" + (st.rating ? " done" : "") }, st.rating ? `★ ${st.rating}` : "✓ Done it");
    done.addEventListener("click", () => openRateDialog(a, (r) => { done.textContent = `★ ${r}`; done.classList.add("done"); }));
    return h("div", { class: "card-actions" }, like, save, h("span", { class: "spacer" }), nope, done);
  }

  function openRateDialog(a, onDone) {
    let chosen = (a.state && a.state.rating) || 0;
    const saveBtn = spaceButton("Save rating", async () => {
      if (!chosen) { toast("Choose 1 to 5 stars first"); return; }
      saveBtn.disabled = true;
      try {
        const res = await api("/api/ratings", { method: "POST", body: { activity_id: a.id, rating: chosen } });
        a.state = { ...(a.state || {}), ...res.state };
        close();
        toast("Rating saved.");
        if (onDone) onDone(chosen);
      } catch (e) { toast(e.message, "error"); saveBtn.disabled = false; }
    });
    const close = openModal(h("div", {}, h("p", { class: "eyebrow" }, "Done it?"),
      h("h2", {}, h("span", { "aria-hidden": "true" }, a.emoji), a.title),
      h("p", { class: "muted" }, "How much did you enjoy it? Ratings teach the collaborative part of FreeHour what people like you enjoy."),
      h("div", { style: { margin: "1rem 0 1.4rem", "--uv-star-size": "2.6rem" } }, starRating(chosen, (v) => { chosen = v; })),
      h("div", { class: "cta-center" }, saveBtn)), `Rate ${a.title}`);
  }

  /* ------------------------------------------------------------ explore */
  async function viewExplore() {
    const data = await api("/api/activities");
    const all = data.activities;
    let q = "", category = "all", sort = "rating";
    const search = field("Search activities", "search", "off");
    const catSelect = h("select", { class: "select", "aria-label": "Category" }, h("option", { value: "all" }, "All categories"),
      Object.entries(state.meta.categories).map(([k, c]) => h("option", { value: k }, c.label)));
    const sortSelect = h("select", { class: "select", "aria-label": "Sort by" }, h("option", { value: "rating" }, "Top rated"),
      h("option", { value: "short" }, "Shortest first"), h("option", { value: "cheap" }, "Cheapest first"), h("option", { value: "az" }, "A–Z"));
    const grid = h("div", { class: "mini-cards" });
    const count = h("p", { class: "count-note", "aria-live": "polite" });

    function draw() {
      let items = all.filter((a) => (category === "all" || a.category === category) &&
        (!q || a.title.toLowerCase().includes(q) || a.description.toLowerCase().includes(q) || a.tags.some((t) => t.includes(q))));
      const by = {
        rating: (x, y) => (y.stats.average || 0) - (x.stats.average || 0),
        short: (x, y) => x.duration_min - y.duration_min,
        cheap: (x, y) => x.cost_cny - y.cost_cny,
        az: (x, y) => x.title.localeCompare(y.title),
      };
      items = items.sort(by[sort]);
      count.textContent = `${items.length} of ${all.length} activities`;
      grid.replaceChildren(...items.map((a) => {
        const c = cat(a.category);
        return h("button", { type: "button", class: "mini-card", style: { "--cat": c.colour }, onclick: () => openActivity(a, draw) },
          h("div", { class: "emoji-bubble", "aria-hidden": "true" }, a.emoji),
          h("div", {}, h("div", { class: "t" }, a.title), h("div", { class: "s" }, `${c.label} · ${duration(a.duration_min)} · ${cost(a.cost_cny)}`)),
          h("span", { class: "badge" }, a.state.saved ? "🔖" : "", a.stats.average ? ` ★${a.stats.average.toFixed(1)}` : ""));
      }));
    }
    search.input.addEventListener("input", () => { q = search.input.value.trim().toLowerCase(); draw(); });
    catSelect.addEventListener("change", () => { category = catSelect.value; draw(); });
    sortSelect.addEventListener("change", () => { sort = sortSelect.value; draw(); });
    draw();
    return h("div", {}, h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Catalogue"),
      h("h2", {}, "Explore all 180 activities"))),
      h("div", { class: "glass explore-tools" }, search.wrap, catSelect, sortSelect), count, grid);
  }

  function openActivity(a, onChange) {
    const c = cat(a.category);
    const myRating = starRating(a.state.rating || 0, async (v) => {
      try {
        const res = await api("/api/ratings", { method: "POST", body: { activity_id: a.id, rating: v } });
        a.state = res.state; a.stats = res.stats;
        toast(`Rated ${v}★ — thanks!`);
        if (onChange) onChange();
      } catch (e) { toast(e.message, "error"); }
    });
    const info = [["When", a.times.join(", ")], ["Seasons", a.seasons.length === 4 ? "all year" : a.seasons.join(", ")],
      ["Good with", a.social.join(", ")], ["Where", a.location], ["Avoid when", a.avoid_weather.join(", ") || "—"]];
    openModal(h("div", { style: { "--cat": c.colour } },
      h("p", { class: "eyebrow" }, c.label),
      h("h2", {}, h("span", { class: "emoji-bubble", style: { width: "46px", height: "46px", fontSize: "1.5rem" }, "aria-hidden": "true" }, a.emoji), a.title),
      h("p", { class: "muted" }, a.description), metaChips(a),
      h("div", { class: "chips", style: { margin: "0.9rem 0" } }, a.tags.map((t) => h("span", { class: "chip", style: { cursor: "default" } }, `#${t}`))),
      h("table", { class: "data" }, h("tbody", {}, info.map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v))))),
      h("hr", { class: "divider" }),
      h("div", { class: "row" }, h("span", { class: "field-label", style: { margin: 0 } }, "Aggregate rating"),
        a.stats.average ? starRating(a.stats.average, null, true) : h("span", { class: "faint" }, "no ratings yet"),
        a.stats.ratings ? h("span", { class: "faint" }, `${a.stats.average.toFixed(1)} from ${a.stats.ratings} ratings`) : null),
      h("div", { class: "row", style: { marginTop: "0.8rem" } }, h("span", { class: "field-label", style: { margin: 0 } }, "Your rating"), myRating),
      h("div", { style: { marginTop: "1rem" } }, cardActions(a, null))), a.title);
  }

  /* ------------------------------------------------------------ profile */
  async function viewProfile() {
    const page = h("div", {});
    async function load() {
      const p = await api("/api/profile");
      state.user = p.user;
      page.replaceChildren(render(p));
    }

    function render(p) {
      const reload = () => load().catch((e) => toast(e.message, "error"));
      const tagPills = p.tags.map((t) => h("span", { class: "tag-pill" }, `#${t.tag}`, h("span", { class: "src" }, t.source),
        h("button", { type: "button", "aria-label": `Delete tag ${t.tag}`, onclick: async () => {
          await api(`/api/profile/tags/${encodeURIComponent(t.tag)}`, { method: "DELETE" });
          toast(`Removed #${t.tag}. Feedback will not add it back automatically.`);
          reload();
        } }, "✕"),
        h("span", { class: "w", style: { width: `${Math.round(t.weight * 100)}%` } })));
      const active = new Set(p.tags.map((t) => t.tag));
      const addSelect = h("select", { class: "select", "aria-label": "Add an interest tag" }, h("option", { value: "" }, "Add a tag…"),
        state.meta.tag_groups.map((g) => h("optgroup", { label: g.name }, g.tags.filter((t) => !active.has(t)).map((t) => h("option", { value: t }, `#${t}`)))));
      addSelect.addEventListener("change", async () => {
        if (!addSelect.value) return;
        await api("/api/profile/tags", { method: "PUT", body: { tag: addSelect.value, weight: 0.8 } });
        toast(`Added #${addSelect.value}`);
        reload();
      });

      const personalSwitch = uvSwitch(p.user.personalised, async (on, input) => {
        try {
          state.user = (await api("/api/profile/settings", { method: "PUT", body: { personalised: on } })).user;
          toast(on ? "Personalised recommendations are on." : "Personalisation is off. FreeHour now ignores your profile when recommending.");
        } catch (e) { input.checked = !on; toast(e.message, "error"); }
      }, "Personalised recommendations");

      const list = (items, render, empty) => (items.length ? h("div", { class: "list" }, items.map(render)) : h("p", { class: "faint" }, empty));
      const left = h("div", { class: "stack" },
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Account"),
          h("div", { class: "row" }, h("span", { class: "avatar user-chip" }, h("span", { class: "avatar" }, p.user.username.slice(0, 1).toUpperCase())),
            h("div", {}, h("h3", { style: { margin: 0 } }, p.user.username), h("span", { class: "faint" }, p.user.demo ? "Shared demo account" : "Personal account")))),
        h("section", { class: "glass panel privacy-card" }, h("p", { class: "eyebrow" }, "Privacy controls"),
          h("div", { class: "toggle-row", style: { marginBottom: "0.6rem" } }, h("strong", { style: { color: "var(--ink)" } }, "Personalised recommendations"), personalSwitch),
          h("p", { class: "faint" }, "Off = FreeHour ignores your tags, ratings and likes and shows popular activities that fit your situation. You can switch back at any time."),
          h("hr", { class: "divider" }),
          h("div", { class: "stack", style: { gap: "0.6rem" } },
            h("a", { class: "btn-plain", href: "/api/profile/export", download: "" }, "⬇ Download my data (JSON)"),
            h("button", { type: "button", class: "btn-plain danger", onclick: () => confirmDelete() }, "🗑 Delete my account and all data")),
          h("p", { class: "faint", style: { marginTop: "0.8rem" } }, "Deleting removes your account, tags, ratings and reactions immediately and permanently.")));

      const right = h("div", { class: "stack" },
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Your interest tags"),
          h("p", { class: "faint" }, "The bar under each tag shows its weight. “quiz” tags came from setup, “feedback” tags were learnt from your likes and ratings, “manual” ones you added."),
          p.tags.length ? h("div", { class: "tag-editor" }, tagPills) : h("p", { class: "faint" }, "No tags yet."),
          h("div", { class: "row", style: { marginTop: "1rem" } }, addSelect),
          p.removed_tags.length ? h("p", { class: "faint", style: { marginTop: "0.8rem" } }, "Removed (never re-added automatically): ",
            p.removed_tags.map((t) => h("button", { type: "button", class: "why-toggle", style: { marginRight: "0.5rem" }, onclick: async () => {
              await api("/api/profile/tags", { method: "PUT", body: { tag: t, weight: 0.6 } }); reload();
            } }, `#${t} ↺`))) : null),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Saved for later"),
          list(p.saved, (a) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, a.emoji), h("span", { class: "grow" }, a.title),
            h("button", { type: "button", class: "icon-btn", onclick: async () => { await sendFeedback(a, "unsave"); reload(); } }, "Remove")), "Nothing saved yet — tap the bookmark on any card.")),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Your ratings"),
          list(p.rated, (r) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, r.activity.emoji), h("span", { class: "grow" }, r.activity.title),
            starRating(r.rating, null, true),
            h("button", { type: "button", class: "icon-btn", "aria-label": `Remove rating for ${r.activity.title}`, onclick: async () => {
              await api(`/api/ratings/${r.activity.id}`, { method: "DELETE" }); reload();
            } }, "✕")), "No ratings yet.")),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Marked “not for me”"),
          list(p.disliked, (a) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, a.emoji), h("span", { class: "grow" }, a.title),
            h("button", { type: "button", class: "icon-btn", onclick: async () => { await sendFeedback(a, "undislike"); reload(); } }, "Undo")), "Nothing hidden.")));
      return h("div", {}, h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Profile"), h("h2", {}, "You are in control"))),
        h("div", { class: "profile-grid" }, left, right));
    }

    function confirmDelete() {
      const input = h("input", { type: "text", class: "select", "aria-label": "Type DELETE to confirm", placeholder: "Type DELETE", style: { width: "100%" } });
      const btn = h("button", { type: "button", class: "btn-plain danger", onclick: async () => {
        if (input.value !== "DELETE") { toast("Type DELETE in capitals to confirm", "error"); return; }
        await api("/api/profile", { method: "DELETE", body: { confirm: "DELETE" } });
        close();
        state.user = null;
        toast("Your account and all its data have been deleted.");
        go("/login");
      } }, "Delete everything permanently");
      const close = openModal(h("div", {}, h("h2", {}, "Delete your account?"),
        h("p", { class: "muted" }, "This removes your account, interest tags, ratings, likes and saved items. It cannot be undone."),
        input, h("div", { class: "row", style: { marginTop: "1rem" } }, btn)), "Delete account");
    }

    await load();
    return page;
  }

  /* ------------------------------------------------------------ how it works */
  function viewHow() {
    const step = (title, text) => h("div", { class: "step" }, h("h3", {}, title), h("p", {}, text));
    return h("div", { class: "stack" },
      h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Transparency"), h("h2", {}, "How FreeHour chooses for you"))),
      h("section", { class: "glass panel" },
        h("p", {}, "FreeHour combines your stated interests, activity-rating patterns and catalogue popularity, then filters and ranks activities for your selected situation."),
        h("div", { class: "steps" },
          step("Filter by situation", "Activities that do not fit your time, budget, weather, season, company or accessibility needs are removed first. Safety and money rules are never relaxed."),
          step("Your interests", "Content-based filtering compares the tags and descriptions of each activity (TF-IDF vectors) with your interest tags, ratings and preferences."),
          step("Related activities", "Item-based collaborative filtering finds activities with similar rating patterns. The development dataset includes simulated profiles, described below."),
          step("Blend and diversify", "The personalised blend combines interests and related activity ratings. The collaborative share reaches its 30% cap after four rating or reaction signals. A diversity step favours a mix of activities."),
          step("Explain", "Every card says why it was chosen and shows how the score was built, so you can judge the suggestion yourself."))),
      h("section", { class: "glass panel" }, h("h3", {}, "What data is used — and what is not"),
        h("div", { class: "table-wrap" }, h("table", { class: "data" }, h("thead", {}, h("tr", {}, h("th", {}, "Data"), h("th", {}, "Why"), h("th", {}, "Your control"))),
          h("tbody", {},
            h("tr", {}, h("td", {}, "Username + salted password hash"), h("td", {}, "To sign you in"), h("td", {}, "Delete account")),
            h("tr", {}, h("td", {}, "Interest tags"), h("td", {}, "Content-based matching"), h("td", {}, "View, add or delete any tag")),
            h("tr", {}, h("td", {}, "Ratings, likes, saves, “not for me”"), h("td", {}, "Learning your taste; hiding dislikes"), h("td", {}, "Remove or undo any of them")),
            h("tr", {}, h("td", {}, "Situation (time, budget, weather…)"), h("td", {}, "Filtering for this request"), h("td", {}, "Sent with each request; not saved to your account")),
            h("tr", {}, h("td", {}, "Name, age, gender, contacts, GPS"), h("td", {}, "Never collected"), h("td", {}, "—")))))),
      h("section", { class: "glass panel" }, h("h3", {}, "Your rights"),
        h("ul", { class: "data-list" },
          h("li", {}, "Switch personalisation off in Profile to use aggregate popularity and your selected situation. Stored interests and activity history are excluded from recommendation filtering and ranking."),
          h("li", {}, "Manage the tags that describe you, and see which ones were learnt automatically."),
          h("li", {}, "Download all your data as JSON, or delete your account and everything linked to it immediately."),
          h("li", {}, "These controls follow data-protection principles in UK GDPR and China’s PIPL, and China’s 2022 rules on algorithmic recommendation services."))),
      h("section", { class: "glass panel" }, h("h3", {}, "About the aggregate ratings"),
        h("p", { class: "muted" }, "To develop and test collaborative filtering, FreeHour is seeded with 300 simulated student profiles generated from nine personas (for example “Outdoor Explorer” or “Culture Seeker”). Simulated users cannot sign in and are reported as simulated in our evaluation. Ratings submitted through registered and demo accounts are included in the aggregate. Insights reports these accounts separately.")),
      h("section", { class: "glass panel" }, h("h3", {}, "Credits"),
        h("ul", { class: "credits" },
          h("li", {}, "Interface components adapted from Uiverse.io (MIT License): Space button by thierry, Learn-more button by cssbuttons.io, heart by Catraco, bookmark by Galahad, star rating by SelfMadeSystem, glass radio by chandu.exe, switch by satyam, word loader by kotsu, input by liyaxu123, orb by Andrew Manzyk."),
          h("li", {}, "Background videos: free animated backgrounds from MotionSites (motionsites.ai), streamed from their CDN under their terms of use."),
          h("li", {}, "Visual mood inspired by Active Theory (activetheory.net); no code or assets were copied."),
          h("li", {}, "Activity dataset written by the FreeHour team, released under CC BY 4.0."))));
  }

  /* ------------------------------------------------------------ insights */
  async function viewInsights() {
    const d = await api("/api/insights");
    const s = d.dataset;
    const tiles = [["Activities", s.activities], ["Categories", s.categories], ["Interest tags", s.tags], ["Ratings", s.ratings],
      ["Simulated users", s.synthetic_users], ["Registered accounts", s.real_users], ["Account ratings", s.real_ratings],
      ["Demo account", s.demo_users], ["Demo ratings", s.demo_ratings], ["Free activities", s.free]];
    const maxCat = Math.max(...Object.values(s.per_category));
    const sections = [
      h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Insights"), h("h2", {}, "Data and evaluation"))),
      h("section", { class: "tiles" }, tiles.map(([k, v]) => h("div", { class: "tile" }, h("div", { class: "v" }, String(v)), h("div", { class: "k" }, k)))),
      h("section", { class: "glass panel" }, h("h3", {}, "Activities per category"),
        h("div", { class: "cat-bars" }, Object.entries(s.per_category).map(([k, n]) => h("div", { class: "cat-bar" }, h("span", {}, cat(k).label),
          h("div", { class: "bar" }, h("div", { style: { width: `${(n / maxCat) * 100}%`, background: cat(k).colour } })), h("span", {}, String(n)))))),
    ];
    const ev = d.evaluation;
    if (ev && ev.algorithms) {
      const keys = ["precision@10", "recall@10", "ndcg@10", "hit_rate@10", "coverage", "diversity", "novelty"];
      const best = {};
      keys.forEach((k) => { best[k] = Math.max(...ev.algorithms.map((r) => r[k])); });
      sections.push(h("section", { class: "glass panel" }, h("h3", {}, "Offline evaluation (held-out ratings)"),
        h("p", { class: "faint" }, ev.note),
        h("div", { class: "table-wrap" }, h("table", { class: "data" },
          h("thead", {}, h("tr", {}, h("th", {}, "Algorithm"), keys.map((k) => h("th", {}, k)))),
          h("tbody", {}, ev.algorithms.map((r) => h("tr", { class: r.name.startsWith("Hybrid") ? "best" : null }, h("td", {}, r.name),
            keys.map((k) => h("td", { class: "num" }, (r[k] === best[k] ? "★ " : "") + r[k].toFixed(3))))))))));
    } else {
      sections.push(h("section", { class: "glass panel" }, h("p", { class: "muted" }, "No evaluation results yet. Run “python -m evaluation.evaluate” to generate them.")));
    }
    if (d.charts.length) {
      const captions = { "algorithms.png": "Accuracy and beyond-accuracy metrics by algorithm", "cold_start.png": "Cold start: precision as users rate more",
        "diversity_tradeoff.png": "Diversity versus accuracy for the “surprise me” slider", "dataset.png": "Dataset overview", "ratings.png": "Rating distribution" };
      sections.push(h("section", { class: "charts" }, d.charts.map((name) => h("figure", {},
        h("img", { src: `/insights/${name}`, alt: captions[name] || name, loading: "lazy" }), h("figcaption", {}, captions[name] || name)))));
    }
    return h("div", { class: "stack" }, sections);
  }

  /* ------------------------------------------------------------ router */
  const ROUTES = { "/login": viewLogin, "/onboarding": viewOnboarding, "/discover": viewDiscover, "/explore": viewExplore,
    "/profile": viewProfile, "/how": viewHow, "/insights": viewInsights };
  const PUBLIC = new Set(["/login", "/how", "/insights"]);

  async function router() {
    if (closeCurrentModal) closeCurrentModal();
    let path = location.hash.slice(1) || (state.user ? "/discover" : "/login");
    if (!ROUTES[path]) path = "/discover";
    if (!state.user && !PUBLIC.has(path)) path = "/login";
    if (state.user && !state.user.onboarded && !PUBLIC.has(path)) path = "/onboarding";
    if (state.user && path === "/login") path = state.user.onboarded ? "/discover" : "/onboarding";
    if (state.user && state.user.onboarded && path === "/onboarding") path = "/discover";
    if (`#${path}` !== location.hash) history.replaceState(null, "", `#${path}`);
    document.body.classList.toggle("landing", path === "/login");
    renderNav(path);
    // v3.0: show the loader only when a view is slow (no flash on fast pages), ignore stale navigations
    // and let the new view ease in.
    const token = ++routeToken;
    const slow = setTimeout(() => {
      if (token === routeToken) app.replaceChildren(h("div", { class: "loader-wrap" }, wordsLoader("loading", ["ideas", "activities", "your profile", "the city"])));
    }, 260);
    try {
      const view = await ROUTES[path]();
      if (token !== routeToken) return;
      clearTimeout(slow);
      if (view && view.classList) view.classList.add("view-enter");
      app.replaceChildren(view);
    } catch (e) {
      clearTimeout(slow);
      if (e.status === 401) { state.user = null; go("/login"); return; }
      app.replaceChildren(h("div", { class: "glass panel empty" }, h("h3", {}, "Something went wrong"), h("p", { class: "muted" }, e.message)));
    }
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  }
  let routeToken = 0;

  /* v3.0 motion: a soft light follows the pointer across cards, and the top bar settles once the page scrolls. */
  function motion() {
    let pending = null;
    document.addEventListener("pointermove", (e) => {
      const card = e.target.closest && e.target.closest(".rec-card, .mini-card, .step, .tile");
      if (!card) return;
      if (pending) cancelAnimationFrame(pending);
      pending = requestAnimationFrame(() => {
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${e.clientX - r.left}px`);
        card.style.setProperty("--my", `${e.clientY - r.top}px`);
      });
    }, { passive: true });
    const bar = document.querySelector(".topbar");
    const onScroll = () => bar && bar.classList.toggle("scrolled", window.scrollY > 8);
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  async function boot() {
    motion();
    try { state.meta = await api("/api/meta"); }
    catch (e) { app.replaceChildren(h("div", { class: "glass panel empty" }, h("h3", {}, "FreeHour cannot reach its server"), h("p", { class: "muted" }, e.message))); return; }
    try { state.user = (await api("/api/me")).user; } catch (e) { state.user = null; }
    window.addEventListener("hashchange", router);
    router();
  }

  boot();
})();
