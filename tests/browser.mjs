// Plays messages to a page in a real Chrome and measures what it shows: the overlay page at 1920x1080 by default.
// node browser.mjs <chrome> <frontend dir>, with [{settings, messages, at: [seconds], missing: [file], files: {name: svg}, blank, undecoded, undecodable, shot}, ...] on stdin.
// For the panel and the viewer a scene also has: page, folder (looked in first for the page's files), size,
// look (JavaScript that says what is on screen) and steps, in place of at: [{at, messages, run}, ...], run
// being JavaScript for the page, such as a click. enter: the id of an element that gets the Enter key. Each view then has sent, the commands sent so far.
// The page's clock is ours: it moves in 60 fps steps, so a card is measured at an exact second. frame_ms, in a scene or
// a step: how long each frame takes instead, as on a busy computer.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { basename, extname, join } from "node:path";

const [chromePath, frontend] = process.argv.slice(2);
const scenes = JSON.parse(readFileSync(0, "utf8"));
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".ttf": "font/ttf" };
let drawn = {}, missing = [], folder = "";
const files = createServer((request, response) => {
  const path = decodeURIComponent(request.url.split("?")[0]).slice(1);
  const file = [join(frontend, folder, path), join(frontend, path)].find(existsSync);
  if (drawn[basename(path)]) return response.writeHead(200, { "Content-Type": "image/svg+xml" }).end(drawn[basename(path)]);
  if (missing.includes(basename(path)) || !file) return response.writeHead(404).end();
  response.writeHead(200, { "Content-Type": TYPES[extname(path)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ready) => files.listen(0, "127.0.0.1", ready));

function beforeThePage() {
  let now = 0, next = 1;
  const timers = new Map(), started = new Map();
  performance.now = () => now;
  window.setTimeout = (run, ms = 0) => (timers.set(next, { at: now + ms, run }), next++);
  window.requestAnimationFrame = (run) => (timers.set(next, { at: now + 1, run: () => run(now) }), next++);
  window.clearTimeout = window.cancelAnimationFrame = (id) => timers.delete(id);
  const move = () => {
    for (const animation of document.getAnimations()) {
      if (!started.has(animation)) { started.set(animation, now); animation.pause(); }
      const at = now - started.get(animation);
      if (at >= animation.effect.getComputedTiming().endTime) animation.finish(); else animation.currentTime = at;
    }
  };
  window.advance = (seconds, frame_ms = 1000 / 60) => {
    while (now < seconds * 1000 - 0.01) {
      now = Math.min(now + frame_ms, seconds * 1000);
      for (const [id, timer] of [...timers]) if (timer.at <= now) { timers.delete(id); timer.run(); }
      move();
    }
  };
  window.sent = [];
  window.WebSocket = class {
    static OPEN = 1;
    readyState = 1;
    constructor() { window.overlaySocket = this; }
    send(text) { window.sent.push(JSON.parse(text)); }
  };
  const write = CanvasRenderingContext2D.prototype.fillText;
  window.canvasFonts = {};
  CanvasRenderingContext2D.prototype.fillText = function (text, ...at) { window.canvasFonts[text] = this.font; write.call(this, text, ...at); };
}

function measure() {
  const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; };
  const card = document.getElementById("card");
  const visible = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const all = (name) => [...card.querySelectorAll(name)].filter(visible);
  const about = (e) => {
    const range = document.createRange(), style = getComputedStyle(e);
    range.selectNodeContents(e);
    return { text: e.textContent.trim(), box: box(e), ink: box(range), size: parseFloat(style.fontSize) * (e.currentCSSZoom ?? 1), color: style.color };
  };
  const one = (name) => (all(name).length ? about(all(name)[0]) : null);
  const writes = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  const picture = all(".centre img")[0];
  let drawing = null;
  if (picture?.naturalWidth) {
    const [w, h] = [picture.naturalWidth, picture.naturalHeight], canvas = new OffscreenCanvas(w, h), draw = canvas.getContext("2d");
    draw.drawImage(picture, 0, 0, w, h);
    const alpha = draw.getImageData(0, 0, w, h).data, r = box(picture), k = Math.min((r.right - r.left) / w, (r.bottom - r.top) / h);
    let [x0, y0, x1, y1] = [w, h, 0, 0];
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (alpha[4 * (y * w + x) + 3] > 60) [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x + 1), Math.max(y1, y + 1)];
    const [left, top] = [(r.left + r.right - k * w) / 2, (r.top + r.bottom - k * h) / 2];
    drawing = { file: picture.src.split("/").pop(), left: left + k * x0, top: top + k * y0, right: left + k * x1, bottom: top + k * y1 };
  }
  const shown = card.classList.contains("shown");
  if (!shown) return { shown, card: box(card) };
  return {
    shown,
    card: box(card),
    title: one(".title"), event: one(".event"), what: one(".what"), time: one(".event time"), lead: one(".event .team"),
    credit: one(".credit"), credit_parts: all(".credit span").map(about),
    pct: [one(".t0 .pct"), one(".t1 .pct")], names: [one(".t0 .name"), one(".t1 .name")], logos: [one(".t0 .logo"), one(".t1 .logo")], logo_images: all(".logo img").map(box), logo_overflow: all(".logo").map((e) => getComputedStyle(e).overflow),
    digits: all(".number").map(about), signs: all(".sign").map(about),
    share: parseFloat(getComputedStyle(card.querySelector(".dial")).getPropertyValue("--after")) / 180,
    rows: all(".rows .row").map((r) => [...r.children].map(about)),
    band: box(card.querySelector(".band")), centre: box(card.querySelector(".centre")), centre_time: one(".centre time"), picture: drawing,
    texts: [card, ...card.querySelectorAll("*")].filter((e) => writes(e) && visible(e)).map(about),
  };
}

const profile = mkdtempSync(join(tmpdir(), "dial-"));
const chrome = spawn(chromePath, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--hide-scrollbars", "--no-first-run", "--no-sandbox"], { stdio: ["ignore", "ignore", "pipe"] });
// However this ends, the browser and its folder go too. Its last processes can write the folder again for a moment.
process.on("exit", () => {
  chrome.kill("SIGKILL");
  for (let gone = 0, tries = 0; gone < 3 && tries < 100; tries++) {
    gone = existsSync(profile) ? 0 : gone + 1;
    try { rmSync(profile, { recursive: true, force: true }); } catch { /* written to just now */ }
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50);
  }
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => process.exit(1));
setTimeout(() => { console.error("the page took more than 280 s"); process.exit(1); }, 280_000).unref(); // the tests kill this at 300 s, and nothing runs then
const quit = (code) => { files.close(); process.exit(code); };
const address = await new Promise((found, failed) => {
  let log = "";
  chrome.stderr.on("data", (text) => { log += text; const at = log.match(/ws:\/\/([^/]+)\//); if (at) found(at[1]); });
  chrome.on("exit", () => failed(new Error(`Chrome did not start: ${log}`)));
});
const tab = await (await fetch(`http://${address}/json/new?about:blank`, { method: "PUT" })).json();
const socket = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((open) => (socket.onopen = open));
let id = 0;
const waiting = new Map();
let reloading = false;  // the page asked for it, and the old one is still there
socket.onmessage = ({ data }) => {
  const m = JSON.parse(data);
  if (m.method === "Page.frameRequestedNavigation") reloading = true;
  if (m.method === "Page.frameNavigated") reloading = false;
  waiting.get(m.id)?.(m);
};
const call = (method, params = {}) => new Promise((done) => { waiting.set(++id, done); socket.send(JSON.stringify({ id, method, params })); });
const run = async (expression) => {
  if (reloading) {
    while (reloading) await new Promise((r) => setTimeout(r, 25));
    await until("!!window.overlaySocket?.onmessage");
  }
  const { result } = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (!result) return run(expression); // the page went away meanwhile
  if (result.exceptionDetails) { console.error(result.exceptionDetails.exception?.description); quit(1); }
  return result.result.value;
};
const until = async (expression) => { for (let i = 0; i < 200; i++) { if (await run(expression)) return; await new Promise((r) => setTimeout(r, 25)); } console.error(`never true: ${expression}`); quit(1); };

await call("Page.enable");
await call("Page.addScriptToEvaluateOnNewDocument", { source: `(${beforeThePage})()` });
const out = [];
for (const scene of scenes) {
  missing = scene.missing ?? [];
  drawn = scene.files ?? {};
  folder = scene.folder ?? "";
  const [width, height] = scene.size ?? [1920, 1080];
  await call("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await call("Network.enable");
  await call("Network.setCacheDisabled", { cacheDisabled: true });
  await run("window.overlaySocket = null");
  await call("Page.navigate", { url: `http://127.0.0.1:${files.address().port}/${scene.page ?? "overlay.html"}` });
  await until("!!window.overlaySocket?.onmessage");
  // A busy browser can draw a picture that just loaded as nothing.
  if (scene.blank) await run("CanvasRenderingContext2D.prototype.drawImage = () => {}");
  await run("window.decoded = HTMLImageElement.prototype.decode, 0");
  if (scene.undecoded) await run("HTMLImageElement.prototype.decode = () => new Promise(() => {}), 0");
  const pictures = () => run("document.fonts.ready.then(() => Promise.all([...document.images].map((i) => i.complete || new Promise((r) => ['load', 'error'].forEach((e) => i.addEventListener(e, r)))))).then(() => Promise.allSettled([...document.images].map((i) => decoded.call(i))))");
  const play = async (messages) => { for (const m of messages) await run(`overlaySocket.onmessage({ data: ${JSON.stringify(JSON.stringify(m))} })`); };
  await run("overlaySocket.onopen?.()");
  await play([scene.settings, ...scene.messages]);
  await pictures();
  const views = [];
  for (const step of scene.steps ?? scene.at.map((at) => ({ at }))) {
    await play(step.messages ?? []);
    if (step.run) await run(`{ ${step.run} }`);
    if (step.enter) {
      await run(`document.getElementById("${step.enter}").focus()`);
      for (const type of ["keyDown", "keyUp"]) await call("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: type === "keyDown" ? "\r" : "" });
    }
    await pictures();
    await run(`advance(${[step.at, step.frame_ms ?? scene.frame_ms].filter(Boolean)})`);
    if (scene.look) {
      await pictures(); // the viewer draws on the next frame
      await until("[...document.querySelectorAll('.dial .picture')].every((i) => i.matches('.ready') || (i.complete && !i.naturalWidth))");
    }
    const view = scene.look ? { ...(await run(scene.look)), sent: await run("window.sent") } : await run(`(${measure})()`);
    if (scene.shot) view.png = (await call("Page.captureScreenshot")).result.data;
    views.push(view);
  }
  out.push(views);
}
process.stdout.write(JSON.stringify(out), () => quit(0));
