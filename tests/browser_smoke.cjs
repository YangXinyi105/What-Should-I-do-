// Run against a disposable FreeHour instance. Each browser gets its own cookies and account.
const test = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { readFile } = require("node:fs/promises");
const { chromium, webkit } = require("playwright");

const base = process.env.FREEHOUR_BASE_URL;
if (!base || !["127.0.0.1", "localhost", "[::1]"].includes(new URL(base).hostname)) {
  throw new Error("Set FREEHOUR_BASE_URL to a disposable local FreeHour server.");
}
const headers = { "X-FreeHour": "1" };
const configurations = [
  { name: "Chromium desktop", engine: chromium, viewport: { width: 1440, height: 900 } },
  { name: "WebKit mobile viewport", engine: webkit, viewport: { width: 390, height: 844 } },
];

for (const { name, engine, viewport } of configurations) {
  test(name, { timeout: 90000 }, async () => {
    const browser = await engine.launch();
    try {
      const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
      // This exercises server-side account binding even where other tabs cannot send broadcasts.
      await context.addInitScript(() => { window.BroadcastChannel = undefined; });
      const page = await context.newPage();
      page.setDefaultTimeout(8000);
      const errors = [], external = [];
      const origin = new URL(base).origin;
      page.on("pageerror", error => errors.push(error.message));
      page.on("request", request => {
        if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== origin) external.push(request.url());
      });
      const button = (name) => page.getByRole("button", { name, exact: true });
      const heading = (name) => page.getByRole("heading", { name, exact: true });
      const link = (name) => page.getByRole("link", { name, exact: true });
      const user = "qa_" + randomUUID().slice(0, 8);
      const password = "test-only-password";
      const profile = async () => (await context.request.get(base + "/api/profile")).json();

      await page.route("**/api/meta", route => route.abort(), { times: 1 });
      await page.goto(base);
      await heading("FreeHour could not start").waitFor();
      await page.route("**/api/meta", route => route.fulfill({ json: {} }), { times: 1 });
      await button("Try again").click();
      await page.getByRole("alert").filter({ hasText: /unexpected response/ }).waitFor();
      await button("Try again").click();
      await heading("Find your next free hour").waitFor();
      assert.match(await page.title(), /FreeHour/);

      await page.getByText("Create account", { exact: true }).click();
      await page.getByLabel("Username", { exact: true }).fill(user);
      await page.getByLabel("Password", { exact: true }).fill(password);
      await button("Create account").click();
      if (engine === chromium) {
        await button("Yes, personalise").click();
        await heading("What do you enjoy?").waitFor();
        await button("Continue").click();
        await heading("A little about your style").waitFor();
        await button("Continue").click();
        await button("Show me ideas").click();
        await button("Find something to do").waitFor();
        assert.deepEqual((await profile()).tags, []);
      } else {
        await button("No thanks").click();
      }
      await button("Find something to do").click();
      await page.locator(".rec-card").first().waitFor();
      const coldCard = page.locator(".rec-card").first();
      await coldCard.getByRole("button", { name: "Why this? ▾" }).click();
      if (engine === chromium) {
        await coldCard.getByText("Collaborative share of the personalised blend: 0%", { exact: true }).waitFor();
        await coldCard.getByText(/There is no activity feedback yet/).waitFor();
      } else {
        const panel = coldCard.locator(".why-panel");
        assert.deepEqual(await panel.locator(".bar-row span:first-child").allTextContents(), ["Aggregate popularity", "Fits right now"]);
        assert.equal(await panel.locator(".confidence-details").count(), 0);
      }
      const batches = [];
      page.on("request", request => {
        if (new URL(request.url()).pathname === "/api/recommendations") batches.push(request.postDataJSON());
      });
      await page.route("**/api/recommendations", route => route.fulfill({ status: 503, json: { error: "Temporary outage" } }), { times: 1 });
      await button("Show more ideas").click();
      await heading("Could not load recommendations").waitFor();
      await page.getByRole("radiogroup", { name: "Budget", exact: true }).getByText("Free", { exact: true }).click();
      await button("Try again").click();
      await page.locator(".rec-card").first().waitFor();
      assert.deepEqual(batches[0], batches[1]);
      assert.ok(batches[1].exclude.length > 0);

      await link("Explore").click();
      await page.getByRole("heading", { name: /^Explore all \d+ activities$/ }).waitFor();
      const cards = page.locator(".mini-card");
      const budget = page.getByRole("combobox", { name: "Budget", exact: true });
      const category = page.getByRole("combobox", { name: "Category", exact: true });
      const sort = page.getByRole("combobox", { name: "Sort by", exact: true });
      const search = page.getByRole("searchbox", { name: "Search activities", exact: true });
      const { activities } = await (await context.request.get(base + "/api/activities")).json();
      const cardIds = () => cards.evaluateAll(items => items.map(item => Number(item.dataset.activityId)));
      const checkMatches = async (matches) => {
        assert.deepEqual(new Set(await cardIds()), new Set(matches.map(a => a.id)));
        assert.equal(await page.locator(".count-note").textContent(), `${matches.length} of ${activities.length} activities`);
      };
      for (const limit of [0, 50, 150]) {
        await budget.selectOption(String(limit));
        await checkMatches(activities.filter(a => a.cost_cny <= limit));
      }
      await budget.selectOption("");
      const flags = [
        ["Step-free", a => a.accessible === true],
        ["Screen-free", a => a.screen === false],
        ["Low-carbon", a => a.eco === true],
      ];
      const toggle = name => page.getByRole("switch", { name, exact: true });
      for (const [label, matches] of flags) {
        await toggle(label).press("Space");
        await checkMatches(activities.filter(matches));
        await page.getByText(label, { exact: true }).click();
        await checkMatches(activities);
      }
      await budget.selectOption("0");
      await category.selectOption("outdoors");
      await sort.selectOption("short");
      await search.fill("lake");
      const filtered = activities.filter(a => a.category === "outdoors" && a.cost_cny === 0 &&
        (a.title.toLowerCase().includes("lake") || a.description.toLowerCase().includes("lake") || a.tags.some(t => t.includes("lake"))))
        .sort((a, b) => a.duration_min - b.duration_min);
      assert.ok(filtered.length > 1);
      assert.deepEqual(await cardIds(), filtered.map(a => a.id));

      await search.fill("");
      await category.selectOption("all");
      await budget.selectOption("");
      for (const [label] of flags) await toggle(label).press("Space");
      const combined = activities.filter(a => a.accessible && a.screen === false && a.eco);
      await checkMatches(combined);
      await budget.selectOption("0");
      await checkMatches(combined.filter(a => a.cost_cny === 0));
      await budget.selectOption("50");
      await category.selectOption("outdoors");
      await search.fill("lake");
      const lake = combined.filter(a => a.category === "outdoors" && a.cost_cny <= 50 &&
        [a.title, a.description, ...a.tags].some(s => s.toLowerCase().includes("lake")));
      assert.ok(lake.length > 1);
      assert.deepEqual(await cardIds(), lake.sort((a, b) => a.duration_min - b.duration_min).map(a => a.id));
      await search.fill("no-such-freehour-activity");
      await heading("No matching activities").waitFor();
      await checkMatches([]);
      await button("Clear filters").press("Enter");
      assert.equal(await search.inputValue(), "");
      assert.ok(await search.evaluate(input => input === document.activeElement));
      assert.equal(await category.inputValue(), "all");
      assert.equal(await budget.inputValue(), "");
      assert.equal(await sort.inputValue(), "short");
      for (const [label] of flags) assert.equal(await toggle(label).isChecked(), false);
      await checkMatches(activities);
      await sort.selectOption("rating");

      const first = cards.first();
      const activityName = await first.locator(".t").textContent();
      await first.click();
      const dialog = page.getByRole("dialog");
      await dialog.locator(".uv-heart").click();
      await dialog.getByText("Like saved.", { exact: true }).waitFor();
      await dialog.getByRole("radiogroup", { name: "Your rating" }).getByRole("radio", { name: "2 stars" }).focus();
      await page.keyboard.press("ArrowRight");
      await dialog.getByText("Rated 3★ — thanks!", { exact: true }).waitFor();
      await page.keyboard.press("Escape");
      await link("Profile").click();
      const unlike = button("Remove like for " + activityName);
      await unlike.waitFor();
      let mutations = 0;
      page.on("request", request => { if (new URL(request.url()).pathname === "/api/feedback") mutations++; });
      await page.route("**/api/profile", route => route.fulfill({ status: 503, json: { error: "Temporary outage" } }), { times: 1 });
      await unlike.click();
      await heading("Your change was saved").waitFor();
      await button("Try again").click();
      await heading("You are in control").waitFor();
      assert.equal(mutations, 1);
      assert.equal(await unlike.count(), 0);
      assert.equal((await profile()).liked.length, 0);

      const exporting = page.waitForEvent("download");
      await button("⬇ Download my data (JSON)").click();
      const download = await exporting;
      const payload = JSON.parse(await readFile(await download.path(), "utf8"));
      assert.equal(payload.account.username, user);
      assert.equal(payload.ratings[0].rating, 3);
      for (const reply of [{ contentType: "text/html", body: "<p>Gateway</p>" }, { json: { ok: false } }]) {
        await page.route("**/api/logout", route => route.fulfill(reply), { times: 1 });
        await button("Sign out").click();
        await page.getByText(/Sign-out could not be confirmed/).last().waitFor();
        assert.equal((await profile()).user.username, user);
        await heading("You are in control").waitFor();
      }

      // Another tab changes the cookie while this tab still displays the private account.
      const oldId = (await profile()).user.id;
      assert.equal((await context.request.post(base + "/api/demo", { headers })).status(), 200);
      let leakedDownload = false;
      page.on("download", () => { leakedDownload = true; });
      const rejected = page.waitForResponse(r => new URL(r.url()).pathname === "/api/profile/export");
      await button("⬇ Download my data (JSON)").click();
      const res = await rejected;
      assert.equal(res.status(), 409);
      assert.equal(res.request().headers()["x-freehour-account"], String(oldId));
      await page.getByText("Shared demo account", { exact: true }).waitFor();
      assert.equal(leakedDownload, false);

      // The server commits the deletion but the response is lost. Only a fresh read can resolve it.
      assert.equal((await context.request.post(base + "/api/login", { headers, data: { username: user, password } })).status(), 200);
      await page.reload();
      await button("🗑 Delete my account and all data").click();
      await page.getByLabel("Type DELETE to confirm").fill("DELETE");
      let deletes = 0;
      await page.route("**/api/profile", async route => {
        deletes++;
        const committed = await route.fetch();
        assert.equal(committed.status(), 200);
        await route.abort();
      }, { times: 1 });
      await button("Delete everything permanently").click();
      await page.getByText(/Reload to check the saved state/).waitFor();
      await page.reload();
      await heading("Find your next free hour").waitFor();
      assert.equal(deletes, 1);
      assert.equal((await context.request.get(base + "/api/me")).status(), 401);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      assert.deepEqual(external, []);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
}

test("a stalled startup can be retried and a late route failure cannot replace a newer page", async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.setDefaultTimeout(8000);
    await page.clock.install();
    let capture;
    const waiting = new Promise(resolve => { capture = resolve; });
    await page.route("**/api/meta", route => capture(route), { times: 1 });
    await page.goto(base);
    const request = await waiting;
    await page.clock.fastForward(13000);
    await page.getByRole("alert").filter({ hasText: /timed out/ }).waitFor();
    await request.abort();
    await page.getByRole("button", { name: "Try again" }).click();
    await page.getByRole("heading", { name: "Find your next free hour" }).waitFor();

    let hold;
    const pending = new Promise(resolve => { hold = resolve; });
    await page.route("**/api/insights", route => hold(route), { times: 1 });
    await page.getByRole("link", { name: "Insights", exact: true }).click();
    const oldRoute = await pending;
    await page.getByRole("link", { name: "How it works", exact: true }).click();
    const current = page.getByRole("heading", { name: "How FreeHour chooses for you" });
    await current.waitFor();
    await Promise.all([
      page.waitForEvent("requestfinished", req => new URL(req.url()).pathname === "/api/insights"),
      oldRoute.fulfill({ status: 503, json: { error: "Temporary outage" } }),
    ]);
    assert.ok(await current.isVisible());
    await page.getByRole("link", { name: "Insights", exact: true }).click();
    await page.getByRole("heading", { name: "Offline evaluation (held-out ratings)" }).waitFor();
    for (const method of ["Hybrid (FreeHour)", "Hybrid (global baseline)", "Hybrid + diversity"]) {
      await page.getByRole("cell", { name: method, exact: true }).waitFor();
    }
    await page.getByText(/uses candidate-level confidence/).waitFor();
    const images = page.locator("figure img");
    assert.equal(await images.count(), 4);
    for (const image of await images.all()) {
      const url = await image.getAttribute("src");
      const response = await page.request.get(new URL(url, base).href);
      assert.equal(response.status(), 200);
      assert.match(response.headers()["content-type"], /^image\/png/);
    }
  } finally {
    await browser.close();
  }
});


