// The win probability curve: Amber's side is up, Sapphire's is down, even odds in the middle.
/* global clock, percents -- from dial.js */
const NS = "http://www.w3.org/2000/svg";
const LEFT = 48, RIGHT = 58, TOP = 40, BOTTOM = 62;
const MIN_SPAN_S = 600;
const REACH = 12; // how far, in pixels, the pointer can be from a mark or a dot to name it

// Said for as long as a delay holds everything back, the same whether the match is on or not.
export const delayedText = (seconds) => `Nothing to show yet: the spoiler delay is ${seconds} seconds, or the broadcast has not started.`;

// The match and its type: fed is what the feed says, mode what the public list says. A type that is not known is left out.
export const matchText = ({ match_id, mode, fed }) => [`Match ${match_id}`, fed ?? (mode === "Unknown mode" ? null : mode)].filter(Boolean).join(", ");

// What a hero adds to its team, in whole points, and the team that all twelve heroes favour.
export const heroText = (points) => { const p = Math.round(points); return p > 0 ? `+${p}` : `${p || 0}`; };
export function favourite({ p, names }) {
    const [amber, sapphire] = percents(p);
    return amber === sapphire ? ["Even", ""] : amber > sapphire ? [names[0], `${amber}%`] : [names[1], `${sapphire}%`];
}

// What the page says when a match is followed with the Night Shift odds asked for.
export function nightShiftNote({ on, notPrivate }) {
    if (notPrivate) return "Night Shift odds stay off: this match is not a private lobby.";
    if (on) return "Night Shift odds are on: player ratings until 10:00, and a % adjusted to Night Shift games until 40:00.";
    return "Night Shift odds are waiting: fewer than 6 of the players seen so far have a rating.";
}

// The tick a minute before the last one, if the odds were made the same way then: the Night Shift
// odds coming on is no change of the game.
export function minuteAgo(ticks) {
    const last = ticks.at(-1);
    return ticks.findLast((k) => k.t <= last.t - 60 && k.nightShift === last.nightShift) ?? null;
}

// An event of the feed in words, to go after the team's name.
export function eventAction({ what, count }) {
    if (what === "kill") return `got ${count === 1 ? "a kill" : `${count} kills`}`;
    if (what === "Mid Boss kill") return "killed the Mid Boss";
    if (what === "Mid Boss claim") return "claimed the Rejuvenator";
    if (what === "Patron") return "brought the Patron down a phase";
    const building = what.replace(/s$/, "");
    return `destroyed ${count > 1 ? `${count} ${building}s` : `a ${building}`}`;
}

// The line cut where it crosses even odds, each piece with the side that is ahead: 0 above, 1 below.
export function splitAt(points, middle) {
    const pieces = [];
    points.forEach(([x, y], i) => {
        const side = y <= middle ? 0 : 1;
        const last = pieces[pieces.length - 1];
        if (last?.side === side) return last.line.push([x, y]);
        const line = [[x, y]];
        if (last) {
            const [x0, y0] = points[i - 1];
            const crossing = [x0 + ((x - x0) * (middle - y0)) / (y - y0), middle];
            last.line.push(crossing);
            line.unshift(crossing);
        }
        pieces.push({ side, line });
    });
    return pieces;
}

function el(name, attributes, parent) {
    const node = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    if (parent) parent.append(node);
    return node;
}

export class Chart {
    constructor(box) {
        this.box = box;
        this.fills = [0, 1].map((side) => Object.assign(document.createElement("div"), { className: `fill f${side}` }));
        box.append(...this.fills);
        this.svg = el("svg", { role: "img" }, box);
        this.tip = document.createElement("div");
        this.tip.className = "tip";
        this.tip.hidden = true;
        box.append(this.tip);
        this.picked = null; // the swing chosen in the list
        this.at = null; // index of the tick under the crosshair
        this.pointer = null; // where the pointer is, so a label stays through the redraw of each second
        this.names = ["Amber", "Sapphire"];
        this.data = { ticks: [], events: [], swings: [], gaps: [] };
        box.addEventListener("pointermove", (e) => {
            const { left, top } = box.getBoundingClientRect();
            this.pointer = [e.clientX - left, e.clientY - top];
            this.point(...this.pointer);
        });
        box.addEventListener("pointerleave", () => { this.pointer = null; this.show(null); });
        box.addEventListener("blur", () => this.show(null));
        box.addEventListener("keydown", (e) => {
            const step = { ArrowLeft: -10, ArrowRight: 10 }[e.key];
            if (!step || !this.data.ticks.length) return;
            e.preventDefault();
            const last = this.data.ticks.length - 1;
            this.show(Math.max(0, Math.min(last, (this.at ?? last) + step)));
        });
        new ResizeObserver(() => this.draw(this.data)).observe(box);
    }

