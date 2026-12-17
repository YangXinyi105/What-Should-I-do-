/* FreeHour single-page app. h() inserts dynamic text as text nodes. Only
 * the fixed, locally defined icon strings below may be passed to svg().
 */
(function () {
  "use strict";

  const app = document.getElementById("app");
  const state = { user: null, meta: null, ctx: null };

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

  // Keep the submitting controls locked until the server acknowledges the change.
  async function runAction(controls, action, onError = showError) {
    const list = Array.isArray(controls) ? controls : [controls];
    if (list.some((control) => control.disabled)) return;
    list.forEach((control) => { control.disabled = true; });
    try { await action(); }
    catch (e) { onError(e); }
    finally { list.forEach((control) => { control.disabled = false; }); }
  }

  const accountChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("freehour.account") : null;
  function announceAccount() {
    accountChannel?.postMessage(state.user?.id ?? null);
  }
  if (accountChannel) accountChannel.onmessage = ({ data }) => {
    if (data !== (state.user?.id ?? null)) location.reload();
  };
  window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });

  function clearAccount() {
    state.user = null;
    state.ctx = null;
    document.getElementById("toasts").replaceChildren();
  }

  const REQUEST_TIMEOUT_MS = 12000;

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: { "X-FreeHour": "1" }, credentials: "same-origin" };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const account = state.user?.id;
    // This identifies the account shown in the tab. The cookie still authenticates it.
    if (account !== undefined) init.headers["X-FreeHour-Account"] = String(account);
    const writes = init.method !== "GET" && path !== "/api/recommendations";
    const failure = (reason) => {
      const hint = writes ? "Reload to check the saved state before trying again." : "Check the connection and try again.";
      const error = new Error(`${reason} ${hint}`);
      error.reloadFirst = writes;
      return error;
    };
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    let res, data;
    try {
      res = await fetch(path, { ...init, signal: controller.signal });
      // A proxy or interrupted response can return an HTML page with HTTP 200.
      // Only an API document can acknowledge a write.
      if (res.headers.get("content-type")?.split(";")[0].trim() === "application/json") {
        try { data = await res.json(); }
        catch (e) { if (!(e instanceof SyntaxError)) throw e; }
      }
    } catch (e) {
      if (controller.signal.aborted) throw failure("FreeHour timed out.");
      if (e instanceof TypeError) throw failure("The connection to FreeHour was interrupted.");
      throw e;
    } finally {
      clearTimeout(timer);
    }
    if (!res.ok) {
      const err = typeof data?.error === "string" ? new Error(data.error) : failure(`FreeHour returned HTTP ${res.status}.`);
      err.status = res.status;
      if (data?.code === "account_changed") location.reload();
      if (res.status === 401 && account !== undefined && account === state.user?.id && path !== "/api/login") {
        clearAccount();
        go("/login");
      }
      throw err;
    }
    if (!data || typeof data !== "object" || Array.isArray(data) || !Object.keys(data).length ||
        (options.confirm && data[options.confirm] !== true)) {
      throw failure("FreeHour returned an unexpected response.");
    }
    if (account !== undefined && state.user?.id !== account) {
      throw new Error("The account changed while this request was in progress. Reload to continue.");
    }
    return data;
  }

  function showError(error) {
    const reload = error.reloadFirst ? { label: "Reload", run: () => location.reload() } : null;
    toast(error.message, "error", reload);
  }

  function recoveryPanel(title, detail, retry) {
    const button = h("button", { type: "button", class: "btn-plain",
      onclick: (event) => runAction(event.currentTarget, retry) }, "Try again");
    return h("div", { class: "glass panel empty" }, h("h3", {}, title),
      h("p", { class: "muted", role: "alert" }, detail), button);
  }

  function toast(message, kind = "ok", action = null) {
    const t = h("div", { class: "toast" + (kind === "error" ? " error" : ""), role: kind === "error" ? "alert" : null }, message);
    if (action) {
      t.append(" ", h("button", { type: "button", class: "why-toggle", onclick: (e) => runAction(e.currentTarget, async () => { await action.run(); t.remove(); }) }, action.label));
    }
    (document.querySelector("#modal-root .modal-status") || document.getElementById("toasts")).append(t);
    if (kind === "error" && action) {
      t.append(h("button", { type: "button", class: "why-toggle", onclick: () => t.remove() }, "Dismiss"));
    } else {
      setTimeout(() => t.remove(), action ? 6500 : 3800);
    }
  }

  let closeCurrentModal = null;
  function openModal(content, label, onClose) {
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
      if (onClose) onClose();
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
    const dialog = h("div", { class: "modal glass", role: "dialog", "aria-modal": "true", "aria-label": label, tabindex: "-1" }, closeBtn, content, h("div", { class: "modal-status", role: "status" }));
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
  const BUDGET_LIMITS = [0, 50, 150];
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
    const wrap = h("div", { class: "uv-rating" + (readonly ? " readonly" : ""), role: readonly ? "img" : "radiogroup", "aria-label": readonly ? `Rated ${value} out of 5` : "Your rating" });
    for (let v = 1; v <= 5; v++) {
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
      : [["/how", "How it works"], ["/insights", "Insights"], [state.user ? "/onboarding" : "/login", state.user ? "Set up" : "Sign in"]];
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

  function logout(event) {
    return runAction(event.currentTarget, async () => {
      await api("/api/logout", { method: "POST", confirm: "ok" });
      clearAccount();
      announceAccount();
      toast("Signed out. See you next free hour!");
      go("/login");
    }, (e) => toast(`Sign-out could not be confirmed. ${e.message}`, "error", { label: "Reload", run: () => location.reload() }));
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

    const loginError = (e) => { err.textContent = e.message; };
    const demo = learnMore("Try the demo account", () => runAction([submit, demo], async () => {
      state.user = (await api("/api/demo", { method: "POST" })).user;
      announceAccount();
      toast("Welcome! You are using the shared demo account.");
      go(state.user.onboarded ? "/discover" : "/onboarding");
    }, loginError), "17rem");

    const form = h("form", { class: "glass auth-card", novalidate: true }, h("p", { class: "eyebrow" }, "Welcome"),
      h("h2", {}, "Find your next free hour"), h("p", { class: "muted" }, "Sign in or create an account in seconds."),
      tabs, user.wrap, pass.wrap, hint, err,
      h("div", { class: "auth-actions" }, submit, h("div", { class: "or" }, "or"), demo),
      h("p", { class: "faint", style: { marginTop: "1.1rem" } },
        "You can export or delete your personal account in Profile. The demo account is shared, and other demo users can see its activity."));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      await runAction([submit, demo], async () => {
        const data = await api(mode === "login" ? "/api/login" : "/api/register", {
          method: "POST", body: { username: user.input.value.trim(), password: pass.input.value },
        });
        state.user = data.user;
        announceAccount();
        go(state.user.onboarded ? "/discover" : "/onboarding");
      }, loginError);
    });

    const hero = h("section", { class: "hero" }, orb(),
      h("p", { class: "eyebrow" }, "Thematic Project · Group 8"),
      h("h1", {}, "What should ", h("span", { class: "gradient-text" }, "I do?")),
      h("p", { class: "lead" }, "FreeHour turns spare time into something worth doing. Tell it how long you have, your budget, the weather and who you are with — it recommends activities around Wuhan and explains every pick."),
      h("div", { class: "feature-chips" }, h("span", {}, "🧭 Context-aware"), h("span", {}, "🧠 Confidence-weighted hybrid"),
        h("span", {}, "💬 Explains every pick"), h("span", {}, "🔒 You control your data")));
    return h("div", { class: "landing-wrap" }, hero, form);
  }

  /* ------------------------------------------------------------ onboarding */
  function viewOnboarding() {
    const data = { consent: false, tags: new Set(), prefs: { energy: null, setting: "any", budget: "any" }, ratings: {} };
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

    async function finish() {
      const controls = [...box.querySelectorAll("button, input")].filter(control => !control.disabled);
      await runAction(controls, async () => {
        const payload = data.consent
          ? { consent: true, tags: [...data.tags], prefs: data.prefs, ratings: data.ratings }
          : { consent: false, tags: [], prefs: {}, ratings: {} };
        state.user = (await api("/api/onboarding", { method: "POST", body: payload })).user;
        toast(data.consent ? "Profile ready — here are your first ideas!" : "All set. Personalisation is off; you can turn it on in Profile.");
        if (box.isConnected && location.hash === "#/onboarding") go("/discover");
      });
    }

    function consentStep() {
      // Send profile inputs only after this explicit choice.
      const yes = spaceButton("Yes, personalise", () => { data.consent = true; next(); });
      const no = learnMore("No thanks", () => { data.consent = false; finish(); }, "12rem");
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 1 of 4 · Your choice"),
        h("h2", {}, "Should FreeHour personalise your suggestions?"),
        h("p", { class: "muted" }, "If you agree, FreeHour uses the interests you choose, your ratings and your likes to estimate what you will enjoy. It never asks for your real name, age, gender, contacts or location."),
        h("ul", { class: "data-list" },
          h("li", {}, "Used for personalisation: interest tags, ratings, reactions and three optional preferences. Bookmarks are saved for later."),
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
      const update = () => { count.textContent = `${data.tags.size} of 15 selected`; };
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
        h("p", { class: "muted" }, "Choose up to 15 interest tags or continue without them. You can edit your choices later in Profile."),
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
      const done = spaceButton("Show me ideas", finish);
      const items = state.meta.quick_rate.map((a) => h("div", { class: "item", style: { "--cat": cat(a.category).colour } },
        h("div", { class: "row", style: { marginBottom: "0.5rem", flexWrap: "nowrap" } },
          h("div", { class: "emoji-bubble", style: { width: "40px", height: "40px", fontSize: "1.25rem" }, "aria-hidden": "true" }, a.emoji),
          h("strong", { style: { fontSize: "0.9rem", lineHeight: "1.25" } }, a.title)),
        starRating(data.ratings[a.id] || 0, (v) => { data.ratings[a.id] = v; })));
      return h("div", {}, h("p", { class: "eyebrow" }, "Step 4 of 4 · Optional"), h("h2", {}, "Tried any of these?"),
        h("p", { class: "muted" }, "Rate the ones you have done. Ratings help FreeHour learn which activities tend to be rated similarly. Skip any you have not tried."),
        h("div", { class: "quick-rate" }, items),
        h("div", { class: "wizard-nav" }, backBtn(), done));
    }

    render();
    return h("div", {}, box);
  }

  /* ------------------------------------------------------------ discover */
  function defaultContext() {
    return { minutes: 120, budget: 150, company: "solo", energy: 0, weather: "sunny",
      time_of_day: state.meta.defaults.time_of_day, setting: "any", prefer_eco: false, limit_screen: false,
      accessible_only: false, include_done: false, adventurous: 0.3 };
  }

  function viewDiscover() {
    state.ctx = state.ctx || defaultContext();
    const ctx = state.ctx;
    const set = (key) => (v) => { ctx[key] = v; };
    const results = h("section", { "aria-live": "polite", "aria-busy": "false" });

    const group = (title, key, options) => h("div", { class: "ctx" }, h("span", { class: "field-label" }, title), glassGroup(title, options, ctx[key], set(key)));
    const toggle = (text, key) => h("div", { class: "toggle-row" }, h("span", {}, text), uvSwitch(ctx[key], set(key), text));
    const range = h("input", { type: "range", min: 0, max: 100, value: Math.round(ctx.adventurous * 100), "aria-label": "Familiar or surprising" });
    range.addEventListener("input", () => { ctx.adventurous = range.value / 100; });

    const panel = h("aside", { class: "glass context-panel", "aria-label": "Your situation" },
      h("p", { class: "eyebrow" }, "Right now"), h("h3", {}, "What’s your situation?"),
      group("Time available", "minutes", [{ value: 30, label: "30m" }, { value: 60, label: "1h" }, { value: 120, label: "2h" }, { value: 240, label: "4h" }, { value: 720, label: "Day" }]),
      group("Budget", "budget", [...BUDGET_LIMITS.map(value => ({ value, label: cost(value) })), { value: 100000, label: "Any" }]),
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

    let latestRequest = 0;
    let shown = [];
    let displayedContext = null;
    async function find(more, retryContext) {
      const request = ++latestRequest;
      const context = retryContext || (more ? displayedContext : { ...ctx });
      results.setAttribute("aria-busy", "true");
      results.replaceChildren(h("div", { class: "loader-wrap" }, wordsLoader("finding", ["hikes", "museums", "galleries", "street food"])));
      try {
        const data = await api("/api/recommendations", { method: "POST", body: { context, exclude: more ? shown : [] } });
        // A later search owns the visible results and its own pagination history.
        if (request !== latestRequest || !results.isConnected) return;
        displayedContext = data.context;
        shown = (more ? shown : []).concat(data.items.map((item) => item.activity.id));
        renderResults(data, more);
      } catch (e) {
        if (request !== latestRequest || !results.isConnected || e.status === 401) return;
        results.replaceChildren(recoveryPanel("Could not load recommendations", e.message, () => find(more, context)));
      } finally {
        if (request === latestRequest) results.setAttribute("aria-busy", "false");
      }
    }

    function renderResults(data, more) {
      const parts = [];
      const ctx = data.context;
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
          const card = recCard(item, data.mode === "personalised");
          card.style.animationDelay = `${i * 70}ms`;
          return card;
        })));
      }
      results.replaceChildren(...parts);
      if (more || window.matchMedia("(max-width: 980px)").matches) results.scrollIntoView({ block: "start" });
    }

    return h("div", {}, h("div", { class: "page-head" },
      h("div", {}, h("p", { class: "eyebrow" }, `${greet}, ${state.user.username}`), h("h2", {}, "What should you do with your free time?"))),
      h("div", { class: "discover" }, panel, results));
  }

  function metaChips(a) {
    return h("div", { class: "meta-chips" }, h("span", {}, `⏱ ${duration(a.duration_min)}`), h("span", {}, cost(a.cost_cny)),
      h("span", {}, SETTING[a.setting]), h("span", {}, ENERGY[a.energy]),
      a.accessible ? h("span", { title: "Step-free according to the activity catalogue. Check with the venue before travelling." }, "♿ Step-free") : null, a.eco ? h("span", {}, "🌱 Low-carbon") : null);
  }

  const weightPercent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 2 });

  function confidenceDetails(components) {
    // Display the evidence used by the model for this candidate. Earlier APIs returned only scores.
    if (!Number.isFinite(components.cf_weight)) return null;
    const weight = components.cf_weight;
    const share = weight > 0 && weight < 0.0001 ? "<0.01%" : weightPercent.format(weight);
    const details = h("div", { class: "confidence-details" },
      h("strong", {}, `Collaborative share of the personalised blend: ${share}`));
    if (components.rated_items === 0) {
      details.append(h("p", {}, "There is no activity feedback yet. The personalised blend uses the content signal alone."));
    } else if (Number.isInteger(components.valid_neighbours) && Number.isInteger(components.rated_items)) {
      details.append(h("p", {}, `Supporting neighbours: ${components.valid_neighbours} of ${components.rated_items} activities you rated or reacted to.`));
      if (Number.isFinite(components.neighbour_coverage) && Number.isFinite(components.neighbour_strength)) {
        details.append(h("p", {}, `Coverage: ${weightPercent.format(components.neighbour_coverage)}. Mean similarity: ${components.neighbour_strength.toFixed(3)} on a 0–1 scale.`));
      }
      if (Number.isFinite(components.data_confidence)) {
        details.append(h("p", {}, `History factor n/(n + 8): ${components.data_confidence.toFixed(3)}.`));
      }
      if (weight === 0) {
        const reason = Number.isFinite(components.collaborative)
          ? "The model produced a collaborative score, but its neighbours fall below the support threshold."
          : "A collaborative prediction is unavailable for this activity.";
        details.append(h("p", {}, reason + " The personalised blend uses the content signal alone."));
      }
    }
    return details;
  }

  function recCard(item, personalised) {
    const a = item.activity;
    const c = cat(a.category);
    const card = h("article", { class: "rec-card" + (item.exploration ? " explore" : ""), style: { "--cat": c.colour } });
    const reasons = item.reasons;
    const panelId = `why-${a.id}-${Math.random().toString(36).slice(2, 7)}`;
    const comps = item.components;
    const bars = [[personalised ? "Popularity for your interests" : "Aggregate popularity", comps.popularity], ["Fits right now", comps.context]];
    if (personalised) bars.unshift(["Your interests", comps.content], ["Item-based CF", comps.collaborative]);
    const panel = h("div", { class: "why-panel", id: panelId },
      reasons.length > 3 ? h("ul", { class: "reasons" }, reasons.slice(3).map((r) => h("li", {}, r))) : null,
      personalised ? confidenceDetails(comps) : null,
      h("p", { class: "faint", style: { margin: "0.55rem 0 0.25rem" } }, "Ranking signals on a 0–100 scale:"),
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
        h("div", { class: "match-ring", style: { "--p": item.match }, title: "Relevance score before list diversification, on a 0–100 scale" },
          h("span", {}, String(item.match), h("small", {}, "MATCH / 100")))),
      h("p", { class: "card-desc" }, a.description), metaChips(a),
      h("ul", { class: "reasons" }, reasons.slice(0, 3).map((r) => h("li", { class: r.startsWith("Something different") ? "explore-reason" : null }, r))),
      why, panel, cardActions(a, () => {
        const position = document.createComment("dismissed activity");
        card.replaceWith(position);
        return () => position.replaceWith(card);
      }));
    return card;
  }

  async function sendFeedback(a, action) {
    const res = await api("/api/feedback", { method: "POST", body: { activity_id: a.id, action } });
    // Saving and reacting are independent writes and may finish in either order.
    const field = action === "save" || action === "unsave" ? "saved" : "reaction";
    a.state = { ...(a.state || {}), [field]: res.state[field] };
    return res.state;
  }

  function cardActions(a, onDismiss, showRate = true) {
    const st = a.state || {};
    const react = (action, onSuccess) => runAction([likeInput, nope], async () => {
      await sendFeedback(a, action);
      likeInput.checked = a.state.reaction === "like";
      onSuccess();
    }, (e) => { likeInput.checked = a.state?.reaction === "like"; showError(e); });
    const like = heart(st.reaction === "like", (on) =>
      react(on ? "like" : "unlike", () => toast(on ? "Like saved." : "Like removed.")), `Like ${a.title}`);
    const likeInput = like.querySelector("input");
    const save = bookmark(st.saved, (on, input) => runAction(input, async () => {
      await sendFeedback(a, on ? "save" : "unsave");
      toast(on ? "Saved for later (see Profile)." : "Removed from saved.");
    }, (e) => { input.checked = !on; showError(e); }), `Save ${a.title}`);
    const nope = h("button", { type: "button", class: "icon-btn", title: "Not for me" }, "👎 Not for me");
    nope.addEventListener("click", () => {
      const previousReaction = a.state?.reaction;
      react("dislike", () => {
        const restoreCard = onDismiss && state.user?.personalised ? onDismiss() : null;
        toast(state.user?.personalised ? "Hidden from personalised suggestions." : "Preference saved for personalised suggestions.", "ok", {
          label: "Undo", run: async () => {
            if (previousReaction !== "dislike") await sendFeedback(a, previousReaction === "like" ? "like" : "undislike");
            likeInput.checked = a.state.reaction === "like";
            if (restoreCard) restoreCard();
            toast("Previous preference restored.");
          },
        });
      });
    });
    const done = showRate ? h("button", { type: "button", class: "icon-btn" + (st.rating ? " done" : "") }, st.rating ? `★ ${st.rating}` : "✓ Done it") : null;
    if (done) done.addEventListener("click", () => openRateDialog(a, (r) => { done.textContent = `★ ${r}`; done.classList.add("done"); }));
    return h("div", { class: "card-actions" }, like, save, h("span", { class: "spacer" }), nope, done);
  }

  function openRateDialog(a, onDone) {
    let chosen = (a.state && a.state.rating) || 0;
    const saveBtn = spaceButton("Save rating", async () => {
      if (!chosen) { toast("Choose 1 to 5 stars first"); return; }
      saveBtn.disabled = true;
      try {
        const res = await api("/api/ratings", { method: "POST", body: { activity_id: a.id, rating: chosen } });
        a.state = { ...a.state, rating: res.state.rating };
        a.stats = res.stats;
        close();
        toast("Rating saved.");
        if (onDone) onDone(res.state.rating);
      } catch (e) { showError(e); saveBtn.disabled = false; }
    });
    const close = openModal(h("div", {}, h("p", { class: "eyebrow" }, "Done it?"),
      h("h2", {}, h("span", { "aria-hidden": "true" }, a.emoji), a.title),
      h("p", { class: "muted" }, "How much did you enjoy it? Your rating contributes to aggregate scores and item-similarity estimates."),
      h("div", { style: { margin: "1rem 0 1.4rem", "--uv-star-size": "2.6rem" } }, starRating(chosen, (v) => { chosen = v; })),
      h("div", { class: "cta-center" }, saveBtn)), `Rate ${a.title}`);
  }

  /* ------------------------------------------------------------ explore */
  async function viewExplore() {
    const data = await api("/api/activities");
    const all = data.activities;
    const search = field("Search activities", "search", "off");
    const catSelect = h("select", { class: "select", "aria-label": "Category" }, h("option", { value: "all" }, "All categories"),
      Object.entries(state.meta.categories).map(([k, c]) => h("option", { value: k }, c.label)));
    const budgetSelect = h("select", { class: "select", "aria-label": "Budget" },
      h("option", { value: "" }, "Any budget"),
      BUDGET_LIMITS.map(value => h("option", { value }, value === 0 ? "Free" : `Up to ${cost(value)}`)));
    const sortSelect = h("select", { class: "select", "aria-label": "Sort by" }, h("option", { value: "rating" }, "Top rated"),
      h("option", { value: "short" }, "Shortest first"), h("option", { value: "cheap" }, "Cheapest first"), h("option", { value: "az" }, "A–Z"));
    function flagFilter(label, key, value) {
      const control = uvSwitch(false, draw, label);
      const input = control.querySelector("input");
      input.id = `explore-${key}`;
      const row = h("div", { class: "toggle-row" }, h("label", { for: input.id }, label), control);
      return { row, input, matches: activity => !input.checked || activity[key] === value };
    }
    const flags = [
      flagFilter("Step-free", "accessible", true),
      flagFilter("Screen-free", "screen", false),
      flagFilter("Low-carbon", "eco", true),
    ];
    const filters = h("div", { class: "explore-flags", role: "group", "aria-labelledby": "explore-match" },
      h("span", { id: "explore-match", class: "field-label" }, "Match all selected"),
      flags.map(flag => flag.row),
      h("small", { class: "muted" }, "Prices, step-free access and low-carbon labels are estimates. Check access with the venue before travelling."));
    const grid = h("div", { class: "mini-cards" });
    const count = h("p", { class: "count-note", "aria-live": "polite" });
    const empty = h("div", { class: "glass panel empty", hidden: true },
      h("h3", {}, "No matching activities"),
      h("p", { class: "muted" }, "Try changing your search or removing a filter."),
      h("button", { type: "button", class: "btn-plain", onclick: () => {
        search.input.value = "";
        catSelect.value = "all";
        budgetSelect.value = "";
        flags.forEach(flag => { flag.input.checked = false; });
        draw();
        search.input.focus();
      } }, "Clear filters"));

    function draw() {
      const q = search.input.value.trim().toLowerCase();
      const category = catSelect.value;
      const maxCost = budgetSelect.value === "" ? Infinity : Number(budgetSelect.value);
      const items = all.filter((a) => a.cost_cny <= maxCost && (category === "all" || a.category === category) &&
        flags.every(flag => flag.matches(a)) &&
        (!q || a.title.toLowerCase().includes(q) || a.description.toLowerCase().includes(q) || a.tags.some((t) => t.includes(q))));
      const by = {
        rating: (x, y) => (y.stats.average || 0) - (x.stats.average || 0),
        short: (x, y) => x.duration_min - y.duration_min,
        cheap: (x, y) => x.cost_cny - y.cost_cny,
        az: (x, y) => x.title.localeCompare(y.title),
      };
      items.sort(by[sortSelect.value]);
      count.textContent = `${items.length} of ${all.length} activities`;
      empty.hidden = items.length > 0;
      grid.replaceChildren(...items.map((a) => {
        const c = cat(a.category);
        return h("button", { type: "button", class: "mini-card", "data-activity-id": a.id, style: { "--cat": c.colour }, onclick: () => openActivity(a, () => {
          draw();
          grid.querySelector(`[data-activity-id="${a.id}"]`)?.focus({ preventScroll: true });
        }) },
          h("div", { class: "emoji-bubble", "aria-hidden": "true" }, a.emoji),
          h("div", {}, h("div", { class: "t" }, a.title), h("div", { class: "s" }, `${c.label} · ${duration(a.duration_min)} · ${cost(a.cost_cny)}`)),
          h("span", { class: "badge" }, a.state.saved ? "🔖" : "", a.stats.average ? ` ★${a.stats.average.toFixed(1)}` : ""));
      }));
    }
    search.input.addEventListener("input", draw);
    [catSelect, budgetSelect, sortSelect].forEach(select => select.addEventListener("change", draw));
    draw();
    return h("div", {}, h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Catalogue"),
      h("h2", {}, `Explore all ${all.length} activities`))),
      h("div", { class: "glass explore-tools" }, search.wrap, catSelect, budgetSelect, sortSelect, filters), count, empty, grid);
  }

  function openActivity(a, onChange) {
    const c = cat(a.category);
    const aggregate = h("div", { class: "row" });
    function updateAggregate() {
      aggregate.replaceChildren(h("span", { class: "field-label" }, "Aggregate rating (includes simulated ratings)"),
        a.stats.ratings ? starRating(a.stats.average, null, true) : "No ratings yet");
      if (a.stats.ratings) aggregate.append(h("span", { class: "faint" }, `${a.stats.average.toFixed(1)} from ${a.stats.ratings} ratings`));
    }
    const myRating = starRating(a.state.rating || 0, (v) =>
      runAction([...myRating.querySelectorAll("input")], async () => {
        const res = await api("/api/ratings", { method: "POST", body: { activity_id: a.id, rating: v } });
        a.state = { ...a.state, rating: res.state.rating };
        a.stats = res.stats;
        updateAggregate();
        toast(`Rated ${v}★ — thanks!`);
      }, (e) => {
        myRating.querySelectorAll("input").forEach((input) => { input.checked = Number(input.value) === a.state.rating; });
        showError(e);
      }));
    updateAggregate();
    const info = [["When", a.times.join(", ")], ["Seasons", a.seasons.length === 4 ? "all year" : a.seasons.join(", ")],
      ["Good with", a.social.join(", ")], ["Where", a.location], ["Avoid when", a.avoid_weather.join(", ") || "—"]];
    openModal(h("div", { style: { "--cat": c.colour } },
      h("p", { class: "eyebrow" }, c.label),
      h("h2", {}, h("span", { class: "emoji-bubble", style: { width: "46px", height: "46px", fontSize: "1.5rem" }, "aria-hidden": "true" }, a.emoji), a.title),
      h("p", { class: "muted" }, a.description), metaChips(a),
      h("div", { class: "chips", style: { margin: "0.9rem 0" } }, a.tags.map((t) => h("span", { class: "chip", style: { cursor: "default" } }, `#${t}`))),
      h("table", { class: "data" }, h("tbody", {}, info.map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v))))),
      h("hr", { class: "divider" }),
      aggregate,
      h("div", { class: "row", style: { marginTop: "0.8rem" } }, h("span", { class: "field-label", style: { margin: 0 } }, "Your rating"), myRating),
      h("div", { style: { marginTop: "1rem" } }, cardActions(a, null, false))), a.title, onChange);
  }

  /* ------------------------------------------------------------ profile */
  async function viewProfile() {
    const page = h("div", {});
    let latestLoad = 0;
    async function load() {
      const request = ++latestLoad;
      try {
        const p = await api("/api/profile");
        if (request === latestLoad) page.replaceChildren(render(p));
      } catch (e) {
        if (request === latestLoad) throw e;
      }
    }

    function render(p) {
      const change = (event, mutation, message) => runAction(event.currentTarget, async () => {
        await mutation();
        if (message) toast(message);
        // The write was acknowledged. If this separate read fails, only repeat the read.
        try { await load(); }
        catch (e) {
          if (e.status !== 401 && page.isConnected) {
            page.replaceChildren(recoveryPanel("Your change was saved", "Your profile could not be refreshed. " + e.message, load));
          }
        }
      });
      const tagPills = p.tags.map((t) => h("span", { class: "tag-pill" }, `#${t.tag}`, h("span", { class: "src" }, t.source),
        h("button", { type: "button", "aria-label": `Delete tag ${t.tag}`, onclick: (event) =>
          change(event, () => api(`/api/profile/tags/${encodeURIComponent(t.tag)}`, { method: "DELETE" }),
            `Removed #${t.tag}. Feedback will not add it back automatically.`) }, "✕"),
        h("span", { class: "w", style: { width: `${Math.round(t.weight * 100)}%` } })));
      const active = new Set(p.tags.map((t) => t.tag));
      const addSelect = h("select", { class: "select", "aria-label": "Add an interest tag" }, h("option", { value: "" }, "Add a tag…"),
        state.meta.tag_groups.map((g) => h("optgroup", { label: g.name }, g.tags.filter((t) => !active.has(t)).map((t) => h("option", { value: t }, `#${t}`)))));
      addSelect.addEventListener("change", (event) => {
        const tag = addSelect.value;
        if (!tag) return;
        addSelect.value = "";
        change(event, () => api("/api/profile/tags", { method: "PUT", body: { tag, weight: 0.8 } }), `Added #${tag}`);
      });

      const personalSwitch = uvSwitch(p.user.personalised, (on, input) => runAction(input, async () => {
        const data = await api("/api/profile/settings", { method: "PUT", body: { personalised: on } });
        if (state.user?.username === data.user.username) state.user = data.user;
        toast(on ? "Personalised recommendations are on." : "Personalisation is off. FreeHour now ignores your profile when recommending.");
      }, (e) => { input.checked = !on; showError(e); }), "Personalised recommendations");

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
            h("button", { type: "button", class: "btn-plain", onclick: (event) =>
              runAction(event.currentTarget, () => downloadProfile(p.user.username)) }, "⬇ Download my data (JSON)"),
            !p.user.demo && h("button", { type: "button", class: "btn-plain danger", onclick: () => confirmDelete() }, "🗑 Delete my account and all data")),
          h("p", { class: "faint", style: { marginTop: "0.8rem" } }, p.user.demo ? "The demo account is shared. Its preferences and history are visible to other demo users. Create a personal account to keep your own profile." : "Deleting removes your account, tags, ratings and reactions immediately and permanently.")));

      const right = h("div", { class: "stack" },
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Your interest tags"),
          h("p", { class: "faint" }, "The bar under each tag shows its weight. “quiz” tags came from setup, “feedback” tags were learnt from your likes and ratings, “manual” ones you added."),
          p.tags.length ? h("div", { class: "tag-editor" }, tagPills) : h("p", { class: "faint" }, "No tags yet."),
          h("div", { class: "row", style: { marginTop: "1rem" } }, addSelect),
          p.removed_tags.length ? h("p", { class: "faint", style: { marginTop: "0.8rem" } }, "Removed (never re-added automatically): ",
            p.removed_tags.map((t) => h("button", { type: "button", class: "why-toggle", style: { marginRight: "0.5rem" }, onclick: (event) =>
              change(event, () => api("/api/profile/tags", { method: "PUT", body: { tag: t, weight: 0.6 } })) }, `#${t} ↺`))) : null),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Saved for later"),
          list(p.saved, (a) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, a.emoji), h("span", { class: "grow" }, a.title),
            h("button", { type: "button", class: "icon-btn", onclick: (event) => change(event, () => sendFeedback(a, "unsave")) }, "Remove")), "Nothing saved yet — tap the bookmark on any card.")),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Liked activities"),
          list(p.liked, (a) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, a.emoji), h("span", { class: "grow" }, a.title),
            h("button", { type: "button", class: "icon-btn", "aria-label": `Remove like for ${a.title}`, onclick: (event) =>
              change(event, () => sendFeedback(a, "unlike")) }, "Unlike")), "No liked activities yet.")),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Your ratings"),
          list(p.rated, (r) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, r.activity.emoji), h("span", { class: "grow" }, r.activity.title),
            starRating(r.rating, null, true),
            h("button", { type: "button", class: "icon-btn", "aria-label": `Remove rating for ${r.activity.title}`, onclick: (event) =>
              change(event, () => api(`/api/ratings/${r.activity.id}`, { method: "DELETE" })) }, "✕")), "No ratings yet.")),
        h("section", { class: "glass panel" }, h("p", { class: "eyebrow" }, "Marked “not for me”"),
          list(p.disliked, (a) => h("div", { class: "list-item" }, h("span", { "aria-hidden": "true" }, a.emoji), h("span", { class: "grow" }, a.title),
            h("button", { type: "button", class: "icon-btn", onclick: (event) => change(event, () => sendFeedback(a, "undislike")) }, "Undo")), "Nothing hidden.")));
      return h("div", {}, h("div", { class: "page-head" }, h("div", {}, h("p", { class: "eyebrow" }, "Profile"), h("h2", {}, "You are in control"))),
        h("div", { class: "profile-grid" }, left, right));
    }

    async function downloadProfile(username) {
      const payload = await api("/api/profile/export");
      if (!payload.account || typeof payload.account.username !== "string") throw new Error("The profile download was incomplete. Please try again.");
      if (payload.account.username !== username) { location.reload(); return; }
      const file = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(file);
      const link = h("a", { href: url, download: `freehour-${username}.json` });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function confirmDelete() {
      const input = h("input", { type: "text", class: "select", "aria-label": "Type DELETE to confirm", placeholder: "Type DELETE", style: { width: "100%" } });
      const btn = h("button", { type: "button", class: "btn-plain danger", onclick: (event) => runAction(event.currentTarget, async () => {
        if (input.value !== "DELETE") { toast("Type DELETE in capitals to confirm", "error"); return; }
        await api("/api/profile", { method: "DELETE", body: { confirm: "DELETE" }, confirm: "deleted" });
        close();
        clearAccount();
        announceAccount();
        toast("Your account and all its data have been deleted.");
        go("/login");
      }) }, "Delete everything permanently");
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
        h("p", {}, "FreeHour filters activities for your situation, then ranks the remaining choices. When personalisation is on, the confidence-weighted hybrid combines content and collaborative evidence separately for each activity."),
        h("div", { class: "steps" },
          step("Filter by situation", "Activities that do not fit your time, budget, weather, season, company or accessibility needs are removed first. Safety and money rules are never relaxed."),
          step("Your interests", "Content-based filtering compares the tags and descriptions of each activity (TF-IDF vectors) with your interest tags, ratings and preferences."),
          step("Related activities", "The model checks which activities you have rated or reacted to are among this candidate’s neighbours. A neighbour supports the collaborative signal when its similarity is at least 0.15. Coverage is the fraction of your feedback activities that qualify."),
          step("Confidence-weighted hybrid", "For each candidate, the collaborative share is 0.30 × n/(n + 8) × mean similarity of supporting neighbours × coverage. Here n counts distinct activities you have rated or reacted to. Adding feedback about unrelated activities can lower this share by reducing coverage. With no usable prediction, the content signal carries the personalised blend."),
          step("Rank and diversify", "Popularity supplies 10% of relevance. As you give feedback, it favours activities often enjoyed alongside your interests. Context fit and diversity then shape the list. With personalisation off, the ranking uses aggregate popularity and your selected situation."),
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
          h("li", {}, "Only use the shared demo account for demonstration data. Anyone who opens the demo can see or change that profile."))),
      h("section", { class: "glass panel" }, h("h3", {}, "About the aggregate ratings"),
        h("p", { class: "muted" }, "To develop and test collaborative filtering, FreeHour is seeded with 300 simulated student profiles generated from nine personas (for example “Outdoor Explorer” or “Culture Seeker”). Simulated users cannot sign in and are reported as simulated in our evaluation. Ratings submitted through registered and demo accounts are included in the aggregate. Insights reports these accounts separately.")),
      h("section", { class: "glass panel" }, h("h3", {}, "Credits"),
        h("ul", { class: "credits" },
          h("li", {}, "Interface components adapted from Uiverse.io (MIT License): Space button by thierry, Learn-more button by cssbuttons.io, heart by Catraco, bookmark by Galahad, star rating by SelfMadeSystem, glass radio by chandu.exe, switch by satyam, word loader by kotsu, input by liyaxu123, orb by Andrew Manzyk."),
          h("li", {}, "Optional online background videos are streamed from the MotionSites CDN after you select a video scene. The default particle scene is local."),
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
      keys.forEach((k) => { best[k] = Math.max(...ev.algorithms.map((r) => r[k]).filter(Number.isFinite)); });
      sections.push(h("section", { class: "glass panel" }, h("h3", {}, "Offline evaluation (held-out ratings)"),
        h("p", { class: "faint" }, ev.note),
        ev.protocol?.version >= 4 ? h("p", { class: "faint" }, "Hybrid (FreeHour) uses candidate-level confidence. Hybrid (global baseline) uses one collaborative weight for all candidates with predictions. Hybrid + diversity reorders the confidence-weighted results.") : null,
        h("p", { class: "faint" }, "The item-based CF baseline uses a popularity estimate when an item has no suitable rated neighbours."),
        h("div", { class: "table-wrap" }, h("table", { class: "data" },
          h("thead", {}, h("tr", {}, h("th", {}, "Algorithm"), keys.map((k) => h("th", {}, k)))),
          h("tbody", {}, ev.algorithms.map((r) => h("tr", { class: r.name.startsWith("Hybrid") ? "best" : null }, h("td", {}, r.name),
            keys.map((k) => h("td", { class: "num" }, Number.isFinite(r[k])
              ? (r[k] === best[k] ? "★ " : "") + r[k].toFixed(3) : "N/A")))))))));
    } else {
      const reason = d.evaluation_status === "unavailable"
        ? "The saved evaluation could not be read. Restore the results folder or run “python -m evaluation.evaluate” again."
        : "No evaluation results yet. Run “python -m evaluation.evaluate” to generate them.";
      sections.push(h("section", { class: "glass panel" }, h("p", { class: "muted" }, reason)));
    }
    if (d.charts.length) {
      const captions = { "algorithms.png": "Accuracy and beyond-accuracy metrics by algorithm", "cold_start.png": "Cold start: precision as users rate more",
        "diversity_tradeoff.png": "Diversity versus accuracy for the “surprise me” slider", "dataset.png": "Dataset overview", "ratings.png": "Rating distribution" };
      sections.push(h("section", { class: "charts" }, d.charts.map((name) => h("figure", {},
        h("img", { src: `${d.chart_base || "/insights/"}${name}`, alt: captions[name] || name, loading: "lazy" }), h("figcaption", {}, captions[name] || name)))));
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
    // A slow route must never replace a newer route, even when the older request fails.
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
      if (token > 1) app.focus({ preventScroll: true });
    } catch (e) {
      clearTimeout(slow);
      if (token !== routeToken || e.status === 401) return;
      app.replaceChildren(recoveryPanel("Could not load this page", e.message, router));
      app.focus({ preventScroll: true });
    }
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  }
  let routeToken = 0;

  /* Pointer highlights and the sticky bar share the existing page styles. */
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
    app.setAttribute("aria-busy", "true");
    app.replaceChildren(wordsLoader("loading", ["FreeHour", "activities", "your settings"]));
    try {
      const meta = await api("/api/meta");
      if (!Array.isArray(meta.tag_groups) || !Array.isArray(meta.quick_rate) || !meta.categories ||
          typeof meta.version !== "string" || !meta.defaults?.time_of_day || (meta.user !== null && !Number.isInteger(meta.user?.id))) {
        throw new Error("FreeHour returned incomplete startup information. Please try again.");
      }
      state.meta = meta;
      state.user = meta.user;
      document.getElementById("app-version").textContent = "v" + meta.version;
    } catch (e) {
      app.replaceChildren(recoveryPanel("FreeHour could not start", e.message, boot));
      app.focus({ preventScroll: true });
      return;
    } finally {
      app.setAttribute("aria-busy", "false");
    }
    // Older releases shared this key between every account on the browser.
    try { localStorage.removeItem("freehour.context"); } catch (e) { /* Storage can be disabled. */ }
    window.addEventListener("hashchange", router);
    await router();
  }

  motion();
  boot();
})();
