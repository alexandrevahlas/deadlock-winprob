// Runs the overlay page's own script against a stand-in page and socket, plays the messages given
// on stdin, and prints what the page shows. Used by test_overlay_page.py; needs only node.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class Element {
    constructor() { this.className = ""; this.style = {setProperty() {}}; this.dataset = {}; this.children = []; this.own = ""; }
    get classes() { return this.className.split(" ").filter(Boolean); }
    get classList() {
        const set = (names) => { this.className = names.join(" "); };
        return {
            add: (name) => set([...this.classes, name]),
            remove: (name) => set(this.classes.filter((c) => c !== name)),
            toggle: (name, on) => set([...this.classes.filter((c) => c !== name), ...(on ? [name] : [])]),
        };
    }
    set textContent(text) { this.own = String(text); this.children = []; }
    get textContent() { return this.own + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.own = ""; this.children = nodes; }
    all(name) { return this.children.flatMap((c) => (typeof c === "string" ? [] : [...(c.classes.includes(name) ? [c] : []), ...c.all(name)])); }
    querySelectorAll(selectors) { return selectors.split(", ").flatMap((s) => this.all(s.slice(1))); }
    getBoundingClientRect() { return {}; }
    get scrollWidth() { return 0; }  // every text fits: test_dial_page.py measures them in a real browser
    get clientWidth() { return 408; }
    get scrollHeight() { return 0; }
    get clientHeight() { return 28; }
}

const [page, messages] = [fs.readFileSync(process.argv[2], "utf8"), JSON.parse(fs.readFileSync(0, "utf8"))];
const byId = {};
let now = 0;
let socket = null;
const context = vm.createContext({
    document: {
        createElement: () => new Element(),
        getElementById: (id) => (byId[id] ??= new Element()),
        fonts: {load: () => Promise.resolve([])},
    },
    getComputedStyle: () => ({fontSize: "20px"}),
    location: {host: "localhost:8765"},
    WebSocket: class { constructor() { socket = this; } },
    setTimeout: () => 1,
    clearTimeout: () => {},
    performance: { now: () => now },
    requestAnimationFrame: (run) => run((now += 1000)),  // a second a frame: every movement is over at once
});
vm.runInContext(fs.readFileSync(path.join(path.dirname(process.argv[2]), "dial.js"), "utf8"), context);
vm.runInContext(page.match(/<script>([\s\S]*)<\/script>/)[1], context);

setImmediate(() => {
    for (const message of messages) {
        if (message.type === "close") socket.onclose();
        else socket.onmessage({data: JSON.stringify(message)});
    }
    const shown = (id) => byId[id].classes.includes("shown");
    console.log(JSON.stringify({
        card: shown("card"), pct: byId.card?.all("pct").map((e) => e.textContent),
        odds: shown("odds"), odds_text: byId.odds.textContent, rejuv: shown("rejuv"),
    }));
});
