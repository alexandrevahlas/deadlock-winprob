import { Chart, delayedText, eventAction, favourite, heroText, matchText, minuteAgo, nightShiftNote } from "/chart.js";
/* global changeText, clock, isStill, listTitle, liveDial, loadNewPages, percents, showNow, swingDial -- from dial.js */

const SIDES = ["Amber", "Sapphire"];
const $ = (id) => document.getElementById(id);
const chart = new Chart($("chart"));
const live = liveDial();
$("dial").append(live);

let socket;
let match = null; // {header, ticks, events, swings, gaps, players, end, ...}
let teams = {}; // the teams that can be picked for a side: name -> logo file, "" without one
let icons = {}; // what fell -> its picture, for the small dials
let drawing = false;
let delay = 0; // the spoiler delay in use, in seconds

const teamName = (side) => match.header.teams?.[side] || SIDES[side];
const teamNames = () => [teamName(0), teamName(1)];
const teamLogos = () => [0, 1].map((side) => teams[match.header.teams?.[side]] ?? "");

// Text from the feed (Steam names) always goes through textContent.
function node(tag, text, className) {
    const out = document.createElement(tag);
    if (text !== undefined) out.textContent = text;
    if (className) out.className = className;
    return out;
}

const send = (cmd, fields = {}) => {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ cmd, ...fields }));
};

function connect() {
    socket = new WebSocket(`ws://${location.host}/ws`);
    socket.onopen = () => { $("offline").hidden = true; send("home"); };
    socket.onclose = () => { $("offline").hidden = false; setTimeout(connect, 2000); };
    socket.onmessage = (event) => receive(JSON.parse(event.data));
}

function receive(message) {
    if (message.type === "home") drawHome(message);
    else if (message.type === "pages") loadNewPages(message);
    else if (message.type === "teams" && match) { match.header.teams = message.names; closeHero(); scheduleDraw(); }
    else if (message.type === "delay") showDelay(message.delay_s);
    else if (message.type === "heroes" && match) showHeroes(message);
    else if (message.type === "stopping" && match) { match.header.stopping = true; scheduleDraw(); }
    else if (message.type === "session") {
        showDelay(message.delay_s);
        match = message.header && {
            header: message.header, ticks: [], events: [], swings: [], gaps: [], players: [], end: null, ratings: null, rejuv: null, feed: message.feed,
        };
        message.messages.forEach(apply);
        chart.picked = chart.at = null;
        scheduleDraw();
    } else if (message.type === "messages" && match) {
        message.messages.forEach(apply);
        scheduleDraw();
    }
}

function showDelay(seconds) {
    delay = seconds;
    scheduleDraw();
    if (document.activeElement !== $("delay")) $("delay").value = seconds;
}

function apply(m) {
    if (m.type === "tick") match.ticks.push({ t: m.t_s, p: m.p_team0, nightShift: m.pregame === true });
    else if (m.type === "event") {
        for (const item of m.items) {
            match.events.push({ t: m.t_s, team: item.team, what: item.what, action: eventAction(item) });
        }
    } else if (m.type === "swing") {
        // The message itself, with what the chart needs: its place, its team, and the text of its dot.
        match.swings.push({ ...m, t: m.t_s, start: m.start_s, team: m.card.team, get label() { return `${listTitle(m.card, teamNames())}, ${changeText(m, teamNames())}`; } });
    } else if (m.type === "gap") match.gaps.push({ from: m.from_s, to: m.to_s });
    else if (m.type === "roster") match.players = m.players;
    else if (m.type === "ratings") {
        match.ratings = m.applied;
        match.notPrivate = m.public === true;
    }
    else if (m.type === "mode") match.fed = m.mode;
    else if (m.type === "rejuv") match.rejuv = m;
    else if (m.type === "feed") match.feed = m;
    else if (m.type === "unsaved") match.unsaved = true;
    else if (m.type === "end") match.end = m;
}

function scheduleDraw() {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(() => { drawing = false; drawMatch(); });
}