    x(t) { return LEFT + ((t - this.from) / (this.to - this.from)) * (this.width - LEFT - RIGHT); }
    y(p) { return TOP + (1 - p) * (this.height - TOP - BOTTOM); }

    draw(data) {
        this.data = data;
        this.width = this.box.clientWidth;
        this.height = this.box.clientHeight;
        this.svg.replaceChildren();
        if (!this.width) return;
        this.svg.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
        const { ticks, events, swings, gaps } = data;
        this.from = ticks.length ? ticks[0].t : 0;
        this.to = Math.max(this.from + MIN_SPAN_S, ticks.length ? ticks[ticks.length - 1].t : 0);
        const end = this.width - RIGHT;
        // Each side's fill is a box with a gradient, stronger away from even odds and cut along the curve.
        this.fills.forEach((fill, side) => {
            fill.style.top = `${this.y(side ? 0.5 : 1)}px`;
            fill.style.height = `${this.y(0.5) - this.y(1)}px`;
            fill.hidden = !ticks.length;
        });
        for (const [p, label] of [[1, "100%"], [0.75, "75%"], [0.5, "Even"], [0.25, "75%"], [0, "100%"]]) {
            el("line", { x1: LEFT, x2: end, y1: this.y(p), y2: this.y(p), class: p === 0.5 ? "even" : "grid" }, this.svg);
            el("text", { x: LEFT - 8, y: this.y(p) + 4, "text-anchor": "end" }, this.svg).textContent = label;
        }
        const every = this.to - this.from > 3000 || this.width < 500 ? 600 : 300;
        for (let t = Math.ceil(this.from / every) * every; t <= this.to; t += every) {
            el("text", { x: this.x(t), y: this.height - 12, "text-anchor": "middle" }, this.svg).textContent = clock(t);
        }
        for (const gap of gaps) {
            el("rect", { x: this.x(gap.from), width: Math.max(1, this.x(gap.to) - this.x(gap.from)), y: this.y(1), height: this.y(0) - this.y(1), class: "missing" }, this.svg);
        }
        const picked = swings.find((swing) => swing.id === this.picked);
        if (picked) {
            const from = this.x(Math.max(this.from, picked.start));
            el("rect", { x: from, width: Math.max(2, this.x(picked.t) - from), y: this.y(1), height: this.y(0) - this.y(1), class: `t${picked.team} band` }, this.svg);
        }
        if (ticks.length) this.curve(ticks);
        el("text", { x: LEFT + 8, y: this.y(1) + 20, class: "name" }, this.svg).textContent = this.names[0];
        el("text", { x: LEFT + 8, y: this.y(0) - 9, class: "name" }, this.svg).textContent = this.names[1];
        this.marks = events.map((event) => this.mark(event));
        for (const swing of swings) {
            el("circle", { cx: this.x(swing.t), cy: this.y(swing.after), r: 5, class: `t${swing.team} ring` }, this.svg);
        }
        if (ticks.length) this.current(ticks[ticks.length - 1]);
        this.cross = el("line", { y1: this.y(1), y2: this.y(0), class: "cross", visibility: "hidden" }, this.svg);
        if (this.pointer) this.point(...this.pointer);
        else if (this.at !== null) this.show(Math.min(this.at, ticks.length - 1));
    }

    // The current odds, for the side that is ahead, at the end of the curve.
    current({ t, p }) {
        const side = p >= 0.5 ? 0 : 1;
        el("circle", { cx: this.x(t), cy: this.y(p), r: 5, class: `t${side} ring` }, this.svg);
        el("text", { x: this.x(t) + 11, y: this.y(p) + 7, class: "now-label" }, this.svg).textContent = `${percents(p)[side]}%`;
    }

