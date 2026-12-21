// Optional Chromium regression check. Run against the output of scripts/pages.sh.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const dir = process.argv[2];
assert.ok(dir, "Usage: node tests/site-layout/check.mjs <built Pages directory>");
const files = new Set(
  readdirSync(dir, { withFileTypes: true }).filter(f => f.isFile()).map(f => f.name),
);
// Only serve the one nested asset requested by the landing page.
if (readdirSync(join(dir, "crossing")).includes("map.png")) files.add("crossing/map.png");
const version = readFileSync(join(dir, "version.txt"), "utf8").trim();
const { chromium } = createRequire(import.meta.url)("playwright");
const origin = "https://oil.invalid";
const views = [
  ["", [".hero h1", ".hero .actions", ".highlights"]],
  ["?example=cut#playground", ["#playground h2", "#example button", "#cut-number", "#chase-frames"]],
  ["?example=camera#playground", ["#playground h2", "#example button", "#run"]],
  ["?example=easing#playground", ["#playground h2", "#example button", "#ease-percent", "#ease-value"]],
  ["?example=surface#playground", ["#playground h2", "#example button", "#surface-control button"]],
  ["#relay", ["#relay-title", "#relay .button", "#relay .link"]],
  ["#crossing", ["#crossing-title", ".crossing .button", ".crossing-details .link"]],
  ["#benchmarks", ["#benchmarks h2", "#suite > button", "#command-title", "#latest-peers-view .line"]],
  // The default command comparison needs no JSON. The first archive also has
  // prerendered rows, but fetches its data before enabling the controls.
  ["?suite=pure#benchmarks", ["#benchmarks h2", "#suite > button", "#scope", "#chart .line"]],
  ["?suite=apple#benchmarks", ["#benchmarks h2", "#suite > button", "#apple-title", "#apple-descriptors"]],
  ...["macos", "windows", "reference"].map(id => [
    `?platform=${id}#start`, ["#start h2", `#${id}[aria-pressed=true]`, `#commands-${id}`],
  ]),
];

async function checkShotCut(page) {
  const slider = page.locator("#cut-frame");
  assert.equal(await slider.inputValue(), "201");
  assert.equal(await page.textContent("#value"), "132");
  assert.match(await slider.getAttribute("aria-valuetext"), /chase 105 frames, wheel 27 frames/);
  await slider.press("Home");
  await page.waitForFunction(() => document.querySelector("#value").textContent === "0");
  assert.equal(await page.textContent("#chase-frames"), "0f");
  await slider.press("ArrowRight");
  await page.waitForFunction(() => document.querySelector("#value").textContent === "132");
  assert.match(await page.inputValue("#source"), /const CUT: u64 = 97;/);
  assert.equal(await page.textContent("#wheel-frames"), "131f");
  for (const id of ["#cut-control", "#objects"]) {
    const fits = await page.locator(id).evaluate(el => el.scrollWidth <= el.clientWidth + 1);
    assert.ok(fits, id + " should fit the viewport");
  }
  for (const link of await page.locator("#objects a").all()) {
    await link.click({ trial: true });
    const box = await link.boundingBox();
    assert.ok(box && box.height >= 44 && box.x >= 0 && box.x + box.width <= page.viewportSize().width);
  }
}

async function checkCamera(page) {
  assert.equal(await page.textContent("#value"), "1");
  assert.equal(await page.locator("#cut-control").isVisible(), false);
  const original = await page.inputValue("#source");
  assert.match(original, /export native fn camera_id/);
  for (const [name, expected] of [["wheel", "2"], ["wheel\\u0000", "0"]]) {
    await page.fill("#source", original.replace('camera_id("chase")', `camera_id("${name}")`));
    await page.click("#run");
    await page.waitForFunction(value => document.querySelector("#value").textContent === value, expected);
  }
  await page.click("#agent");
  const result = JSON.parse(await page.textContent("#value"));
  assert.equal(result.definitions[0].nativeExport, true);
}