test("partial evaluation metrics render alongside live statistics", async () => {
  const browser = await chromium.launch({ channel: process.env.FREEHOUR_CHROMIUM_CHANNEL });
  try {
    const page = await browser.newPage();
    await page.route("**/api/insights", async route => {
      const response = await route.fetch();
      const data = await response.json();
      data.evaluation = { algorithms: [{ name: "Content", "precision@10": 0.25 }, { name: "CF", coverage: 0 }] };
      await route.fulfill({ json: data });
    });
    await page.goto(base + "/#/insights");
    await page.getByRole("heading", { name: "Data and evaluation" }).waitFor({ timeout: 5000 });
    assert.equal(await page.locator(".tile").filter({ has: page.getByText("Activities", { exact: true }) }).locator(".v").innerText(), "180");
    const cells = page.getByRole("row", { name: /^Content / }).getByRole("cell");
    assert.equal(await cells.nth(1).innerText(), "★ 0.250");
    assert.equal(await cells.nth(2).innerText(), "N/A");
    assert.equal(await page.getByRole("row", { name: /^CF / }).getByRole("cell").nth(5).innerText(), "★ 0.000");
  } finally {
    await browser.close();
  }
});

test("retrying a committed save after a lost response keeps one bookmark", async () => {
  const browser = await chromium.launch({ channel: process.env.FREEHOUR_CHROMIUM_CHANNEL });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.setDefaultTimeout(8000);
    const api = page.context().request;
    const account = { username: "qa_" + randomUUID().slice(0, 8), password: "test-only-password" };
    assert.equal((await api.post(base + "/api/register", { headers, data: account })).status(), 201);
    assert.equal((await api.post(base + "/api/onboarding", { headers, data: { consent: false } })).status(), 200);
    const savedIds = async () => (await (await api.get(base + "/api/profile")).json()).saved.map(a => a.id);
    assert.deepEqual(await savedIds(), []);
    await page.goto(base);
    await page.getByRole("button", { name: "Find something to do" }).click();
    const card = page.locator(".rec-card").first();
    const title = await card.locator("h3").innerText();
    const bookmark = card.locator(".uv-bookmark");
    let firstSave;
    await page.route("**/api/feedback", async route => {
      firstSave = route.request().postDataJSON();
      const committed = await route.fetch();
      assert.equal(committed.status(), 200);
      assert.equal((await committed.json()).state.saved, true);
      await route.abort();
    }, { times: 1 });
    await bookmark.click();
    await page.getByText(/Reload to check the saved state/).waitFor();
    assert.equal(firstSave.action, "save");
    assert.deepEqual(await savedIds(), [firstSave.activity_id]);
    const retried = page.waitForResponse(r => r.url().endsWith("/api/feedback"));
    await bookmark.click();
    const ack = await retried;
    assert.deepEqual(ack.request().postDataJSON(), firstSave);
    assert.equal((await ack.json()).state.saved, true);
    await page.getByRole("link", { name: "Profile", exact: true }).click();
    await page.reload();
    await page.getByRole("heading", { name: "You are in control" }).waitFor();
    assert.deepEqual(await savedIds(), [firstSave.activity_id]);
    assert.equal(await page.locator(".list-item").getByText(title, { exact: true }).count(), 1);
  } finally {
    await browser.close();
  }
});

