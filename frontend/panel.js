// The server says what happened to each card and whether the feed is alive, so every panel says the same.
const swingsList = document.getElementById("swings");
const curve = document.getElementById("curve");
const feed = document.getElementById("feed");
const live = liveDial();
document.getElementById("dial").replaceChildren(live);
let socket = null;
let settings = null;
let ticks = [];
let swings = [];
let cardStates = {};  // swing id -> what the server says happened to the card
let shownSwings = new Map();  // swing id -> its part of the page that changes: see renderState
let sure = null;  // the old card whose send button was pressed once
let lastRejuv = null;
let lastUrn = null;
let events = [];
let gaps = [];  // the parts of the match that never came
let teams = {};  // registered teams: name -> logo file, "" without one
let teamsOpened = false;

function send(cmd, value) {
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({cmd, value}));
}

function names() {
    return settings ? settings.team_names : ["Amber", "Sapphire"];
}

let curveQueued = false;

function drawCurve() {
    // At most one drawing per frame: a panel that connects late gets the whole game at once.
    if (curveQueued) return;
    curveQueued = true;
    requestAnimationFrame(() => {
        curveQueued = false;
        paintCurve();
    });
}

function paintCurve() {
    const w = curve.clientWidth, h = curve.clientHeight, scale = window.devicePixelRatio || 1;
    curve.width = w * scale;
    curve.height = h * scale;
    const ctx = curve.getContext("2d");
    ctx.scale(scale, scale);
    const color = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();
    const left = 46, right = w - 52, top = 10, bottom = h - 26;  // room for the % and minute labels
    const y = (p) => bottom - p * (bottom - top);
    ctx.font = "12px Poppins, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (const [p, label] of [[1, "100%"], [0.75, "75%"], [0.5, "Even"], [0.25, "75%"], [0, "100%"]]) {
        ctx.fillStyle = color(p === 0.5 ? "--edge" : "--grid");
        ctx.fillRect(left, y(p), right - left, 1);
        ctx.fillStyle = color("--ink-soft");
        ctx.fillText(label, left - 8, y(p));
    }
    if (ticks.length < 2) return;
    const t0 = ticks[0].t_s, t1 = ticks[ticks.length - 1].t_s;
    const x = (t) => left + (t1 === t0 ? 0 : (t - t0) / (t1 - t0) * (right - left));
    ctx.textAlign = "center";
    for (let t = Math.ceil(t0 / 300) * 300; t <= t1; t += 300) {
        if (x(t) > left + 16 && x(t) < right - 16) ctx.fillText(clock(t), x(t), h - 10);
    }
    ctx.fillStyle = color("--grid");
    for (const gap of gaps) ctx.fillRect(x(gap.from_s), top, Math.min(x(gap.to_s), right) - x(gap.from_s), bottom - top);
    // Team0's %, in the color of the team that is ahead: the same line drawn in each half.
    const line = new Path2D(), area = new Path2D();
    area.moveTo(x(t0), y(0.5));
    ticks.forEach((tick, i) => {
        const before = ticks[i - 1];
        const cut = i > 0 && gaps.some((gap) => gap.from_s < tick.t_s && gap.to_s > before.t_s);
        if (cut) {
            area.lineTo(x(before.t_s), y(0.5));
            area.moveTo(x(tick.t_s), y(0.5));
        }
        if (i === 0 || cut) line.moveTo(x(tick.t_s), y(tick.p_team0));
        else line.lineTo(x(tick.t_s), y(tick.p_team0));
        area.lineTo(x(tick.t_s), y(tick.p_team0));
    });
    area.lineTo(x(t1), y(0.5));
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    for (const [team, from, to] of [["--team0", top - 4, y(0.5)], ["--team1", y(0.5), bottom + 4]]) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(left, from, right - left, to - from);
        ctx.clip();
        ctx.fillStyle = ctx.strokeStyle = color(team);
        ctx.globalAlpha = 0.16;
        ctx.fill(area);
        ctx.globalAlpha = 1;
        ctx.stroke(line);
        ctx.restore();
    }
    const dot = (t, p, team, r) => {
        ctx.beginPath();
        ctx.arc(x(t), y(p), r, 0, 2 * Math.PI);
        ctx.fillStyle = color("--team" + team);
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = color("--raised");
        ctx.stroke();
    };
    for (const swing of swings) dot(swing.t_s, swing.after, swing.card.team, swing.held ? 3.5 : 6);
    const last = ticks[ticks.length - 1], ahead = last.p_team0 >= 0.5 ? 0 : 1;
    dot(last.t_s, last.p_team0, ahead, 6);
    ctx.font = "700 20px 'Barlow Condensed', sans-serif";
    ctx.textAlign = "left";
    ctx.fillStyle = color("--ink");
    ctx.fillText(percents(last.p_team0)[ahead] + "%", right + 11, y(last.p_team0));
}