    curve(ticks) {
        // A break in the ticks (a gap in the feed) starts a new line.
        const runs = [];
        ticks.forEach((tick, i) => {
            if (i === 0 || tick.t - ticks[i - 1].t > 5) runs.push([]);
            runs[runs.length - 1].push(tick);
        });
        const middle = this.y(0.5);
        const areas = ["", ""];
        for (const run of runs) {
            const points = run.map((k) => [this.x(k.t), this.y(k.p)]);
            for (const side of [0, 1]) {
                const top = side === 0 ? this.y(1) : middle; // the fill's own box starts here
                const edge = points.map(([x, y]) => `${x.toFixed(1)},${((side === 0 ? Math.min : Math.max)(y, middle) - top).toFixed(1)}`).join("L");
                areas[side] += `M${points[0][0].toFixed(1)},${middle - top}L${edge}L${points[points.length - 1][0].toFixed(1)},${middle - top}Z`;
            }
            for (const { side, line } of splitAt(points, middle)) {
                el("path", { d: "M" + line.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L"), class: `curve c${side}` }, this.svg);
            }
        }
        this.fills.forEach((fill, side) => { fill.style.clipPath = `path("${areas[side]}")`; });
    }

    // One mark per event, Amber's in a row above the curve and Sapphire's in a row below it.
    mark({ t, team, what }) {
        const x = this.x(t).toFixed(1);
        const y = team === 0 ? TOP - 17 : this.height - BOTTOM + 17;
        if (what === "kill") return el("path", { d: `M${x} ${y - 4}v8`, class: `t${team} kill` }, this.svg);
        if (what.startsWith("Mid Boss")) return el("path", { d: `M${x} ${y - 8}l8 8-8 8-8-8z`, class: `t${team} ring` }, this.svg);
        return el("path", { d: `M${x - 5} ${y - 5}h10v10h-10z`, class: `t${team} building` }, this.svg);
    }

    // Highlight a swing and put the crosshair on it.
    pick({ id, t }) {
        this.picked = this.picked === id ? null : id;
        const index = this.data.ticks.findLastIndex((k) => k.t <= t);
        this.at = this.picked === null || index < 0 ? null : index;
        this.draw(this.data);
        if (this.at === null) this.show(null);
    }

    point(x, y) {
        const { ticks } = this.data;
        if (!ticks.length || this.name(x, y)) return;
        const t = this.from + ((x - LEFT) / (this.width - LEFT - RIGHT)) * (this.to - this.from);
        let low = 0, high = ticks.length - 1;
        while (low < high) {
            const middle = (low + high) >> 1;
            if (ticks[middle].t < t) low = middle + 1; else high = middle;
        }
        this.show(low > 0 && t - ticks[low - 1].t < ticks[low].t - t ? low - 1 : low);
    }

    // Name what the pointer is on: a swing's dot, or the marks of one row. False when it is on neither.
    name(x, y) {
        const { events, swings } = this.data;
        const row = y < this.y(1) ? 0 : y > this.y(0) ? 1 : null;
        const away = (item) => (row === null ? Math.hypot(this.x(item.t) - x, this.y(item.after) - y) : Math.abs(this.x(item.t) - x));
        const near = (row === null ? swings : events.filter((e) => e.team === row)).filter((item) => away(item) <= REACH);
        if (!near.length) return false;
        const nearest = near.reduce((a, b) => (away(b) < away(a) ? b : a));
        this.show(null);
        if (row === null) {
            this.say([`${clock(nearest.t)}, big swing`, nearest.label], this.x(nearest.t), this.y(nearest.after) + 14);
            return true;
        }
        const together = near.filter((e) => Math.abs(this.x(e.t) - this.x(nearest.t)) <= 6).slice(0, 5); // marks that touch
        const [first, last] = [clock(together[0].t), clock(together[together.length - 1].t)];
        const lines = together.length === 1
            ? [first, `${this.names[row]} ${nearest.action}`]
            : [first === last ? first : `${first} to ${last}`, this.names[row], ...together.map((e) => `${clock(e.t)} ${e.action}`)];
        for (const event of together) this.marks[events.indexOf(event)].classList.add("named");
        this.say(lines, this.x(nearest.t), row ? null : this.y(1) + 6);
        return true;
    }

    show(index) {
        this.at = index;
        for (const mark of this.svg.querySelectorAll(".named")) mark.classList.remove("named");
        const tick = index === null ? null : this.data.ticks[index];
        this.tip.hidden = !tick;
        if (!this.cross) return;
        this.cross.setAttribute("visibility", tick ? "visible" : "hidden");
        if (!tick) return;
        const x = this.x(tick.t);
        this.cross.setAttribute("x1", x);
        this.cross.setAttribute("x2", x);
        const [amber, sapphire] = percents(tick.p);
        const near = this.data.events.filter((e) => Math.abs(e.t - tick.t) <= 5).slice(0, 5);
        const lines = [clock(tick.t), `${this.names[0]} ${amber}%, ${this.names[1]} ${sapphire}%`, ...near.map((e) => `${clock(e.t)} ${this.names[e.team]} ${e.action}`)];
        this.say(lines, x, tick.p >= 0.5 ? this.y(0.5) + 14 : TOP + 10); // on the empty side of the curve
    }

    // The label box: a small first line, the second in bold. Without a top it sits just above the bottom row.
    say(lines, x, top) {
        this.tip.hidden = false;
        this.tip.replaceChildren(...lines.map((line, i) => {
            const row = document.createElement(i === 1 ? "b" : "div");
            row.textContent = line;
            return row;
        }));
        this.tip.style.top = `${top ?? this.y(0) - this.tip.offsetHeight - 6}px`;
        const width = this.tip.offsetWidth;
        this.tip.style.left = `${Math.max(4, Math.min(this.width - width - 4, x + (x > this.width / 2 ? -width - 12 : 12)))}px`;
    }
}