test("a late sunny response cannot replace the rainy results or pagination history", async () => {
  const browser = await chromium.launch({ channel: process.env.FREEHOUR_CHROMIUM_CHANNEL });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.setDefaultTimeout(8000);
    await page.goto(base);
    await page.getByRole("button", { name: "Try the demo account" }).click();
    const weather = page.getByRole("radiogroup", { name: "Weather" });
    await weather.locator('label[title="Sunny"]').click();
    await page.evaluate(() => {
      const read = Response.prototype.json;
      Response.prototype.json = async function () {
        const data = await read.call(this);
        if (this.url.endsWith("/api/recommendations") && data.context?.weather === "sunny") {
          await new Promise(resolve => { window.releaseSunny = resolve; });
        }
        return data;
      };
    });
    const find = page.getByRole("button", { name: "Find something to do" });
    await find.click();
    await page.waitForFunction(() => typeof window.releaseSunny === "function");
    await weather.locator('label[title="Rainy"]').click();
    const rainyResponse = page.waitForResponse(r => r.url().endsWith("/api/recommendations"));
    await find.click();
    const rainy = await (await rainyResponse).json();
    assert.equal(rainy.context.weather, "rainy");
    assert.ok(rainy.items.length);
    await page.locator(".results-head").filter({ hasText: "rainy" }).waitFor();
    // Run assertions after the released response's promise handlers have finished.
    await page.evaluate(() => { window.releaseSunny(); return new Promise(resolve => setTimeout(resolve, 0)); });
    assert.match(await page.locator(".results-head").innerText(), /rainy/);
    assert.deepEqual(await page.locator(".rec-card h3").allTextContents(), rainy.items.map(i => i.activity.title));
    assert.equal(await page.locator(".discover section[aria-live]").getAttribute("aria-busy"), "false");
    const next = page.waitForRequest(r => r.url().endsWith("/api/recommendations"));
    await page.getByRole("button", { name: "Show more ideas" }).click();
    const batch = (await next).postDataJSON();
    assert.deepEqual(batch.context, rainy.context);
    assert.deepEqual(batch.exclude, rainy.items.map(i => i.activity.id));
  } finally {
    await browser.close();
  }
});