window.addEventListener("resize", drawCurve);
// A canvas does not wait for its fonts: draw again once they are in.
Promise.all(["12px Poppins", "700 20px 'Barlow Condensed'"].map((font) => document.fonts.load(font))).then(drawCurve);

function renderProb() {
    const last = ticks[ticks.length - 1];
    if (!last) return;
    percents(last.p_team0).forEach((p, team) => { document.getElementById("p" + team).textContent = p + "%"; });
    showNow(live, last.p_team0, last.t_s);
}

function renderFeed({state, silent_s, behind_s, on_stream, why}, error) {
    const behind = silent_s ? "No new data for " + silent_s + " s" : behind_s ? "Catching up, " + behind_s + " s behind" : "";
    const silent = "no new data for " + silent_s + " s";
    feed.textContent = {
        waiting: why || "Waiting for the game",
        late: [behind && behind + (on_stream ? "" : ", the stream does not show it"), why].filter(Boolean).join(". "),
        paused: "Game paused" + (silent_s ? ", " + silent : ""),
        ended: error || "Game over",
    }[state] ?? "";
    feed.className = state === "ended" && error ? "late" : state;
    const now = document.getElementById("now");
    now.classList.toggle("old", state === "late" || (state === "ended" && !!error));
    const tab = ({late: "late", paused: "paused", ended: error ? "lost" : "over"}[state] ?? "live") + ", no stream delay";
    document.getElementById("tab").textContent = tab;
    now.setAttribute("aria-label", "Win probability, " + tab);
}

function renderOverlays(open) {
    const line = document.getElementById("overlays");
    line.textContent = "The overlay is open in " + open + (open === 1 ? " place" : " places");
    line.classList.toggle("none", open === 0);  // the cards go nowhere
}

function buffText(buff, now) {
    if (now >= buff.window_end_s) return "buff over";
    return "buff " + clock(buff.window_end_s - now) + " left, " + buff.revives_left + (buff.revives_left === 1 ? " revive left" : " revives left");
}

const MID_BOSS_FROM_S = 60, URN_FROM_S = 600;  // none can come before

function noneSeen(what, yet, from_s) {
    // One that came before the first second, or in a hole of the feed, was missed.
    const since = gaps.length ? gaps[gaps.length - 1].to_s : ticks.length ? ticks[0].t_s : 0;
    return since < from_s ? yet : "no " + what + " seen since " + clock(since);
}

function renderRejuv() {
    if (!lastRejuv) {
        document.getElementById("rejuv").textContent = noneSeen("Mid Boss", "no Mid Boss yet", MID_BOSS_FROM_S);
        return;
    }
    const last = ticks[ticks.length - 1];
    if (!last) return;
    const lines = lastRejuv.buffs.flatMap((buff, team) => (buff ? [teamLine(team, ": " + buffText(buff, last.t_s))] : []));
    const none = lastRejuv.pickups.some(Boolean)
        ? "Rejuvenator picked up, time left not known"
        : "Mid Boss down, no Rejuvenator picked up yet";
    document.getElementById("rejuv").replaceChildren(...(lines.length ? lines : [none]));
}

function teamLine(team, text) {
    const line = element("div");
    line.append(element("b", "t" + team, names()[team]), text);
    return line;
}

function renderMissed() {
    const missed = gaps.filter((gap) => gap.to_s > gap.from_s + 1);  // not a new connection that skipped no second
    const last = missed.pop(), before = missed.length === 1 ? ", and 1 part before it" : ", and " + missed.length + " parts before it";
    document.getElementById("missed").textContent = !last ? "" : clock(last.from_s) + " to " + clock(last.to_s) + " was missed"
        + (missed.length ? before : "") + ": a Mid Boss or a Rejuvenator then is not counted.";
}

