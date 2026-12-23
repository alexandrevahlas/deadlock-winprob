// The start page: the match, the teams, the delay and the overlay. Only the open button can use a new match.
const byId = (id) => document.getElementById(id);
const ADD = "\n";  // no team has this name
const MAX_LOGO_BYTES = 2000000;  // the server refuses a larger one too
const LINK = "http://localhost:" + location.port + "/overlay.html";

let socket = null, last = null;
let settings = null, match = null, status = null, teams = {};
let next = null;  // the teams picked for the next match, null as long as they stay
let updated = false, reload = false;  // after an update this page loads its new files, once the program is back
let form = null;  // the open team form: {pick, side, from, saving}

function send(message) {
    if (["open", "stop", "again"].includes(message.cmd)) last = message;
    socket.send(JSON.stringify(message));
}

function say(id, text) {
    byId(id).textContent = text;
    byId(id).hidden = !text;
}

function fillLogo(slot, source) {
    const img = element("img");
    img.alt = "";
    img.onerror = () => img.isConnected && fillLogo(slot, "");
    if (source) img.src = source;
    slot.replaceChildren(...(source ? [img] : ["no logo"]));
    slot.classList.toggle("none", !source);
}

const asset = (file) => (file ? "/assets/" + encodeURIComponent(file) : "");

// The match

const picked = () => (playing() && next ? {teams: next} : {});
const playing = () => match !== null && ["live", "ended", "lost"].includes(match.state);

function openMatch() {
    const text = byId("match").value.trim();
    const valid = /^\d+$/.test(text) && Number(text) > 0;
    say("match-error", valid ? "" : "Type the match id, a number.");
    if (!valid) return;
    send({cmd: "open", match_id: Number(text), night_shift: byId("night-shift").checked, ...picked(), confirmed: []});
}

function renderMatch() {
    const on = playing(), opening = match.opening, busy = on || !!opening;
    const place = on ? byId("next-form") : document.querySelector(".middle");
    if (byId("open-form").parentElement !== place) place.prepend(byId("open-form"));
    byId("now").hidden = !on;
    renderTab();
    byId("open").textContent = on ? "Switch" : "Open the match";
    byId("state").textContent = on ? "Match " + match.match_id : "";
    byId("night-shift-says").textContent = on && match.night_shift ? "Night Shift game " + match.night_shift[0].toLowerCase() + match.night_shift.slice(1) : "";
    byId("night-shift-says").classList.toggle("on", (match.night_shift ?? "").startsWith("On"));
    byId("again").hidden = match.state !== "lost";
    byId("open-panel").hidden = !on;
    byId("open-panel").classList.toggle("main", match.state !== "lost");
    byId("open-viewer").hidden = !on || !match.viewer;
    byId("stop").hidden = !busy && match.state !== "sample";
    byId("match-title").textContent = on ? "Next match" : "This match";
    byId("next-row").hidden = byId("next-team-row").hidden = !on;
    byId("night-shift").checked = match.night_shift_on ?? byId("night-shift").checked;
    // What goes with the match that opens was sent with the click.
    for (const id of ["next0", "next1", "next-swap", "next-teams"]) byId(id).disabled = !!opening;
    byId("save-team").disabled = !!opening && !!form?.forNext;
    byId("night-shift").disabled = byId("test-card").disabled = byId("sample").disabled = busy;
    byId("night-shift-locked").hidden = !busy;
    byId("match-clock").hidden = match.state !== "live";
    byId("delay-help").textContent = match.state === "live" ? "Type a time, press Match when the stream shows it." : "Behind Valve's feed, not the game.";
    byId("viewer").hidden = !match.viewer;
    byId("viewer-off").hidden = match.viewer;
    byId("viewer").href = byId("open-viewer").href = "http://localhost:" + match.viewer_port + "/";
    renderAlerts();
}

function renderTab() {
    const live = {waiting: "Waiting for the game", late: "Late", paused: "Paused"}[status?.feed] ?? "Live";
    byId("tab").textContent = match.opening ? "Opening " + match.opening : {live, ended: "The match is over", lost: "The feed is lost", sample: "Recorded match"}[match.state] ?? "Next match";
    byId("clock").classList.toggle("old", match.state === "live" && live === "Late");
}

function otherMatch(id) {
    next = null;
    if (form) form.forNext = false;  // that match is here, or none is on stream
    const field = byId("match");
    if (field.value.trim() === String(id)) field.value = "";  // Switch must not open it again
    if (id === null && match?.state === "live" && !field.value) field.value = match.match_id;  // stopped to open it again
    byId("next-picks").hidden = true;
    byId("next-teams").hidden = false;
    byId("clock").textContent = byId("stream-clock").value = "";
    say("ahead", "");
    say("delay-error", "");
}

function renderAlerts() {
    const lines = [settings?.warning, match?.why, match?.error, ...(match?.warnings ?? [])].filter(Boolean);
    byId("alerts").replaceChildren(...lines.map((text) => element("p", "alert", text)));
}

