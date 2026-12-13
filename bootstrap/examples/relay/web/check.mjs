// Run with fresh Relay data and a local Playwright install.
// RELAY_AVERY=... RELAY_SAM=... RELAY_ELLIS=... node check.mjs http://127.0.0.1:PORT
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const origin = process.argv[2];
assert.match(origin, /^https?:\/\/127\.0\.0\.1:\d+$/, "Expected a loopback Relay origin");
const { RELAY_AVERY, RELAY_SAM, RELAY_ELLIS, PLAYWRIGHT_MODULE, CHROMIUM } = process.env;
for (const key of [RELAY_AVERY, RELAY_SAM, RELAY_ELLIS])
  assert.ok(/^[a-f0-9]{32}$/.test(key), "Set RELAY_AVERY, RELAY_SAM and RELAY_ELLIS from the test server");
const { chromium } = PLAYWRIGHT_MODULE
  ? await import(PLAYWRIGHT_MODULE)
  : createRequire(import.meta.url)("playwright");
const browser = await chromium.launch({ executablePath: CHROMIUM || undefined });
const errors = [];

async function fits(page) {
  assert(await page.evaluate(() =>
    document.documentElement.scrollWidth <= innerWidth &&
    [...document.querySelectorAll("dialog[open], .lane, .card")].every(node =>
      node.scrollWidth <= node.clientWidth + 1)),
    "Unexpected horizontal scrolling at " + page.viewportSize().width + "px");
}

async function client(width) {
  const page = await browser.newPage({
    viewport: { width, height: width === 320 ? 568 : 844 },
    hasTouch: width < 760, isMobile: width < 760, serviceWorkers: "block",
  });
  page.setDefaultTimeout(8000);
  await page.addInitScript(() => {
    window.socketCount = 0;
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        super(...args);
        window.relaySocket = this;
        window.socketCount++;
      }
      send(data) {
        if (!window.pauseSubscription) return super.send(data);
        window.resumeSubscription = () => {
          window.pauseSubscription = false;
          delete window.resumeSubscription;
          super.send(data);
        };
      }
    };
  });
  page.on("websocket", ws => {
    if (ws.url() !== origin.replace(/^http/, "ws") + "/api/live") errors.push("Unexpected socket URL");
  });
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    if (new URL(route.request().url()).origin !== origin) {
      errors.push("Unexpected external request");
      return route.abort();
    }
    return route.continue();
  });
  await page.goto(origin);
  await fits(page);
  return page;
}

async function signIn(page, key) {
  await page.fill("#key", key);
  await page.press("#key", "Enter");
  await page.waitForSelector("#workspace");
  await fits(page);
}
function card(page, title) {
  return page.locator(".card").filter({ has: page.getByText(title, { exact: true }) });
}
async function save(page) {
  await page.click("#save");
  await page.waitForSelector("#detail", { state: "hidden" });
}
async function remove(page) {
  await page.click("#remove");
  await page.click("#confirm");
  await page.waitForSelector("#detail", { state: "hidden" });
}

// Paired with the native Crude window in deploy/check.py. The parent
// uses each line as a checkpoint before acting on the desktop or server.
async function pair() {
  const page = await client(390);
  await signIn(page, RELAY_SAM);
  await page.waitForSelector("#connection:not(.offline)");
  const gets = [];
  page.on("request", r => {
    if (r.url() === origin + "/api/board") gets.push(r.url());
  });
  console.log("connected");
  const moved = page.locator('.lane[data-lane="2"]').getByText("Draft launch announcement");
  await moved.tap();
  const post = async text => {
    await page.fill("#comment", text);
    await page.tap("#post");
    await page.getByText(text, { exact: true }).waitFor();
  };
  await post("Saw the desktop move");
  console.log("commented");
  await page.waitForSelector("#connection.offline", { timeout: 25000 });
  console.log("offline");
  await page.waitForSelector("#connection:not(.offline)", { timeout: 25000 });
  await page.getByText("Saw the desktop move", { exact: true }).waitFor();
  await post("Back after restart");
  await page.keyboard.press("Escape");
  console.log("recovered");
  await card(page, "Hi").waitFor();
  assert.deepEqual(gets, [], "Updates and recovery should use WSS");
  assert.deepEqual(errors, []);
  console.log("received");
}