function drawHome({ spectates_left: left, saved, teams: known, icons: pictures, threshold_pts: threshold }) {
    teams = known;
    icons = pictures;
    $("threshold").textContent = threshold;
    if (match) scheduleDraw();
    $("spectates").textContent = `${left} of 6 spectates left this hour`;
    $("saved-section").hidden = !saved.length;
    $("saved").replaceChildren(...saved.map((s) => {
        const item = node("li");
        const when = s.sample ? "Sample, comes with the viewer" : new Date(s.opened_at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
        const button = node("button", s.sample ? "Open" : "Reopen");
        button.onclick = () => { send("open_saved", { name: s.name }); scrollTo(0, 0); };
        item.append(node("span", `Match ${s.match_id}`), node("span", when, "quiet"), button);
        return item;
    }));
}

// Match page

function stateText({ header, ticks, end, feed }) {
    const last = ticks[ticks.length - 1];
    if (header.state === "error") return "Could not open";
    if (header.state === "confirm") return "Few spectates left";
    if (end?.winner != null) return `${teamName(end.winner)} won${last ? ` at ${clock(last.t)}` : ""}`;
    if (end) return last ? `Stopped at ${clock(last.t)}` : "Stopped";
    if (header.stopping) return last ? `Stopping, ${clock(last.t)}` : "Stopping"; // the held back part still comes
    if (!last) return header.state === "saved" ? "Nothing was saved" : delay > 0 ? "" : "Connecting";
    if (header.state === "saved") return `Saved up to ${clock(last.t)}`;
    return `${{ late: "Late", paused: "Paused" }[feed?.state] ?? "Live"}, ${clock(last.t)}`;
}

// The % on screen is an old one: the feed stopped, or is still sending what it missed.
function lateText({ header, end, feed }) {
    if (feed?.state !== "late" || end || header.stopping || header.state !== "live") return null;
    if (feed.silent_s) return `No new data for ${feed.silent_s} s`;
    return feed.behind_s ? `Catching up, ${feed.behind_s} s behind` : feed.why;
}

function waitingText({ state, stopping }, why) {
    if (stopping) return null;
    if (why) return why;
    if (delay > 0 && ["connecting", "live"].includes(state)) return delayedText(delay);
    return state === "live" ? "Waiting for the broadcast. A match that was just spectated can take a few minutes to start." : null;
}

function drawMatch() {
    $("followed-match").hidden = !match;
    document.body.classList.toggle("idle", !match);
    if (!match) return;
    const { header, ticks, end } = match;
    const last = ticks[ticks.length - 1];
    $("state").textContent = stateText(match);
    $("state").hidden = !!last || !$("state").textContent; // then it is on the frame of the dial
    $("facts").textContent = matchText({ ...header, fed: match.fed });
    $("stop").hidden = !!end || header.stopping || ["saved", "error", "confirm"].includes(header.state);
    const problem = header.error ?? end?.error ?? (last || end ? null : waitingText(header, match.feed?.why));
    $("problem").hidden = !problem;
    $("problem-text").textContent = problem ?? "";
    $("confirm").hidden = header.state !== "confirm";
    for (const id of ["chart-section", "swings-section"]) $(id).hidden = !last;
    $("now").hidden = !last;
    if (last) drawNow(last, ticks);
    drawTeams();
    chart.names = teamNames();
    $("rows").textContent = `Top row: ${teamName(0)}. Bottom row: ${teamName(1)}. Point at a mark or a dot to see what happened.`;
    chart.draw(match);
    drawMinutes(ticks);
    drawSwings();
    drawNotes(ticks);
}

function drawNow(last, ticks) {
    const [amber, sapphire] = percents(last.p);
    $("p0").textContent = `${amber}%`;
    $("p1").textContent = `${sapphire}%`;
    $("tab").textContent = stateText(match);
    $("dial").setAttribute("aria-label", `${teamName(0)} ${amber}%, ${teamName(1)} ${sapphire}%`);
    showNow(live, last.p, last.t);
    const before = minuteAgo(ticks);
    const change = before && Math.round(100 * (last.p - before.p));
    const late = lateText(match);
    $("now").classList.toggle("old", late !== null);
    $("trend").textContent = late ?? (before === null ? "" : change === 0 ? "Steady over the last minute"
        : `${teamName(change > 0 ? 0 : 1)} up ${Math.abs(change)} ${Math.abs(change) === 1 ? "point" : "points"} over the last minute`);
    drawRosters();
}

function face(hero) {
    const out = node("div", undefined, "face");
    const image = Object.assign(new Image(), { alt: "", src: `/portrait/${encodeURIComponent(hero)}` });
    image.onerror = () => out.replaceChildren(hero[0]);
    out.append(image);
    return out;
}

// The team name in the header is itself the picker.
function drawTeams() {
    for (const side of [0, 1]) {
        const picked = match.header.teams?.[side] ?? "";
        const names = [...new Set([...Object.keys(teams), picked])].filter(Boolean).sort((a, b) => a.localeCompare(b));
        const file = teams[picked];
        const select = $(`team${side}`);
        const drawn = JSON.stringify([names, picked, file]);
        if (select.dataset.drawn === drawn) continue; // an open list must not be rebuilt every second
        select.dataset.drawn = drawn;
        select.replaceChildren(new Option(SIDES[side], ""), ...names.map((name) => new Option(name, name)));
        select.value = picked;
        select.disabled = !names.length;
        $(`logo${side}`).replaceChildren();
        if (!file) continue;
        const logo = Object.assign(new Image(), { alt: "", src: `/assets/${encodeURIComponent(file)}` });
        logo.onerror = () => logo.remove(); // the name is enough
        $(`logo${side}`).append(logo);
    }
}

function drawRosters() {
    if (match.drawnPlayers === match.players) return; // keeps the portraits from reloading every second
    match.drawnPlayers = match.players;
    closeHero();
    for (const team of [0, 1]) {
        $(`roster${team}`).replaceChildren(...match.players.filter((p) => p.team === team).map((p) => {
            const item = node("li"), button = node("button");
            button.type = "button";
            button.disabled = true; // until the model's numbers for this hero are here
            button.title = [p.hero, p.name].filter(Boolean).join(", ");
            button.append(face(p.hero), node("b", p.hero), node("span", p.name));
            button.onclick = () => (button === openHero ? closeHero() : showHero(button, p));
            item.append(button);
            return item;
        }));
    }
    if (match.players.length === 12) send("heroes", { teams: heroesByTeam() });
}

const heroesByTeam = () => [0, 1].map((team) => match.players.filter((p) => p.team === team).map((p) => p.hero));

function showHeroes(message) {
    if (JSON.stringify(message.teams) !== JSON.stringify(heroesByTeam())) return; // of the match shown before
    match.heroes = message;
    for (const team of [0, 1]) {
        [...$(`roster${team}`).querySelectorAll("button")].forEach((button, i) => { button.disabled = !message.points[message.teams[team][i]]; });
    }
}

let openHero = null; // the button of the hero whose numbers are shown

function closeHero() {
    openHero?.setAttribute("aria-expanded", "false");
    openHero = null;
    $("hero").hidden = true;
}

// What the hero adds to its team by game time, and the team that all twelve favour.
function showHero(button, { hero, team }) {
    closeHero();
    openHero = button;
    button.setAttribute("aria-expanded", "true");
    const { minutes, points, together } = match.heroes;
    const longest = Math.max(...Object.values(points).flat().map(Math.abs));
    const head = node("tr");
    head.append(node("td"), Object.assign(node("th", hero), { colSpan: 2 }));
    if (together) head.append(node("th", "All 12 heroes"));
    const rows = minutes.map((minute, i) => {
        const row = node("tr"), value = points[hero][i], bar = node("i", undefined, value < 0 ? "minus" : "");
        bar.style.width = `${50 * Math.abs(value) / longest}%`;
        const track = node("td", undefined, "track");
        track.append(bar);
        row.append(node("td", `${minute} min`), track, node("td", heroText(value)));
        if (together) {
            const [name, percent] = favourite({ p: together[i], names: teamNames() }), total = node("td");
            total.append(node("span", name), ` ${percent}`);
            row.append(total);
        }
        return row;
    });
    const box = $("hero");
    box.className = `t${team}`;
    box.querySelector("table").replaceChildren(head, ...rows);
    box.hidden = false;
    const now = $("now").getBoundingClientRect(), at = button.getBoundingClientRect(), middle = (at.left + at.right) / 2 - now.left;
    const left = Math.max(0, Math.min(middle - box.offsetWidth / 2, now.width - box.offsetWidth));
    box.style.left = `${left}px`;
    box.style.top = `${at.bottom - now.top + 14}px`;
    box.style.setProperty("--tip", `${middle - left}px`);
}

function drawMinutes(ticks) {
    const head = node("tr");
    head.append(node("th", "Time"), node("th", teamName(0)), node("th", teamName(1)));
    const rows = ticks.filter((k, i) => k.t % 60 === 0 || i === ticks.length - 1).map((k) => {
        const row = node("tr");
        const [amber, sapphire] = percents(k.p);
        row.append(node("td", clock(k.t)), node("td", `${amber}%`), node("td", `${sapphire}%`));
        return row;
    });
    if ($("minutes").rows.length !== rows.length + 1 || rows.length) $("minutes").replaceChildren(head, ...rows);
}

function drawSwings() {
    $("no-swings").hidden = match.swings.length > 0;
    const drawn = [match.header.opened_at, match.swings.length, ...teamNames(), ...teamLogos(), Object.keys(icons).length].join("|");
    if ($("swings").dataset.drawn === drawn) return;
    $("swings").dataset.drawn = drawn;
    $("swings").replaceChildren(...match.swings.toReversed().map(drawSwing));
}

function drawSwing(swing) {
    const { card } = swing;
    const button = node("button");
    button.type = "button";
    button.title = "Show on the chart";
    button.onclick = () => chart.pick(swing);

    const head = node("div", undefined, "head");
    head.append(node("span", listTitle(card, teamNames()), "what"), " ", node("time", clock(swing.t)));
    const odds = node("div", changeText(swing, teamNames()), isStill(swing) ? "odds" : `odds t${card.team}`);

    const more = node("div", undefined, "swing-more");
    const why = node("p", undefined, "causes");
    card.top_causes.forEach(([cause, points], i) => why.append(i ? ", " : "", `${cause} `, node("b", `${points > 0 ? "+" : ""}${points}`)));
    const stats = node("div", undefined, "swing-stats");
    for (const { label, text } of card.stats) {
        const values = node("div", undefined, "num");
        text.forEach((value, team) => {
            const key = node("i", undefined, team ? "sapphire" : "amber");
            key.title = teamName(team);
            values.append(key, node("span", value));
        });
        const stat = node("div", label);
        stat.append(values);
        stats.append(stat);
    }
    more.append(why, stats);
    const body = node("div", undefined, "body");
    body.append(head, odds, more);
    button.append(swingDial(swing, { icons, team_logos: teamLogos() }), body);
    const item = node("li");
    item.append(button);
    return item;
}

function drawNotes(ticks) {
    const { header, ratings, rejuv } = match;
    const notes = [];
    const now = ticks[ticks.length - 1]?.t;
    // A match saved by an older version has one buff, of the team that claimed it.
    const buffs = rejuv ? rejuv.buffs ?? [0, 1].map((team) => (team === rejuv.claimed_by ? rejuv : null)) : [];
    const running = buffs.flatMap((buff, team) => (buff?.window_end_s > now ? `until ${clock(buff.window_end_s)} for ${teamName(team)}` : []));
    if (running.length) notes.push(`Rejuvenators picked up: ${teamName(0)} ${rejuv.pickups[0]}, ${teamName(1)} ${rejuv.pickups[1]}. The buff lasts ${running.join(" and ")}.`);
    if (match.unsaved) notes.push("This match is no longer saved: its file could not be written.");
    if (header.ratings_note) notes.push(header.ratings_note);
    if (header.ratings) notes.push(nightShiftNote({ on: ratings, notPrivate: match.notPrivate }));
    if (ticks.length && ticks[0].t > 5) notes.push(`Joined at ${clock(ticks[0].t)}. Mid Boss and Base Guardian kills before that are not known.`);
    $("notes").replaceChildren(...notes.map((text) => node("li", text)));
}

// Controls

$("open-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const id = $("open-id").value.match(/\d{6,}/); // also finds the id in a pasted link
    if (!id) return $("open-id").select();
    if (!$("delay").reportValidity()) return;
    sendDelay(); // also when it was typed without pressing Set
    send("open", { match_id: Number(id[0]), pregame: $("open-ratings").checked });
});
const sendDelay = () => send("delay", { value: Number($("delay").value) });
$("confirm").addEventListener("click", () => {
    send("open", { match_id: match.header.match_id, pregame: match.header.asked_ratings, confirmed: true });
});
$("delay-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendDelay();
    $("delay").blur();
});
for (const side of [0, 1]) {
    $(`team${side}`).addEventListener("change", () => {
        const names = [0, 1].map((other) => $(`team${other}`).value);
        if (names[0] === names[1]) names[1 - side] = ""; // the team changed sides
        send("teams", { names });
    });
}
$("stop").addEventListener("click", () => send("stop"));
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeHero(); });
document.addEventListener("click", (event) => { if (!event.target.closest(".roster button, #hero")) closeHero(); });
addEventListener("resize", closeHero); // it hangs from its portrait
setInterval(() => { if (!document.hidden) send("home"); }, 60000);
connect();
