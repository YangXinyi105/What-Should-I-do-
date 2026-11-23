/* The local particle scene is the default. An explicitly selected online
 * scene streams a video from MotionSites. A still frame respects reduced motion.
 */
(function () {
  const CDN = "https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/";
  const SCENES = [
    { id: "lake", name: "Misty lake", file: "hf_20261029_082855_33e4e0ed-977a-4046-8463-3e4e2a1d12ce.mp4" },
    { id: "earth", name: "Earth at night", file: "hf_20260613_180732_a54afbf6-b30d-470e-861f-669871f09f67.mp4" },
    { id: "tree", name: "Lone tree", file: "hf_20261029_084140_0b1278a9-189f-4d9e-9a36-00f6a21e4788.mp4" },
    { id: "dreamer", name: "Dreamer (starry hill)", file: "hf_20261029_083447_375fd638-d6d5-4805-a983-2597d19927c5.mp4" },
    { id: "meadow", name: "Flower hill", file: "hf_20261029_081741_aaca74ff-1aeb-473f-9b47-87ff3d9ca170.mp4" },
    { id: "clouds", name: "Above the clouds", file: "hf_20261029_081741_7bb1aae0-3619-4e82-9e97-ff05925508fe.mp4" },
    { id: "particles", name: "Particles only (offline)", file: null },
  ];
  const KEY = "freehour.scene";
  const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
  const saveData = navigator.connection && navigator.connection.saveData;
  const video = document.getElementById("scene-video");
  const select = document.getElementById("scene-select");

  function stored() {
    try { return localStorage.getItem(KEY); } catch (e) { return null; }
  }
  function remember(id) {
    try { localStorage.setItem(KEY, id); } catch (e) { /* private mode: ignore */ }
  }

  let sceneTimeout;
  function play(id) {
    clearTimeout(sceneTimeout);
    video.oncanplay = null;
    video.onerror = null;
    video.pause();
    video.classList.remove("ready");
    const scene = SCENES.find((s) => s.id === id);
    if (!scene?.file || motionPreference.matches || saveData) {
      video.removeAttribute("src");
      video.load();
      return;
    }
    const stop = () => {
      clearTimeout(sceneTimeout);
      video.oncanplay = null;
      video.onerror = null;
      video.classList.remove("ready");
      video.removeAttribute("src");
      video.load();
    };
    video.oncanplay = () => {
      clearTimeout(sceneTimeout);
      video.classList.add("ready");
    };
    video.onerror = stop;
    video.src = CDN + scene.file;
    sceneTimeout = setTimeout(stop, 12000);
    video.play().catch((error) => {
      // Changing the selection also interrupts play(); leave the next scene alone.
      if (error.name !== "AbortError" && video.onerror === stop) stop();
    });
  }

  for (const s of SCENES) {
    const opt = document.createElement("option");
    opt.value = s.id;
    opt.textContent = s.file ? s.name + " (online video)" : s.name;
    select.appendChild(opt);
  }
  const saved = stored();
  const initial = SCENES.some((s) => s.id === saved) ? saved : "particles";
  select.value = initial;
  select.addEventListener("change", () => { remember(select.value); play(select.value); });
  play(initial);

  /* ---------------- particle field ---------------- */
  const canvas = document.getElementById("scene-particles");
  const ctx = canvas.getContext("2d");
  // teal light, warm amber and gold bokeh, a little white and sky blue (weights sum to 1)
  const PALETTE = [["95,227,204", 0.3], ["244,173,90", 0.28], ["255,210,122", 0.2], ["255,255,255", 0.12], ["124,201,242", 0.1]];
  const SPRITE = 64;
  const sprites = PALETTE.map(([rgb]) => {
    const c = document.createElement("canvas");
    c.width = c.height = SPRITE;
    const g = c.getContext("2d");
    const grad = g.createRadialGradient(SPRITE / 2, SPRITE / 2, 0, SPRITE / 2, SPRITE / 2, SPRITE / 2);
    grad.addColorStop(0, `rgba(${rgb},1)`);
    grad.addColorStop(0.25, `rgba(${rgb},0.55)`);
    grad.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = grad;
    g.fillRect(0, 0, SPRITE, SPRITE);
    return c;
  });
  let particles = [];
  let w = 0, h = 0, dpr = 1, last = 0, running = false;
  const pointer = { x: 0.5, y: 0.5 }, eased = { x: 0.5, y: 0.5 };

  function pickSprite() {
    let r = Math.random();
    for (let i = 0; i < PALETTE.length; i++) { r -= PALETTE[i][1]; if (r <= 0) return i; }
    return 0;
  }

  function spawn(anywhere) {
    const depth = Math.random();                       // 0 = far, 1 = near
    return {
      x: Math.random() * w,
      y: anywhere ? Math.random() * h : h + 24,
      r: 0.7 + depth * 2.4,
      vy: 6 + depth * 20,                              // pixels per second
      vx: (Math.random() - 0.5) * 8,
      depth,
      s: pickSprite(),
      a: 0.22 + Math.random() * 0.5,
      t: Math.random() * Math.PI * 2,
      f: 0.4 + Math.random() * 0.8,                    // twinkle frequency
    };
  }

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = canvas.clientWidth;
    h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const count = Math.round(Math.min(150, (w * h) / 12500));
    particles = Array.from({ length: count }, () => spawn(true));
  }

  function draw(dt) {
    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = "lighter";
    eased.x += (pointer.x - eased.x) * Math.min(1, dt * 2.5);   // slow, eased parallax
    eased.y += (pointer.y - eased.y) * Math.min(1, dt * 2.5);
    const px = (eased.x - 0.5) * 28, py = (eased.y - 0.5) * 18;
    for (const p of particles) {
      p.t += dt * p.f;
      p.y -= p.vy * dt;
      p.x += (p.vx + Math.sin(p.t) * 6) * dt;
      if (p.y < -24) Object.assign(p, spawn(false));
      const size = p.r * 8;
      const x = p.x + px * p.depth - size / 2, y = p.y + py * p.depth - size / 2;
      ctx.globalAlpha = p.a * (0.65 + 0.35 * Math.sin(p.t * 2));
      ctx.drawImage(sprites[p.s], x, y, size, size);
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
  }

  function frame(now) {
    if (!running) return;
    const dt = Math.min(0.05, last ? (now - last) / 1000 : 0.016);   // clamp after tab switches
    last = now;
    draw(dt);
    requestAnimationFrame(frame);
  }

  function start() {
    if (running || motionPreference.matches || document.hidden) return;
    running = true;
    last = 0;
    requestAnimationFrame(frame);
  }

  window.addEventListener("resize", () => { resize(); if (motionPreference.matches) draw(0); });
  window.addEventListener("pointermove", (e) => { pointer.x = e.clientX / w; pointer.y = e.clientY / h; }, { passive: true });
  document.addEventListener("visibilitychange", () => { if (document.hidden) running = false; else start(); });
  motionPreference.addEventListener("change", () => {
    play(select.value);
    if (motionPreference.matches) { running = false; draw(0); }
    else start();
  });
  resize();
  draw(0);                                             // reduced motion: one still frame
  start();
})();