function renderStatus() {
    byId("cost").textContent = "Uses 1 new match" + (status.spectates_left === null ? "." : ", " + status.spectates_left + " left this hour.");
    byId("overlays").textContent = "The overlay is open in " + status.overlays + (status.overlays === 1 ? " place." : " places.");
    byId("overlays").classList.toggle("none", status.overlays === 0);
    byId("test-card").textContent = status.test_card ? "Hide the test card" : "Show a test card";
    if (match) renderTab();
}

// The teams

function options(select, name) {
    const names = Object.keys(teams).sort((a, b) => a.localeCompare(b));
    const all = names.includes(name) ? names : [name, ...names];
    select.replaceChildren(...all.map((n) => new Option(n, n)), new Option("Add a team", ADD));
    select.value = name;
    select.classList.toggle("long", name.length > 14);
}

function renderTeams() {
    if (!settings) return;
    settings.team_names.forEach((name, side) => {
        options(byId("team" + side), name);
        fillLogo(byId("side" + side).querySelector(".logo"), asset(settings.team_logos[side]));
    });
    const names = next ?? settings.team_names;
    names.forEach((name, side) => options(byId("next" + side), name));
    byId("next-names").replaceChildren(element("span", "t0", names[0]), ", ", element("span", "t1", names[1]), ". On stream once you press Switch.");
}

function use(side, name, forNext) {
    if (forNext) {
        next = [...(next ?? settings.team_names)];
        next[side] = name;
        renderTeams();
    } else send({cmd: "pick_team", value: {side, name}});
}

for (const side of [0, 1]) {
    for (const [id, forNext] of [["team" + side, false], ["next" + side, true]]) {
        byId(id).onchange = (event) => {
            if (event.target.value === ADD) {
                renderTeams();
                openForm(side, forNext);
            } else use(side, event.target.value, forNext);
        };
    }
}
byId("next-teams").onclick = () => { byId("next-picks").hidden = false; byId("next-teams").hidden = true; };
byId("next-swap").onclick = () => { next = [...(next ?? settings.team_names)].reverse(); renderTeams(); };

function openForm(side, forNext) {
    form = {side, forNext, saving: ""};
    byId("team-name").value = byId("team-logo").value = "";
    say("team-status", "");
    // In the place of the team it is for. For the next match, below: that place is the team on stream.
    for (const s of [0, 1]) byId("side" + s).classList.toggle("adding", s === side && !forNext);
    if (forNext) byId("sides").after(byId("team-form"));
    else byId("side" + side).append(byId("team-form"));
    byId("team-form").hidden = false;
    renderForm();
    byId("team-name").focus();
}

function closeForm() {
    form = null;
    byId("team-form").hidden = true;
    for (const side of [0, 1]) byId("side" + side).classList.remove("adding");
}

async function base64(file) {
    let text = "";
    for (const byte of new Uint8Array(await file.arrayBuffer())) text += String.fromCharCode(byte);
    return btoa(text);
}

async function renderForm() {
    const name = byId("team-name").value.trim(), file = byId("team-logo").files[0];
    byId("remove-team").hidden = !(name in teams);
    byId("file-name").textContent = file ? file.name : "";
    byId("choose").textContent = file || teams[name] ? "Choose another picture" : "Choose a picture";
    if (!file) return fillLogo(byId("preview"), asset(teams[name]));
    if (file.size > MAX_LOGO_BYTES) return fillLogo(byId("preview"), "");
    fillLogo(byId("preview"), "data:" + file.type + ";base64," + await base64(file));
}

async function saveTeam() {
    const name = byId("team-name").value.trim(), file = byId("team-logo").files[0];
    if (!name) return say("team-status", "a team needs a name");
    if (file && file.size > MAX_LOGO_BYTES) return say("team-status", "a logo must be a file of up to 2 MB");
    form.saving = name;
    send({cmd: "add_team", value: file ? {name, file: file.name, data: await base64(file)} : {name}});
}

function teamsChanged(message) {
    // Every page gets this message; only the one that asked closes its form or shows the error.
    teams = message.teams;
    renderTeams();
    if (!form?.saving) return;
    if (message.error) say("team-status", message.error);
    else if (form.saving in teams) {
        use(form.side, form.saving, form.forNext);
        closeForm();
    }
}

byId("team-name").oninput = byId("team-logo").onchange = renderForm;
byId("save-team").onclick = saveTeam;
byId("cancel-team").onclick = closeForm;
byId("remove-team").onclick = () => {
    send({cmd: "remove_team", value: byId("team-name").value.trim()});
    closeForm();
};

// The settings and the overlay

