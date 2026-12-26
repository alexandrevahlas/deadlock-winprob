// Messages arrive already delayed and gated by the server. The text comes from the server too.
const card = document.getElementById("card");
const odds = document.getElementById("odds");
const rejuv = document.getElementById("rejuv");
let settings = {display: "cards", card_s: 8, overlay_rejuv: false, team_names: ["", ""], team_logos: ["", ""], icons: {}, card_side: "right", card_edge_px: 12, card_bottom_px: 460};
const COUNT_AFTER_MS = 1000, COUNT_MS = 1400;  // the card has arrived and the old % was read
const LEAVE_MS = 500;  // as in style.css, and FADE_S in card_log.py
const CARD_AND_SHADOW_PX = 390;
const DIAL_FROM_CARD_PX = 90;  // the small dial stands that much further in than a card: over the middle of the minimap
let hideTimer = null;
let lastTick = null;
let lastRejuv = null;
let testCard = null;  // stays until the server hides it
let late = false;  // the server says when the last % is too old to show

function logo(files, size) {
    // The first of the files that loads, in a square of that size.
    const holder = element("div", "logo");
    holder.style.width = holder.style.height = size + "px";
    const show = ([file, ...others]) => {
        if (!file) return holder.remove();
        const img = image(file, "", () => {
            const box = drawingBox(img);
            place(img, box, size / Math.max(box.width, box.height), size / 2, size / 2);
        });
        img.onerror = () => {
            img.remove();
            show(others);
        };
        holder.append(img);
    };
    show(files);
    return holder;
}

// Text

function fits(e) {
    return e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 1;
}

function shrink(e, least = 14) {
    let size = parseFloat(getComputedStyle(e).fontSize);
    while (!fits(e) && size > least) e.style.fontSize = (size -= 0.5) + "px";
}

function fitName(e) {
    // Two lines at most; a name that is still too long takes the narrow font.
    shrink(e);
    if (fits(e)) return;
    e.classList.add("narrow");
    e.style.fontSize = "";
    shrink(e);
}

function header(c) {
    const box = element("div", "event");
    if (isTeamCard(c)) box.append(element("div", "line team t" + c.header_team, settings.team_names[c.header_team]));
    const line = element("div", "line");
    line.append(element("span", "what", c.header));
    box.append(line);
    return box;
}

function credit({team, text, pickups}) {
    const line = element("div", "credit");
    if (pickups) line.append(text + " ", element("span", "t0", pickups[0]), "-", element("span", "t1", pickups[1]));
    else line.append(element("span", "t" + team, settings.team_names[team]), " " + text);
    return line;
}

function percentBox(team, before, after) {
    // The leading team's is the larger.
    const box = element("div", "t" + team), pct = element("div", "pct");
    pct.append(element("span", "number"), element("span", "sign", "%"));
    if (before[team] >= 50) pct.classList.add("led");
    if (after[team] >= 50) pct.classList.add("leads");
    box.append(pct);
    return box;
}

function team(t) {
    const box = element("div", "team t" + t);
    if (settings.team_logos[t]) box.append(logo([settings.team_logos[t]], 36));
    box.append(element("div", "name", settings.team_names[t]));
    return box;
}

function row({label, text}) {
    const line = element("div", "row");
    line.append(element("span", "", text[0]), element("span", "label", label), element("span", "", text[1]));
    return line;
}

function buildCard(message) {
    const c = message.card;
    const before = percents(message.before), after = percents(message.after);
    const still = isStill(message);
    const plate = element("div", "plate");
    plate.append(element("div", "frame"), header(c));
    if (c.credit) plate.append(credit(c.credit));
    card.className = "card shown" + (still ? " still" : "");
    const middle = dial({
        before: still ? message.after : message.before, after: message.after,
        ...centreOf(c, settings),
    });
    plate.append(middle, element("div", "base"));
    const figures = element("div", "figures"), teams = element("div", "teams");
    figures.append(percentBox(0, still ? after : before, after), percentBox(1, still ? after : before, after));
    teams.append(team(0), team(1));
    plate.append(figures, teams);
    if (c.rows.length) {
        const rows = element("div", "rows");
        rows.append(...c.rows.map(row));
        plate.append(rows);
    }
    card.style.left = card.style.right = "auto";
    card.style[settings.card_side] = settings.card_edge_px + "px";
    card.style.bottom = settings.card_bottom_px + "px";
    card.style.setProperty("--away", (settings.card_side === "left" ? -1 : 1) * (settings.card_edge_px + CARD_AND_SHADOW_PX) + "px");
    card.replaceChildren(element("div", "title", message.test ? "TEST" : "Win probability"), plate);
    for (const text of card.querySelectorAll(".line:not(.team), .credit")) shrink(text);
    for (const text of card.querySelectorAll(".line.team, .name")) fitName(text);
    count(still ? message.after : message.before, message.after, middle, figures);
}