function urnText(urn) {
    if (!urn) return noneSeen("urn", "no urn picked up yet", URN_FROM_S);
    if (urn.team === null) return "the urn ran out of time at " + clock(urn.returned_s) + ", no souls";
    const team = names()[urn.team];
    return urn.returned_s === null
        ? team + " carrying since " + clock(urn.t_s)
        : team + " returned it at " + clock(urn.returned_s) + ", +" + urn.souls + " souls";
}

function renderUrn() {
    document.getElementById("urn").textContent = urnText(lastUrn);
}

function addGap(gap) {
    if (gap.to_s <= gap.from_s) return;  // the feed came back in the same second, in a pause: nothing was missed
    gaps.push(gap);
    if (lastUrn && lastUrn.returned_s === null) lastUrn = null;  // it may have been returned in the hole
    renderMissed();
    renderRejuv();
    renderUrn();
    drawCurve();
}

// Swings

const NOT_SHOWN = {"no overlay": "no overlay page was open", "odds line": "the overlay had the odds line", "small dial": "the overlay had the small dial"};
const HELD = {
    laning: "before the end of lanes", cooldown: "too soon after another card",
    "in Rejuv push": "during the buff", "in Rift": "covered by the rift card",
    "told by the Mid Boss card": "the Mid Boss card told it", "told by the base defense card": "the base defense card told it",
};

function ageText(seconds) {
    return seconds < 60 ? seconds + " s old" : Math.floor(seconds / 60) + " min old";
}

function stateText(swing, card) {
    if (swing.held === "no objective") return "Panel only: no objective for " + names()[swing.card.team];
    if (swing.held) return "Held: " + (HELD[swing.held] ?? swing.held);
    if (!card) return "";
    return {
        waiting: card.fresh_s ? "Fresh for " + card.fresh_s + " s" : "Waiting, " + ageText(card.age_s),
        queued: "Goes out in " + card.in_s + " s",
        "on air": "On air",
        aired: "Aired at " + clock(card.game_s),
        "not shown": "Not shown: " + NOT_SHOWN[card.why],
        dropped: "Dropped",
        "not sent": "Not sent: the game is over",
    }[card.state];
}

function sendButtons(swing, fresh) {
    const go = element("button", fresh ? "main" : "", sure === swing.id ? "Old numbers, send anyway?" : "Send to stream");
    const drop = element("button", "", "Drop");
    go.onclick = () => {
        if (fresh || sure === swing.id) return send("send", swing.id);
        sure = swing.id;
        go.textContent = "Old numbers, send anyway?";
    };
    drop.onclick = () => send("drop", swing.id);
    return [drop, go];
}

function renderState(swing) {
    // The buttons are made again only when their kind changes, never by a countdown: one of them may be under the pointer.
    const card = swing.held ? null : cardStates[swing.id], row = shownSwings.get(swing.id);
    const kind = swing.held ? "held" : !card ? "" : card.state === "waiting" && card.fresh_s ? "fresh" : card.state.replace(" ", "-");
    row.state.textContent = stateText(swing, card);
    if (row.kind === kind) return;
    row.kind = kind;
    row.li.className = kind;
    row.buttons.replaceChildren(...(kind === "fresh" || kind === "waiting" ? sendButtons(swing, kind === "fresh") : []));
}

function creditLine({team, text, pickups}) {
    const line = element("div", "credit");
    if (pickups) line.append(text + " ", element("b", "t0", pickups[0]), "-", element("b", "t1", pickups[1]));
    else line.append(element("b", "t" + team, names()[team]), " " + text);
    return line;
}

function renderSwing(swing) {
    const li = element("li"), body = element("div", "body"), head = element("div", "head"), foot = element("div", "foot");
    head.append(element("span", "what", listTitle(swing.card, names())), " ", element("time", "", clock(swing.t_s)));
    const state = element("span", "state"), buttons = element("span", "buttons");
    foot.append(state, buttons);
    body.append(head, ...(swing.card.credit ? [creditLine(swing.card.credit)] : []));
    body.append(element("div", "odds" + (isStill(swing) ? "" : " t" + swing.card.team), changeText(swing, names())));
    body.append(element("div", "causes", swing.card.top_causes.map(([cause, pts]) => cause + " " + (pts > 0 ? "+" : "") + pts.toFixed(1)).join(", ")), foot);
    li.append(element("div", "frame"), swingDial(swing, settings), body);
    shownSwings.set(swing.id, {li, state, buttons, kind: null});
    renderState(swing);
    return li;
}