function renderSettings() {
    if (document.activeElement !== byId("delay")) byId("delay").value = settings.delay_s;
    byId("cards-row").hidden = settings.mode !== "manual" && settings.display === "cards" && !settings.overlay_rejuv;  // as usual
    byId("cards").textContent = [
        settings.mode === "manual" ? "Cards wait for a click on the panel" : "Cards go out by themselves",
        {odds: "the overlay has the odds line and no cards", dial: "the overlay has the small dial and no cards"}[settings.display], settings.overlay_rejuv ? "with the Rejuv buff on overlay" : "",
    ].filter(Boolean).join(", ") + ".";
    if (settings.delay_s > 0) say("ahead", "");
    renderTeams();
    renderAlerts();
}

function clockMatched(message) {
    say("delay-error", message.error);
    if (message.error) return;
    byId("stream-clock").value = "";
    say("ahead", message.ahead_s ? "The stream is " + message.ahead_s + " s ahead of the feed: cards come late." : "");
}

byId("match-now").onclick = () => send({cmd: "match_clock", value: byId("stream-clock").value.trim()});
byId("delay").onchange = (event) => {
    const text = event.target.value.trim(), value = Number(text), valid = text !== "" && value >= 0 && value <= 600;
    say("delay-error", valid ? "" : "Type a number from 0 to 600.");
    if (valid) send({cmd: "delay", value});
};
byId("copy").href = LINK + "?layer-name=Win%20probability&layer-width=1920&layer-height=1080";
byId("copy").onclick = async (event) => {
    event.preventDefault();  // a link, so that it can be dragged into OBS
    try {
        await navigator.clipboard.writeText(LINK);
        say("copied", "Copied: " + LINK);
    } catch {
        say("copied", "Copy this link: " + LINK);
    }
};

// The public matches

function showPublic(message) {
    byId("public-list").hidden = false;
    say("public-error", message.error);
    byId("public-matches").replaceChildren(...message.matches.map((m) => {
        const li = element("li"), lines = element("div"), button = element("button", "", "Use");
        lines.append(...m.teams.map((heroes, t) => element("span", "t" + t, heroes.join(", "))));
        button.onclick = () => {
            byId("match").value = m.match_id;
            byId("public-list").hidden = true;
        };
        const kind = element("p");
        kind.append(element("b", "", m.mode), element("span", "", m.minutes + " min in"));
        li.append(kind, lines, button);
        return li;
    }));
}

// What is missing before a live match

function showSetup(lines) {
    byId("setup").replaceChildren(...lines.map((line) => {
        const row = element("div", "notice"), button = element(line.link ? "a" : "button", line.link ? "button main" : "main", line.button);
        button.id = "setup-" + line.id;
        if (line.link) Object.assign(button, {href: line.link, target: "_blank"});
        else button.onclick = () => send({cmd: "setup", value: line.id});
        row.append(element("p", "", line.text), ...(line.button ? [button] : []));
        return row;
    }));
}

// No form: Enter in a field must not open a match, only the button does.
byId("open").onclick = openMatch;
byId("again").onclick = () => send({cmd: "again", confirmed: []});
byId("stop").onclick = () => send({cmd: "stop", ...picked(), confirmed: []});
byId("swap").onclick = byId("swap-sides").onclick = () => send({cmd: "swap_sides"});
byId("keep-sides").onclick = () => send({cmd: "keep_sides"});
byId("test-card").onclick = () => send({cmd: "test_card", value: !status.test_card});
byId("sample").onclick = () => send({cmd: "sample"});
byId("public").onclick = () => send({cmd: "public"});

function heard(m) {
    if (m.type === "settings") { settings = m; renderSettings(); }
    else if (m.type === "teams") teamsChanged(m);
    else if (m.type === "match") {
        if (m.match_id !== match?.match_id) otherMatch(m.match_id);
        match = m;
        say("refused", "");
        renderMatch();
        renderTeams();
    }
    else if (m.type === "status") { status = m; renderStatus(); }
    else if (m.type === "clock") byId("clock").textContent = clock(m.t_s);
    else if (m.type === "sides") {
        byId("sides").hidden = !m.text;
        byId("swap-sides").hidden = m.wrong_teams;
        const [first, ...rest] = m.text.split(/(?<=[.?]) /);  // its first sentence is in bold
        byId("sides").querySelector("b").textContent = first;
        byId("sides").querySelector("span").textContent = rest.length ? " " + rest.join(" ") : "";
    }
    else if (m.type === "setup") showSetup(m.lines);
    else if (m.type === "updated") updated = true;
    else if (m.type === "public") showPublic(m);
    else if (m.type === "clock_matched") clockMatched(m);
    else if (m.type === "refused") say("refused", m.text);
    else if (m.type === "ask" && confirm(m.text)) send({...last, confirmed: [...last.confirmed, m.ask]});
}

function connect() {
    socket = new WebSocket("ws://" + location.host + "/start");
    socket.onmessage = (event) => {
        if (reload) return location.reload();
        byId("offline").hidden = true;
        heard(JSON.parse(event.data));
    };
    socket.onclose = () => {
        reload = updated;
        byId("offline").hidden = false;
        setTimeout(connect, 1000);
    };
}
connect();