function count(before, after, middle, figures) {
    // The dial and both % go from the old odds to the new ones as one movement. Every frame is worked out
    // from the time since the card came and not from the frame before, so a busy computer skips some and still
    // ends on time, and so does OBS when it goes back to the scene of this page while the card is on.
    const numbers = figures.querySelectorAll(".number");
    const show = (share) => {
        const p = before * (1 - share) + after * share;
        turn(middle, before, p);
        percents(p).forEach((percent, team) => { numbers[team].textContent = percent; });
        figures.style.setProperty("--moved-share", share);
    };
    const start = performance.now() + COUNT_AFTER_MS;
    const frame = (now) => {
        const time = Math.min(1, Math.max(0, (now - start) / COUNT_MS));
        show(time < 0.5 ? 4 * time ** 3 : 1 - 4 * (1 - time) ** 3);  // slow, fast, slow
        if (time < 1) requestAnimationFrame(frame);
    };
    show(0);
    if (before !== after) requestAnimationFrame(frame);
}

// Cards that arrive together are shown one after the other, each for card_s seconds. Only a Patron waits for none:
// the card on screen leaves at once, the usual way, and the cards that were waiting come after the Patron.
const queue = [];
let onScreen = null;  // the message of the card on screen, null once it leaves
const isPatron = (message) => message.trigger === "Patron";

function showCard(message) {
    if (settings.display !== "cards") return;
    if (testCard) return;
    const next = isPatron(message) ? queue.findIndex((waiting) => !isPatron(waiting)) : -1;
    queue.splice(next < 0 ? queue.length : next, 0, message);
    if (hideTimer === null) showNext();
    else if (isPatron(message) && onScreen && !isPatron(onScreen)) leave();
}

function showNext() {
    const message = queue.shift();
    if (message === undefined) {
        hideTimer = null;
        return;
    }
    buildCard(message);
    onScreen = message;
    hideTimer = setTimeout(leave, settings.card_s * 1000);
}

function leave() {
    onScreen = null;
    clearTimeout(hideTimer);
    card.style.transform = getComputedStyle(card).transform;  // it leaves from where it is, also when it was still coming in
    card.style.animation = "none";
    card.getBoundingClientRect();  // makes the browser take note of that place
    card.classList.remove("shown");
    card.style.transform = card.style.animation = "";
    hideTimer = setTimeout(showNext, LEAVE_MS);
}

function teamName(team) {
    return element("span", "name t" + team, settings.team_names[team]);
}

function showTestCard(message) {
    clearGame();
    testCard = message.card;
    if (testCard) buildCard(testCard);
}

// The live odds, in place of the cards: one line, or a small dial.

let drawnOdds = "";  // what the odds on the page were built from

function oddsTeam(t, size) {
    // A team without a logo has the emblem of its side.
    const box = element("div", "team t" + t), files = [settings.team_logos[t], settings.icons[EMBLEMS[t]]].filter(Boolean);
    if (files.length) box.append(logo(files, size));
    box.append(element("div", "name", settings.team_names[t]));
    return box;
}

function oddsFigure(t) {
    const pct = element("div", "pct t" + t);
    pct.append(element("span", "number"), element("span", "sign", "%"));
    return pct;
}

const oddsTitle = (test) => element("div", "title", test ? "TEST" : "Win probability");

function buildLine(test) {
    odds.className = "live-odds line shown";
    odds.style.left = odds.style.right = odds.style.bottom = "";
    odds.replaceChildren(oddsTeam(0, 24), oddsFigure(0), oddsFigure(1), oddsTeam(1, 24), element("div", "bar"), oddsTitle(test));
}