function renderSwings() {
    if (!settings) return;
    shownSwings.clear();
    swingsList.replaceChildren(...swings.map(renderSwing).reverse());
}

function renderTimeline() {
    document.getElementById("timeline").replaceChildren(...events.slice(-40).reverse().map((event) => {
        const li = element("li"), what = element("span"), moved = 100 * (event.p_after - event.p_before);
        event.items.forEach((item, i) => what.append(i ? ", " : "", element("b", "t" + item.team, names()[item.team]), " " + (item.count > 1 ? item.count + " " : "") + item.what));
        li.append(element("time", "", clock(event.t_s)), what, element("span", "moved", (moved >= 0 ? "+" : "") + moved.toFixed(1)));
        return li;
    }));
}

for (const button of document.querySelectorAll("button.note")) {
    button.onclick = () => send("note", {kind: button.dataset.kind, text: document.getElementById("note-text").value});
}
document.getElementById("save-note").onclick = () => {
    send("note", {kind: "text", text: document.getElementById("note-text").value});
};

function noteAnswered(message) {
    // The typed text leaves its box only once it is saved, and only if nothing else was typed since.
    const box = document.getElementById("note-text"), status = document.getElementById("note-saved");
    if (message.error) status.textContent = "not saved: " + message.error;
    else status.textContent = "saved: " + message.kind + " at " + clock(message.game_s || 0);
    if (!message.error && message.kind === "text" && box.value === message.text) box.value = "";
}

function addWarning(text) {
    const line = document.createElement("p");
    line.textContent = text;
    document.getElementById("warnings").append(line);
}

document.getElementById("sync").onclick = () => send("sync", document.getElementById("stream-clock").value);

function renderSync(message) {
    if (message.error) {
        document.getElementById("sync-result").textContent = "Not synced: " + message.error;
        return;
    }
    const s = Math.round(message.offset_s);
    document.getElementById("sync-result").textContent = s >= 0
        ? "feed is " + s + " s behind stream"
        : "feed is " + (-s) + " s ahead of stream: set the delay to " + Math.round(message.suggested_delay_s) + " s";
}

function fillLogo(slot, file) {
    // The space stays without a logo file, so the page does not move when one is added.
    const img = document.createElement("img");
    if (file) img.src = "/assets/" + encodeURIComponent(file);
    img.alt = "";
    img.onerror = () => slot.replaceChildren();
    slot.replaceChildren(...(file ? [img] : []));
}

function renderLogos() {
    for (const slot of document.querySelectorAll(".logo[data-team]")) fillLogo(slot, settings.team_logos[slot.dataset.team]);
}

function registeredTeams() {
    return Object.keys(teams).sort((a, b) => a.localeCompare(b));
}

function renderPicks() {
    // The dropdown shows the team on that side, or "pick a team" when its name was typed by hand.
    const registered = registeredTeams();
    for (const pick of document.querySelectorAll(".pick")) {
        const current = names()[pick.dataset.team];
        pick.replaceChildren(new Option("pick a team", ""), ...registered.map((name) => new Option(name, name)));
        pick.value = registered.includes(current) ? current : "";
        pick.disabled = registered.length === 0;
    }
}

function teamsChanged(message) {
    teams = message.teams;
    renderPicks();
}

function renderSettings() {
    // The team form opens by itself once, when no team is set yet.
    if (!teamsOpened && settings.team_names.join() === "Amber,Sapphire") document.getElementById("teams").open = true;
    teamsOpened = true;
    renderLogos();
    renderPicks();
    for (const input of document.querySelectorAll("input[name=mode]")) input.checked = input.value === settings.mode;
    for (const input of document.querySelectorAll("input[name=display]")) input.checked = input.value === settings.display;
    const delay = document.getElementById("delay");
    if (document.activeElement !== delay) delay.value = settings.delay_s;
    document.getElementById("overlay-rejuv").checked = settings.overlay_rejuv;
    document.getElementById("timeline-team").textContent = settings.team_names[0];
    renderTimeline();
    renderSwings();
    renderRejuv();
    for (const i of [0, 1]) {
        document.getElementById("team" + i).textContent = settings.team_names[i];
        const input = document.getElementById("name" + i);
        if (document.activeElement !== input) input.value = settings.team_names[i];
    }
}