async function clients() {
  const a = await client(1440);
  await a.fill("#key", "short");
  await a.click("#reveal");
  assert.equal(await a.getAttribute("#key", "type"), "text");
  await a.click("#reveal");
  await a.click("#connect");
  await a.waitForSelector("#loginError");
  await a.route("**/api/board", route => route.fulfill({ status: 401, json: {} }), { times: 1 });
  await a.fill("#key", RELAY_AVERY);
  await a.click("#connect");
  await a.getByText("Access key rejected", { exact: false }).waitFor();
  assert(await a.evaluate(() => sessionStorage.length === 0));
  await signIn(a, RELAY_AVERY);
  assert.equal(await a.textContent("#team"), "Studio board");
  assert.equal(await a.textContent("#me"), "Avery Chen");
  assert.equal(await a.locator(".card").count(), 6);
  await a.reload();
  await a.waitForSelector("#workspace");
  assert.equal(await a.textContent("#completed"), "2 of 6 completed");
  assert(await a.evaluate(() => document.fonts.check('15px "DM Sans"')));

  // Use the sign-in link on a second device. Set the fragment in an init
  // script so a failed navigation cannot put the key in a Playwright log.
  const b = await client(390);
  await b.addInitScript(key => {
    history.replaceState(null, "", "/#key=" + key);
  }, RELAY_SAM);
  await b.reload();
  await b.waitForSelector("#workspace");
  assert.equal(new URL(b.url()).hash.length, 0);
  assert.equal(await b.textContent("#me"), "Sam Rivera");
  await fits(b);

  const c = await client(320);
  await signIn(c, RELAY_ELLIS);
  assert.equal(await c.textContent("#team"), "Fieldwork board");
  assert.equal(await c.locator(".card").count(), 0);
  assert.deepEqual(await c.locator("#filter option").allTextContents(),
    ["All assignees", "Unassigned", "Ellis Park"]);
  await c.tap('.lane[data-lane="2"] .empty button');
  assert.equal(await c.inputValue("#lane"), "2");
  await c.fill("#title", "W".repeat(80));
  assert(await c.isEnabled("#save"));
  await c.fill("#title", "Field notes");
  await c.selectOption("#assignee", "3");
  await fits(c);
  await c.tap("#save");
  await card(c, "Field notes").waitFor();
  assert.equal(await c.textContent("#completed"), "1 of 1 completed");

  // Check UTF-8 limits, keyboard access, unsaved drafts and literal text.
  await a.keyboard.press("n");
  await a.fill("#title", "é".repeat(41));
  assert(await a.isDisabled("#save"));
  await a.fill("#title", "a\nb");
  assert(await a.isDisabled("#save"));
  const title = 'Plan <i>Orbit</i> & "Echo" 🌗';
  await a.fill("#title", title);
  await a.selectOption("#assignee", "2");
  await a.keyboard.press("Escape");
  await a.click("#continue");
  assert.equal(await a.inputValue("#title"), title);
  await a.press("#title", "Control+Enter");
  await card(a, title).waitFor();
  assert.equal(await a.locator(".card i").count(), 0);
  await card(b, title).waitFor();
  await b.fill("#search", "orbit");
  await b.selectOption("#filter", "1");
  assert.equal(await b.locator(".card").count(), 0);
  await fits(b);
  await b.selectOption("#filter", "2");
  assert.equal(await b.locator(".card").count(), 1);
  await b.tap("#reset");

  await card(a, title).dragTo(a.locator('.lane[data-lane="1"]'));
  await b.locator('.lane[data-lane="1"]').getByText(title, { exact: true }).waitFor();
  await card(a, title).click();
  await card(b, title).tap();
  await b.fill("#title", "Draft on mobile");
  await b.fill("#comment", "My reply");
  await b.waitForSelector("#connection:not(.offline)");
  const requests = [];
  for (const page of [a,b,c]) page.on("request", r => {
    if (r.url() === origin + "/api/board") requests.push(r.url());
  });
  await b.evaluate(() => {
    window.pauseSubscription = true;
    window.relaySocket.close();
  });
  await b.waitForSelector("#connection.offline");
  await a.fill("#comment", "🟢".repeat(61));
  assert(await a.isDisabled("#post"));
  await a.fill("#comment", "Ready for review?");
  await a.click("#post");
  await a.getByText("Ready for review?", { exact: true }).waitFor();
  await b.waitForFunction(() => !!window.resumeSubscription);
  assert.equal(await b.getByText("Ready for review?", { exact: true }).count(), 0);
  await b.evaluate(() => window.resumeSubscription());
  await b.getByText("Ready for review?", { exact: true }).waitFor();
  assert.equal(await b.textContent("#connection"), "Live");
  assert.equal(await b.evaluate(() => window.socketCount), 2);
  assert.deepEqual(requests, [], "Reconnection must use the initial pushed snapshot");
  assert.equal(await b.inputValue("#title"), "Draft on mobile");
  assert.equal(await b.inputValue("#comment"), "My reply");
  await b.tap("#post");
  await a.getByText("My reply", { exact: true }).waitFor();
  assert.deepEqual(await a.locator("#thread b").allTextContents(), ["Avery Chen", "Sam Rivera"]);

  // Hold one real PUT until a teammate's PUT has committed. Release the
  // stale write, require the actual 409, and inspect both versions.
  await a.fill("#title", "Desktop changes");
  await a.fill("#comment", "Still writing");
  let resume;
  const held = new Promise(resolve => { resume = resolve; });
  const arrived = a.waitForRequest(request => request.method() === "PUT");
  await a.route("**/api/cards", async route => {
    await held;
    await route.continue();
  }, { times: 1 });
  const response = a.waitForResponse(reply => reply.request().method() === "PUT");
  await a.click("#save");
  try {
    await arrived;
    await b.selectOption("#lane", "2");
    await save(b);
  } finally {
    resume();
  }
  assert.equal((await response).status(), 409);
  await a.waitForSelector("#conflict");
  assert.match(await a.textContent("#latest"), /Draft on mobile.*Done/);
  assert.equal(await a.inputValue("#title"), "Desktop changes");
  assert(await a.isDisabled("#save"));
  await a.click("#load");
  assert.equal(await a.inputValue("#title"), "Draft on mobile");
  assert.equal(await a.inputValue("#comment"), "Still writing");
  await a.fill("#comment", "");

  // A push detects a conflicting change even before the next save.
  await a.fill("#title", "Keep this draft");
  await card(b, "Draft on mobile").tap();
  await b.fill("#title", "Remote change");
  await save(b);
  await a.waitForSelector("#conflict");
  await a.click("#keep");
  assert.equal(await a.inputValue("#title"), "Keep this draft");
  await save(a);
  await card(b, "Keep this draft").tap();
  await b.fill("#title", "Rescued draft");
  await b.fill("#comment", "Keep this comment too");
  await card(a, "Keep this draft").click();
  await a.click("#remove");
  await a.click("#cancel");
  await remove(a);
  await b.waitForSelector("#conflict");
  assert(await b.isDisabled("#post"));
  await b.tap("#keep");
  assert.equal(await b.inputValue("#title"), "Rescued draft");
  await fits(b);
  await b.tap("#save");
  await b.waitForSelector("#remove");
  assert.equal(await b.inputValue("#comment"), "Keep this comment too");
  await b.tap("#post");
  await b.getByText("Keep this comment too", { exact: true }).waitFor();
  await card(a, "Rescued draft").waitFor();
  await remove(b);
  await card(a, "Rescued draft").waitFor({ state: "detached" });
  assert.equal(await a.locator(".card").count(), 6);

  // The other team's subscription received no Studio changes.
  assert.equal(await c.locator(".card").count(), 1);
  await card(c, "Field notes").tap();
  await remove(c);
  await c.waitForTimeout(1500);
  assert.equal(requests.length, 1, "Only the explicit 409 recovery should request the board");
  await c.tap("#signout");
  await c.waitForSelector("#gate");
  assert(await c.evaluate(() => sessionStorage.length === 0));
  assert.deepEqual(errors, []);
  console.log("Relay in Chromium " + browser.version() +
    " passed at 1440, 390 and 320px with live updates, concurrent edits and team isolation");
}

try {
  if (process.env.RELAY_PAIR === "1") await pair();
  else await clients();
} finally {
  await browser.close();
}