test("candidate explanations use the individual collaborative weights returned by the live model", async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.setDefaultTimeout(8000);
    await page.goto(base);
    await page.getByRole("button", { name: "Try the demo account" }).click();
    await page.getByRole("radiogroup", { name: "Time available" }).getByText("Day", { exact: true }).click();
    await page.getByRole("radiogroup", { name: "Time of day" }).locator('label[title="Afternoon"]').click();
    const find = page.getByRole("button", { name: "Find something to do" });
    const result = page.waitForResponse(r => new URL(r.url()).pathname === "/api/recommendations");
    await find.click();
    const { items } = await (await result).json();
    const sample = [items[0], items.find(item => Math.abs(item.components.cf_weight - items[0].components.cf_weight) > 0.0001)];
    assert.ok(sample[1], "The seeded demonstration should contain candidates with different support.");
    const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 2 });

    for (const item of sample) {
      const card = page.getByRole("article").filter({ has: page.getByRole("heading", { name: item.activity.title, exact: true }) });
      await card.getByRole("button", { name: "Why this? ▾" }).click();
      const c = item.components;
      const share = c.cf_weight > 0 && c.cf_weight < 0.0001 ? "<0.01%" : percent.format(c.cf_weight);
      await card.getByText("Collaborative share of the personalised blend: " + share, { exact: true }).waitFor();
      await card.getByText(`Supporting neighbours: ${c.valid_neighbours} of ${c.rated_items} activities you rated or reacted to.`, { exact: true }).waitFor();
      await card.getByText(`Coverage: ${percent.format(c.neighbour_coverage)}. Mean similarity: ${c.neighbour_strength.toFixed(3)} on a 0–1 scale.`, { exact: true }).waitFor();
      await card.getByText(`History factor n/(n + 8): ${c.data_confidence.toFixed(3)}.`, { exact: true }).waitFor();
    }

    // Cached clients can meet an older API during rollout. Keep its supplied base scores visible.
    await page.route("**/api/recommendations", async route => {
      const response = await route.fetch();
      const old = await response.json();
      for (const item of old.items) {
        const { content, collaborative, popularity, context } = item.components;
        item.components = { content, collaborative, popularity, context };
      }
      await route.fulfill({ response, json: old });
    }, { times: 1 });
    await find.click();
    const first = page.getByRole("article").first();
    await first.getByRole("button", { name: "Why this? ▾" }).click();
    await first.getByText("Item-based CF", { exact: true }).waitFor();
    assert.equal(await first.locator(".confidence-details").count(), 0);
    await page.getByRole("link", { name: "How it works", exact: true }).click();
    await page.getByRole("heading", { name: "Confidence-weighted hybrid", exact: true }).waitFor();
    await page.getByText(/0.30 × n\/\(n \+ 8\)/).waitFor();
  } finally {
    await browser.close();
  }
});
