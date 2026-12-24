// The dial and the small functions the overlay, the caster panel and the match viewer share.

function element(tag, className, text) {
    const e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined) e.textContent = text;
    return e;
}

function percents(p) {
    // Both teams' whole %, Team0 first. Team1 gets the rest, so they always add up to 100. An exact
    // half goes to the even number, like the odds text the server sends to the panel. Never 0 or 100,
    // which would call a game that is still on.
    const exact = 100 * p, up = Math.round(exact);
    const whole = exact % 1 === 0.5 && up % 2 === 1 ? up - 1 : up;
    const p0 = Math.min(99, Math.max(1, whole));
    return [p0, 100 - p0];
}

let version = null;  // of the pages, as the program had them when this one connected first

function loadNewPages(message) {
    // The program says it first on every connection. After an update and a restart it is another one, and a page
    // left open, such as the overlay in OBS, would show the new cards with its old files.
    if (version !== null && message.version !== version) location.reload();
    version = message.version;
}

function clock(seconds) {
    const s = Math.max(0, Math.round(seconds));
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

function isStill(swing) {
    // Nothing to tell: a recap or a card whose printed % did not change shows only where the game is.
    return swing.flat || swing.trigger === "End of lanes" || percents(swing.before)[0] === percents(swing.after)[0];
}

const TEAM_TITLES = {"Takes the lead": " takes the lead in win probability", "Wins the fight": " wins the fight", "Holds the base": " holds the base", "Comeback": " comeback"};
const EMBLEMS = ["Hidden King", "Archmother"];  // the icon names of Valve's emblem of each side

function isTeamCard(card) {
    // A card named after its team, not after an objective.
    return card.cause in TEAM_TITLES;
}

function centreOf(card, settings) {
    // What is in the middle of a swing's dial: the team's logo, or the emblem of its side when it has
    // none or it does not load; else the objective.
    const areLogos = isTeamCard(card);
    const files = areLogos ? [settings.team_logos[card.team], settings.icons[EMBLEMS[card.team]]] : [settings.icons[card.icon]];
    return {pictures: files.filter(Boolean), areLogos, icon: card.icon};
}

function listTitle(card, names) {
    // In a list the header alone would not say which team it is about, nor what it leads in.
    return isTeamCard(card) ? names[card.team] + TEAM_TITLES[card.cause] : card.header;
}

function changeText(swing, names) {
    // "Leviathan 32% to 56%" for the team that gained, or both teams' % when nothing changed.
    const before = percents(swing.before), after = percents(swing.after), team = swing.card.team;
    if (isStill(swing)) return names.map((name, t) => name + " " + after[t] + "%").join(", ");
    return names[team] + " " + before[team] + "% to " + after[team] + "%";
}

// Pictures

const LIGHT_CENTRE = ["Mid Boss Down", "Mid Boss Stolen", "Hidden King Down"];  // dark art: a lighter centre behind it

function image(file, className, whenReady) {
    // The style hides it until it is ready to draw and whenReady has put it in its place.
    const img = element("img", className);
    img.onload = async () => {
        await img.decode().catch(() => {});  // a busy browser can say loaded and still draw nothing
        whenReady(img);
        img.classList.add("ready");
    };
    img.src = "/assets/" + encodeURIComponent(file);
    img.alt = "";
    return img;
}

function drawingBox(img) {
    // Where the drawing is inside its file: files have uneven empty margins, so the drawing is centred
    // and not the file. Read on a small copy, a large logo would hold the page up. A picture that draws
    // as nothing counts as filling its file.
    const k = Math.min(1, 512 / Math.max(img.naturalWidth, img.naturalHeight)), canvas = element("canvas");
    const w = canvas.width = Math.ceil(k * img.naturalWidth), h = canvas.height = Math.ceil(k * img.naturalHeight);
    const draw = canvas.getContext("2d");
    draw.drawImage(img, 0, 0, w, h);
    const pixels = draw.getImageData(0, 0, w, h).data;
    let left = w, top = h, right = 0, bottom = 0;
    for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
            if (pixels[4 * (y * w + x) + 3] <= 60) continue;
            left = Math.min(left, x);
            top = Math.min(top, y);
            right = Math.max(right, x + 1);
            bottom = Math.max(bottom, y + 1);
        }
    }
    if (right <= left) [left, top, right, bottom] = [0, 0, w, h];
    return {left: left / k, top: top / k, width: (right - left) / k, height: (bottom - top) / k};
}

function place(img, box, scale, x, y) {
    // Puts the middle of the drawing at (x, y).
    img.style.width = scale * img.naturalWidth + "px";
    img.style.left = x - scale * (box.left + box.width / 2) + "px";
    img.style.top = y - scale * (box.top + box.height / 2) + "px";
}

function centrePicture(file, isLogo, onMissing) {
    // Our pictures twice as wide as high were cropped for the centre and fill it. Any other, and every
    // logo, fits a square of 57 px, with its drawing in the middle of the half circle.
    const img = image(file, "picture", () => {
        if (!isLogo && img.naturalWidth === 2 * img.naturalHeight) return;
        place(img, drawingBox(img), 57.4 / Math.max(img.naturalWidth, img.naturalHeight), 74.6, 41.8);
    });
    img.onerror = onMissing;
    return img;
}

function dial({before, after, pictures = [], areLogos, icon, time}) {
    // A half circle split at the win probability of Team0, with the part it moved in a lighter tone.
    // In its middle the first of the pictures that loads, or the time.
    const box = element("div", "dial " + (after >= before ? "t0" : "t1"));
    const centre = element("div", LIGHT_CENTRE.includes(icon) ? "centre light" : "centre");
    const show = ([file, ...others]) => {
        if (!file) return box.classList.add("no-picture");
        const picture = centrePicture(file, areLogos, () => {
            picture.remove();
            show(others);
        });
        centre.append(picture);
    };
    show(pictures);
    if (time) centre.append(element("time", "", time));
    box.append(element("div", "rim"), element("div", "band"), element("div", "marker"), centre);
    turn(box, before, after);
    return box;
}

function turn(box, before, after) {
    box.style.setProperty("--before", 180 * before + "deg");
    box.style.setProperty("--after", 180 * after + "deg");
}

function liveDial() {
    // The large dial of the panel and the viewer: no picture, the game clock in the middle.
    const box = dial({before: 0.5, after: 0.5, time: " "});
    box.classList.add("live", "lined");
    return box;
}

function showNow(box, p, t_s) {
    turn(box, p, p);
    box.querySelector("time").textContent = clock(t_s);
}

function swingDial(swing, settings) {
    // The small dial of a swing in a list.
    const box = dial({before: isStill(swing) ? swing.after : swing.before, after: swing.after, ...centreOf(swing.card, settings)});
    box.classList.add("lined");
    return box;
}