async function checkEasing(page) {
  const slider = page.locator("#ease-time");
  assert.ok((await slider.boundingBox()).height >= 44);
  assert.ok(await page.locator("#ease-control").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  assert.equal(await slider.inputValue(), "25");
  assert.equal(await page.textContent("#value"), "1042284544");
  assert.equal(await page.textContent("#ease-value"), "0.15625");
  await slider.press("End");
  await page.waitForFunction(() => document.querySelector("#value").textContent === "1065353216");
  assert.equal(await page.textContent("#ease-value"), "1");
  const code = await page.inputValue("#source");
  await page.fill("#source", code.replace("camera_ease(1065353216)", "camera_ease( 1061158912 )"));
  await page.click("#format");
  await page.waitForFunction(() => document.querySelector("#ease-value").textContent === "0.84375");
  assert.equal(await slider.inputValue(), "75");
  const formatted = await page.inputValue("#source");
  assert.match(formatted, /^use float32;/);
  assert.match(formatted, /camera_ease\(1061158912\)/);
  assert.doesNotMatch(formatted, /fn f32_native_mul/);
  await page.fill("#source", formatted.replace("1061158912", "false"));
  await page.click("#run");
  await page.waitForFunction(() => document.querySelector("#status").textContent === "Execution stopped");
  assert.match(await page.textContent("#value"), /Line 5, column 17/);
  assert.equal(await page.textContent("#ease-value"), "—");
  assert.ok(await slider.isDisabled());
}

async function checkSurface(page) {
  const control = page.locator("#surface-control");
  assert.ok(await control.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  assert.equal(await page.textContent("#surface-hex"), "#18508F");
  assert.equal(await page.locator("#cut-control").isVisible(), false);
  for (const [name, hex, roughness, metallic] of [
    ["chrome", "#F2F5FA", 25, true], ["other", "#808080", 500, false], ["blue", "#18508F", 260, true],
  ]) {
    const button = control.locator(`button[value="${name}"]`);
    assert.ok((await button.boundingBox()).height >= 44);
    await button.click();
    await page.waitForFunction(color => document.querySelector("#surface-hex").textContent === color, hex);
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    assert.ok((await page.inputValue("#source")).includes(`surface("${name}")`));
    const record = JSON.parse(await page.textContent("#value"));
    assert.equal(record.roughness, roughness);
    assert.equal(record.metallic, metallic);
  }
  await page.click("#agent");
  const report = JSON.parse(await page.textContent("#value"));
  assert.equal(report.definitions.find(d => d.name === "surface").nativeExport, true);
  await page.fill("#source", (await page.inputValue("#source")).replace("260, true", "1001, true"));
  await page.click("#run");
  await page.waitForFunction(() => document.querySelector("#status").textContent === "Execution stopped");
  assert.equal(await page.textContent("#surface-hex"), "—");
}

async function checkAppleRuns(page) {
  const study = page.locator("#apple-study");
  const versions = [["descriptors", 19, 2], ["counts", 19, 2], ["updated", 17, 1], ["first", 17, 3]];
  for (const [version, rows, unresolved] of versions) {
    await study.locator("#apple-" + version).click();
    assert.equal(await study.locator("a[download]:visible").count(), 2);
    for (const run of ["one", "two"]) {
      await study.locator("#apple-run-" + run).click();
      const key = run === "one" ? version : version === "first" ? "repeat" : version + "-repeat";
      const panel = study.locator(".panel:visible");
      assert.equal(await panel.getAttribute("id"), `apple-${key}-view`);
      assert.equal(await panel.locator(".line:visible").count(), rows);
      assert.ok(await study.evaluate(e => e.scrollWidth <= e.clientWidth + 1), key);
      await study.locator("#apple-losses").click();
      assert.equal(await panel.locator(".line:visible").count(), unresolved);
      await study.locator("#apple-losses").click();
    }
  }
}

function observeShifts() {
  const shifts = [];
  function record(entries) {
    for (const entry of entries) {
      const { startTime: time, value, hadRecentInput } = entry;
      const sources = entry.sources.map(({ node }) => node?.id || node?.className || node?.nodeName);
      shifts.push({ time, value, hadRecentInput, sources });
    }
  }
  const observer = new PerformanceObserver(list => record(list.getEntries()));
  observer.observe({ type: "layout-shift", buffered: true });
  window.readShifts = () => {
    record(observer.takeRecords());
    return shifts;
  };
}

// CLS is the largest session sum. A gap of 1s or a duration of 5s starts a new session.
function cls(shifts) {
  let first = 0, previous = 0, sum = 0, largest = 0;
  for (const { time, value, hadRecentInput } of shifts) {
    if (hadRecentInput) continue;
    if (!sum || time - previous >= 1000 || time - first >= 5000) {
      first = time;
      sum = 0;
    }
    previous = time;
    sum += value;
    largest = Math.max(largest, sum);
  }
  return largest;
}

async function frame(selectors) {
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return selectors.flatMap(selector => {
    const element = document.querySelector(selector);
    const rect = element?.getBoundingClientRect();
    if (!rect?.width || !rect.height || rect.top >= innerHeight || rect.bottom <= 0 ||
        rect.left >= innerWidth || rect.right <= 0 || !element.textContent.trim() ||
        !element.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
      throw new Error("Missing or outside the viewport: " + selector);
    return [rect.x, rect.y, rect.width, rect.height];
  });
}

async function measure(context, url, selectors) {
  const page = await context.newPage();
  const errors = [];
  const gates = new Map();
  const held = new Set();
  page.on("pageerror", error => errors.push(error.message));
  context.on("requestfailed", request => errors.push(request.url() + " " + request.failure().errorText));
  await context.route("**/*", async route => {
    const request = route.request();
    const target = new URL(request.url());
    const file = target.pathname.match(/^\/oil\/((?:crossing\/)?[\w.-]*)$/)?.[1];
    const name = file === "" ? "index.html" : file;
    if (target.origin !== origin || request.method() !== "GET" || !files.has(name))
      return route.abort("blockedbyclient");
    const kind = /\.(json|wasm|oil)$/.test(name) ? "data" : request.resourceType();
    if (gates.has(kind)) {
      held.add(name);
      await gates.get(kind).promise;
    }
    await route.fulfill({ path: join(dir, name), headers: { "cache-control": "no-store" } });
  });

  // Warm up the actual URL, including its fragment and scroll position. Only
  // measure the reload. Routing disables the HTTP cache for both navigations.
  await page.goto(url, { waitUntil: "networkidle" });
  assert.deepEqual(errors, []);
  await page.addInitScript(observeShifts);
  for (const kind of ["font", "data", "image"]) gates.set(kind, Promise.withResolvers());
  await page.reload({ waitUntil: "domcontentloaded" });
  // Let the fallback text paint and the mobile viewport settle before release.
  await page.waitForFunction(() => {
    const [paint] = performance.getEntriesByName("first-contentful-paint");
    return paint && performance.now() - paint.startTime >= 600;
  });
  const archive = url.includes("?suite=pure");
  const slowCompiler = url.endsWith("#relay") && page.viewportSize().width === 320;
  const required = [
    "dm-sans.woff2", "instrument-serif.woff2", "geist-mono.woff2",
    "current.webp", "logo.svg", "oil.wasm",
  ];
  if (archive) required.push("freestanding.json");
  for (const file of required) assert.ok(held.has(file), "No delayed request for " + file);
  await page.evaluate(() => {
    if (!PerformanceObserver.supportedEntryTypes.includes("layout-shift") ||
        performance.getEntriesByType("navigation")[0].type !== "reload")
      throw new Error("Expected a reload with Layout Instability API support");
    // The worker repeats the prerendered result. Wait for its actual update.
    const status = document.querySelector("#status");
    new MutationObserver(() => { window.workerStatus = status.textContent; })
      .observe(status, { childList: true });
  });
  if (archive) assert.equal(await page.getAttribute("#chart", "aria-busy"), "true");
  const before = await page.evaluate(frame, selectors);
  let delta = 0, changed = "";
  for (const [kind, gate] of gates) {
    // A slow compiler download must not consume the program's four seconds.
    if (kind === "data" && slowCompiler)
      await new Promise(resolve => setTimeout(resolve, 4500));
    gate.resolve();
    if (kind === "font") {
      const loaded = await page.evaluate(async () =>
        [...await document.fonts.ready].every(f => f.status === "loaded"),
      );
      assert.ok(loaded, "A web font failed to load");
    } else if (kind === "data") {
      await page.waitForFunction(() => window.workerStatus);
      assert.match(await page.evaluate(() => window.workerStatus), /Checked/);
      if (archive) {
        await page.waitForSelector('#chart[aria-busy="false"] .line');
        assert.ok(await page.isEnabled("#csv"), "Archive failed to load");
      }
    } else {
      await page.waitForLoadState("load");
    }
    const after = await page.evaluate(frame, selectors);
    after.forEach((value, i) => {
      const difference = Math.abs(value - before[i]);
      if (difference > delta) {
        delta = difference;
        changed = ` (${selectors[Math.floor(i / 4)]} after ${kind})`;
      }
    });
  }
  assert.deepEqual(errors, []);
  assert.equal(held.has("float32.oil"), url.includes("?example=easing"));
  const shifts = await page.evaluate(() => window.readShifts());
  const score = cls(shifts);
  console.log(`CLS ${score}, ${shifts.length} shift entries, max box change ${delta}px${changed}`);
  console.log("Delayed", [...held].sort().join(", "));
  if (shifts.length) console.log(shifts);
  assert.equal(score, 0, "Unexpected cumulative layout shift");
  assert.ok(delta <= 1, "Frame changed by more than 1 CSS pixel");
  if (url.endsWith("#crossing") || url.endsWith("#relay")) {
    const checks = await page.evaluate(() => {
      const box = document.querySelector(location.hash);
      const button = box.querySelector(".button");
      const css = getComputedStyle(button);
      const luminance = rgb => rgb.map(c => c / 255)
        .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
        .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
      const colors = value => [...value.matchAll(/rgb\((\d+), (\d+), (\d+)\)/g)]
        .map(match => luminance(match.slice(1).map(Number)));
      const [ink] = colors(css.color);
      const stops = colors(css.backgroundImage);
      const contrast = stops.map(light => (light + 0.05) / (ink + 0.05));
      return {
        fits: box.scrollWidth <= box.clientWidth + 1,
        clear: contrast.length >= 2 && Math.min(...contrast) >= 4.5,
        touch: [...box.querySelectorAll("a")].every(link => link.getBoundingClientRect().height >= 44),
        loaded: box.querySelector("img").naturalWidth > 0,
      };
    });
    assert.deepEqual(checks, { fits: true, clear: true, touch: true, loaded: true });
    // On a short phone the details follow the preview below the fold.
    // Scroll to each action and verify the center belongs to the link.
    const actions = page.locator(new URL(url).hash + " .showcase-details a");
    assert.ok(await actions.count() > 0);
    for (const action of await actions.all()) {
      await action.evaluate(a => a.scrollIntoView({ block: "center", behavior: "instant" }));
      await action.click({ trial: true });
      assert.ok(await action.evaluate(a => {
        const b = a.getBoundingClientRect();
        return b.left >= 0 && b.right <= innerWidth && b.top >= 0 && b.bottom <= innerHeight &&
          a.contains(document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2));
      }), await action.textContent());
    }
  }
  if (slowCompiler) {
    // Reuse the loaded worker for formatting and the automatic rerun.
    await page.fill("#source", "fn demo()->u64{6*7}");
    await page.click("#format");
    await page.waitForFunction(() => document.querySelector("#value").textContent === "42");
    assert.match(await page.inputValue("#source"), /6 \* 7/);
    assert.match(await page.textContent("#status"), /Checked/);
  }
  if (url.includes("?suite=apple")) await checkAppleRuns(page);
  if (url.includes("?example=cut")) await checkShotCut(page);
  if (url.includes("?example=camera")) await checkCamera(page);
  if (url.includes("?example=easing")) await checkEasing(page);
  if (url.includes("?example=surface")) await checkSurface(page);
  assert.deepEqual(errors, []);
}

const browser = await chromium.launch({
  args: ["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"],
});
try {
  console.log(`Pages ${version}, Chromium ${browser.version()}`);
  for (const [width, height, mobile] of [[1440, 900, false], [390, 844, true], [320, 640, true]]) {
    for (const [suffix, selectors] of views) {
      if (width === 320 && !["#crossing", "#relay"].includes(suffix)) continue;
      const context = await browser.newContext({
        viewport: { width, height }, isMobile: mobile, hasTouch: mobile,
        offline: true, serviceWorkers: "block",
      });
      context.setDefaultTimeout(8000);
      console.log(`${width}x${height} /oil/${suffix}`);
      try {
        const visible = width === 320 ? [suffix + " h2", suffix + " p", suffix + " .button"] : selectors;
        await measure(context, origin + "/oil/" + suffix, visible);
      } catch (error) {
        console.error(error);
        process.exitCode = 1;
      } finally {
        await context.close();
      }
    }
  }
} finally {
  await browser.close();
}
