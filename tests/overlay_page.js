// Runs the overlay page's own script against a stand-in page and socket, plays the messages given
// on stdin, and prints what the page shows. Used by test_overlay_page.py; needs only node.
const fs = require("fs");
const vm = require("vm");

class Element {
    constructor() { this.className = ""; this.style = {}; this.children = []; this.own = ""; }
    get classes() { return this.className.split(" ").filter(Boolean); }
    get classList() {
        const set = (names) => { this.className = names.join(" "); };
        return {
            add: (name) => set([...this.classes, name]),
            toggle: (name, on) => set([...this.classes.filter((c) => c !== name), ...(on ? [name] : [])]),
        };
    }
    set textContent(text) { this.own = String(text); this.children = []; }
    get textContent() { return this.own + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.own = ""; this.children = nodes; }
    all(name) { return this.children.flatMap((c) => (typeof c === "string" ? [] : [...(c.classes.includes(name) ? [c] : []), ...c.all(name)])); }
    querySelectorAll(selectors) { return selectors.split(", ").flatMap((s) => this.all(s.slice(1))); }
    // Layout stand-in: every character is 0.63em wide and every box 408px.
    get fontSize() { return parseFloat(this.style.fontSize ?? 26); }
    get textWidth() { return this.textContent.length * 0.63 * this.fontSize; }
    get scrollWidth() { return Math.max(408, Math.round(this.textWidth)); }
    get clientWidth() { return 408; }
    getBoundingClientRect() { return {width: 408}; }
}

const [page, messages] = [fs.readFileSync(process.argv[2], "utf8"), JSON.parse(fs.readFileSync(0, "utf8"))];
const byId = {};
let socket = null;
const context = vm.createContext({
    document: {
        createElement: () => new Element(),
        getElementById: (id) => (byId[id] ??= new Element()),
        createRange: () => ({
            selectNodeContents(e) { this.e = e; },
            getBoundingClientRect() { return {width: this.e.textWidth}; },
        }),
        fonts: {load: () => Promise.resolve([])},
    },
    getComputedStyle: (e) => ({fontSize: e.fontSize + "px"}),
    location: {host: "localhost:8765"},
    WebSocket: class { constructor() { socket = this; } },
    setTimeout: () => 1,
});
vm.runInContext(page.match(/<script>([\s\S]*)<\/script>/)[1], context);

setImmediate(() => {
    for (const message of messages) {
        if (message.type === "close") socket.onclose();
        else socket.onmessage({data: JSON.stringify(message)});
    }
    for (const img of [...byId.plate.all("logo"), ...byId.plate.all("icon")]) if (img.src?.includes("missing")) img.onerror();
    const texts = (id, name) => byId[id].all(name).map((e) => e.textContent);
    const shown = (id) => byId[id].classes.includes("shown");
    console.log(JSON.stringify({
        card: shown("card"), pct: texts("plate", "pct"), change: texts("plate", "change"),
        odds: shown("odds"), odds_text: byId.odds.textContent, rejuv: shown("rejuv"),
        logo_files: byId.plate.all("logo").map((e) => e.src ?? null),
        hidden: [...byId.plate.all("logo"), ...byId.plate.all("icon")].filter((e) => e.style.visibility === "hidden").map((e) => e.src),
        title_width: byId.plate.all("title").map((e) => e.textWidth), title_size: byId.plate.all("title").map((e) => e.fontSize),
    }));
});