function buildSmallDial(test) {
    const top = element("div", "top"), teams = element("div", "teams"), middle = dial({before: 0.5, after: 0.5});
    middle.classList.add("live", "lined");
    top.append(oddsFigure(0), middle, oddsFigure(1));
    teams.append(oddsTeam(0, 19), oddsTeam(1, 19));
    odds.className = "live-odds small-dial shown";
    odds.style.left = odds.style.right = "auto";
    odds.style[settings.card_side] = settings.card_edge_px + DIAL_FROM_CARD_PX + "px";
    odds.style.bottom = settings.card_bottom_px + "px";
    odds.replaceChildren(element("div", "frame"), oddsTitle(test), top, teams);
}

function renderOdds(tick) {
    // Built once and then only changed: a logo that loads again every second would blink.
    const {display, team_names, team_logos, icons, card_side, card_edge_px, card_bottom_px} = settings;
    const from = JSON.stringify([display, team_names, team_logos, icons, card_side, card_edge_px, card_bottom_px, tick.test]);
    if (from !== drawnOdds) {
        drawnOdds = from;
        (display === "dial" ? buildSmallDial : buildLine)(tick.test);
        for (const name of odds.querySelectorAll(".name")) fitOddsName(name);
    }
    odds.querySelectorAll(".pct").forEach((pct, team) => {
        const percent = percents(tick.p_team0)[team];
        pct.querySelectorAll(".number")[0].textContent = percent;
        pct.classList.toggle("leads", percent >= 50);
    });
    for (const box of odds.querySelectorAll(".dial")) turn(box, tick.p_team0, tick.p_team0);
    odds.style.setProperty("--share", 100 * tick.p_team0 + "%");
}

function fitOddsName(e) {
    // On one line if it can be read there, else on two smaller ones.
    shrink(e, 13);
    if (fits(e)) return;
    e.classList.add("two");
    e.style.fontSize = "";
    shrink(e, 9);
}

const mark = (message) => (message.test ? [element("span", "label", "TEST")] : []);

function render() {
    const showOdds = settings.display !== "cards" && lastTick !== null && !late && !testCard;
    odds.classList.toggle("shown", showOdds);
    if (showOdds) renderOdds(lastTick);
    if (settings.display !== "cards" && !testCard) {
        card.classList.remove("shown");
        queue.length = 0;  // the panel already says that these are not shown
        clearTimeout(hideTimer);
        hideTimer = onScreen = null;
    }
    // Each team that picked up a Rejuvenator has its own buff, which starts at its own pickup.
    const buffs = settings.overlay_rejuv && lastRejuv && lastTick && !late ? lastRejuv.buffs : [];
    const running = buffs.flatMap((buff, team) => (buff && buff.window_end_s > lastTick.t_s ? [[team, buff.window_end_s - lastTick.t_s]] : []));
    rejuv.classList.toggle("shown", running.length > 0);
    if (running.length) {
        rejuv.replaceChildren(...mark(lastTick), ...running.flatMap(([team, left]) => [teamName(team), element("span", "label", "Rejuv"), element("span", "figure", clock(left))]));
    }
}

function clearGame() {
    lastTick = lastRejuv = null;
    late = false;
    queue.length = 0;
    clearTimeout(hideTimer);
    hideTimer = onScreen = null;
    card.classList.remove("shown");
}

function connect() {
    const socket = new WebSocket("ws://" + location.host + "/overlay");
    socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === "pages") return loadNewPages(message);  // no card is on screen: they went with the connection
        if (message.type === "settings") settings = message;
        else if (message.type === "reset") clearGame();  // another match takes the place of this one
        else if (message.type === "tick") lastTick = message;
        else if (message.type === "rejuv") lastRejuv = message;
        else if (message.type === "swing") showCard(message);
        else if (message.type === "test_card") showTestCard(message);
        else if (message.type === "late") late = message.late;
        else if (message.type === "end") lastTick = lastRejuv = null;  // a card on air still finishes
        render();
    };
    socket.onclose = () => {
        // The last % would stay on air as if it were live. The next second brings the odds line back.
        // The cards go too: the panel counts this page as a new one when it connects again.
        clearGame();
        testCard = null;
        render();
        setTimeout(connect, 1000);
    };
}

// Text is measured to fit its box, so the bundled fonts load before the first card can.
Promise.allSettled(["700 20px Poppins", "600 14px Poppins", "700 90px 'Barlow Condensed'", "600 21px 'Barlow Condensed'"]
    .map((font) => document.fonts.load(font))).then(connect);