for (const input of document.querySelectorAll("input[name=mode]")) input.onchange = () => send("mode", input.value);
for (const input of document.querySelectorAll("input[name=display]")) input.onchange = () => send("display", input.value);
document.getElementById("delay").onchange = (e) => {
    const value = e.target.value.trim() === "" ? NaN : Number(e.target.value);
    if (Number.isFinite(value) && value >= 0) send("delay", value);
    else e.target.value = settings.delay_s;
};
document.getElementById("overlay-rejuv").onchange = (e) => send("overlay_rejuv", e.target.checked);
for (const pick of document.querySelectorAll(".pick")) {
    pick.onchange = () => pick.value && send("pick_team", {side: Number(pick.dataset.team), name: pick.value});
}
document.getElementById("swap").onclick = document.getElementById("swap-sides").onclick = () => send("swap_sides");
document.getElementById("keep-sides").onclick = () => send("keep_sides");

function renderSides(text, wrongTeams = false) {
    document.getElementById("sides").hidden = !text;
    document.getElementById("swap-sides").hidden = wrongTeams;
    document.getElementById("sides-text").textContent = text;
}

document.getElementById("save-names").onclick = () =>
    send("names", [document.getElementById("name0").value, document.getElementById("name1").value]);

let feedError = "";

function clearGame() {
    ticks = []; swings = []; events = []; gaps = []; cardStates = {}; lastRejuv = lastUrn = null;
    for (const id of ["p0", "p1", "warnings", "sync-result", "note-saved"]) document.getElementById(id).replaceChildren();
    turn(live, 0.5, 0.5);
    live.querySelector("time").textContent = " ";
    renderFeed({state: "waiting"}, "");
    renderSides("");
    document.getElementById("feed-clock").textContent = clock(0);
    document.getElementById("pregame").textContent = "Night Shift odds off";
    renderMissed();
    renderRejuv();
    renderUrn();
    renderSwings();
    renderTimeline();
    drawCurve();
}

function offline(yes) {
    document.getElementById("offline").hidden = !yes;
    document.body.classList.toggle("offline", yes);
}

function connect() {
    socket = new WebSocket("ws://" + location.host + "/panel");
    socket.onopen = () => {
        offline(false);
        clearGame();  // the server sends the whole game again, or knows only the next one
    };
    socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === "settings") { settings = message; renderSettings(); }
        else if (message.type === "pages") loadNewPages(message);
        else if (message.type === "tick") {
            ticks.push(message); renderProb(); renderRejuv(); renderUrn(); drawCurve();
            document.getElementById("pregame").textContent = message.pregame ? "Night Shift odds on" : "Night Shift odds off";
            document.getElementById("feed-clock").textContent = clock(message.t_s);
        }
        else if (message.type === "status") {
            cardStates = message.cards;
            renderOverlays(message.overlays);
            swings.forEach(renderState);
            renderFeed(message.feed, feedError);
        }
        else if (message.type === "reset") clearGame();  // another match takes the place of this one
        else if (message.type === "teams") teamsChanged(message);
        else if (message.type === "sync") renderSync(message);
        else if (message.type === "note") noteAnswered(message);
        else if (message.type === "warning") addWarning(message.text);
        else if (message.type === "rejuv") { lastRejuv = message; renderRejuv(); }
        else if (message.type === "urn") { lastUrn = message; renderUrn(); }
        else if (message.type === "gap") addGap(message);
        else if (message.type === "sides") renderSides(message.text, message.wrong_teams);
        else if (message.type === "event") { events.push(message); renderTimeline(); }
        else if (message.type === "swing") { swings.push(message); swingsList.prepend(renderSwing(message)); drawCurve(); }
        else if (message.type === "end") { feedError = message.error || ""; renderFeed({state: "ended"}, feedError); }
    };
    socket.onclose = () => {
        offline(true);
        setTimeout(connect, 1000);
    };
}

clearGame();
connect();
