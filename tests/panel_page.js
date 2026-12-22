// Runs the panel page's own script against a stand-in page and socket: plays the messages given on
// stdin, picks a team, adds one, and prints the team controls and the commands sent. Then takes the
// steps given (add or remove a team, or a message) and prints the form after each. Used by
// test_teams.py; needs only node.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class Element {
    constructor() { Object.assign(this, {className: "", dataset: {}, style: {setProperty() {}}, children: [], value: "", files: [], own: ""}); }
    get classList() { return {add() {}, toggle() {}}; }
    querySelector() { return new Element(); }
    set textContent(text) { this.own = String(text); this.children = []; }
    get textContent() { return this.own + this.children.map((c) => c.textContent ?? c).join(""); }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute() {}
}

const [page, input] = [fs.readFileSync(process.argv[2], "utf8"), JSON.parse(fs.readFileSync(0, "utf8"))];
const byId = {}, sent = [];
const get = (id) => (byId[id] ??= new Element());
const picks = [0, 1].map((team) => Object.assign(new Element(), {dataset: {team}}));
let socket = null;
const context = vm.createContext({
    document: {
        createElement: () => new Element(),
        getElementById: get,
        body: new Element(),
        fonts: {load: () => Promise.resolve([])},
        querySelectorAll: (selector) => (selector === ".pick" ? picks : []),
    },
    Option: class { constructor(text, value) { this.value = value; } },
    location: {host: "localhost:8765"},
    WebSocket: class {
        static OPEN = 1;
        constructor() { this.readyState = 1; socket = this; }
        send(text) { sent.push(JSON.parse(text)); }
    },
    window: {addEventListener() {}},
    requestAnimationFrame() {},
});
vm.runInContext(fs.readFileSync(path.join(path.dirname(process.argv[2]), "dial.js"), "utf8"), context);
vm.runInContext(page.match(/<script>([\s\S]*)<\/script>/)[1], context);

for (const message of input.messages) socket.onmessage({data: JSON.stringify(message)});
const [options, selected] = [picks.map((p) => p.children.map((o) => o.value)), picks.map((p) => p.value)];
picks[input.pick[0]].value = input.pick[1];
picks[input.pick[0]].onchange();
get("team-name").value = input.add;
get("add-team").onclick();
const listed = get("team-list").children.map((li) => li.children[1].textContent);
const forms = (input.steps ?? []).map((step) => {
    if (step.message) socket.onmessage({data: JSON.stringify(step.message)});
    if (step.remove) get("team-list").children.find((li) => li.children[1].textContent === step.remove).children[2].onclick();
    if (step.add) {
        get("team-name").value = step.add;
        get("team-logo").files = step.logo_bytes ? [{size: step.logo_bytes}] : [];
        get("add-team").onclick();
    }
    return [get("team-status").textContent, get("team-name").value];
});
const notes = (input.notes ?? []).map((step) => {
    if (step.type !== undefined) get("note-text").value = step.type;
    if (step.save) get("save-note").onclick();
    if (step.connect) socket.onopen();
    if (step.message) socket.onmessage({data: JSON.stringify(step.message)});
    return {box: get("note-text").value, status: get("note-saved").textContent, warnings: get("warnings").children.map((w) => w.textContent)};
});
console.log(JSON.stringify({options, selected, listed, sent, forms, notes}));
