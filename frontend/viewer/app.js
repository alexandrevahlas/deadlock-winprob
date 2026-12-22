import { Chart, clock, delayedText, eventAction, lessCalibrated, minuteAgo, percents } from "/chart.js";

const SIDES = ["Amber", "Sapphire"];
const $ = (id) => document.getElementById(id);
const chart = new Chart($("chart"));

let socket;
let match = null; // {header, ticks, events, swings, gaps, players, end, ...}
let teams = {}; // the teams that can be picked for a side: name -> logo file, "" without one
let drawing = false;
let delay = 0; // the spoiler delay in use, in seconds

const teamName = (side) => match.header.teams?.[side] || SIDES[side];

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
  else if (message.type === "teams" && match) { match.header.teams = message.names; scheduleDraw(); }
  else if (message.type === "delay") showDelay(message.delay_s);
  else if (message.type === "stopping" && match) { match.header.stopping = true; scheduleDraw(); }
  else if (message.type === "session") {
    showDelay(message.delay_s);
    match = message.header && {
      header: message.header, ticks: [], events: [], swings: [], gaps: [], players: [], end: null, ratings: null, rejuv: null,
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
    match.swings.push({ id: m.id, t: m.t_s, start: m.start_s, before: m.before, after: m.after, team: m.card.team, card: m.card, get label() { return `${listTitle(m.card)}, ${gainText(this)}`; } });
  } else if (m.type === "gap") match.gaps.push({ from: m.from_s, to: m.to_s });
  else if (m.type === "roster") match.players = m.players;
  else if (m.type === "ratings") match.ratings = m.applied;
  else if (m.type === "rejuv") match.rejuv = m;
  else if (m.type === "unsaved") match.unsaved = true;
  else if (m.type === "end") match.end = m;
}

function scheduleDraw() {
  if (drawing) return;
  drawing = true;
  requestAnimationFrame(() => { drawing = false; drawMatch(); });
}

function drawHome({ spectates_left: left, saved, teams: known }) {
  teams = known;
  if (match) drawTeams();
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

function stateText({ header, ticks, end }) {
  const last = ticks[ticks.length - 1];
  if (header.state === "error") return "Could not open";
  if (header.state === "confirm") return "Few spectates left";
  if (end?.winner != null) return `${teamName(end.winner)} won${last ? ` at ${clock(last.t)}` : ""}`;
  if (end) return last ? `Stopped at ${clock(last.t)}` : "Stopped";
  if (header.stopping) return last ? `Stopping, ${clock(last.t)}` : "Stopping"; // the held back part still comes
  if (!last) return header.state === "saved" ? "Nothing was saved" : delay > 0 ? "" : "Connecting";
  return header.state === "saved" ? `Saved up to ${clock(last.t)}` : `Live, ${clock(last.t)}`;
}

function waitingText({ state, stopping }) {
  if (stopping) return null;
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
  $("state").hidden = !$("state").textContent;
  $("facts").textContent = [`Match ${header.match_id}`, header.mode ?? "not in the public list"].join(", ");
  $("stop").hidden = !!end || header.stopping || ["saved", "error", "confirm"].includes(header.state);
  const problem = header.error ?? end?.error ?? (last || end ? null : waitingText(header));
  $("problem").hidden = !problem;
  $("problem-text").textContent = problem ?? "";
  $("confirm").hidden = header.state !== "confirm";
  for (const id of ["chart-section", "swings-section"]) $(id).hidden = !last;
  $("now").hidden = !last;
  if (last) drawNow(last, ticks);
  drawTeams();
  chart.names = [teamName(0), teamName(1)];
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
  $("side0").classList.toggle("ahead", last.p >= 0.5);
  $("side1").classList.toggle("ahead", last.p <= 0.5);
  $("odds").setAttribute("aria-label", `${teamName(0)} ${amber}%, ${teamName(1)} ${sapphire}%`);
  $("odds").style.setProperty("--split", `${(100 * last.p).toFixed(1)}%`);
  const before = minuteAgo(ticks);
  const change = before && Math.round(100 * (last.p - before.p));
  $("trend").textContent = before === null ? "" : change === 0 ? "Steady over the last minute"
    : `${teamName(change > 0 ? 0 : 1)} up ${Math.abs(change)} ${Math.abs(change) === 1 ? "point" : "points"} over the last minute`;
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
  for (const team of [0, 1]) {
    $(`roster${team}`).replaceChildren(...match.players.filter((p) => p.team === team).map((p) => {
      const item = node("li");
      item.title = [p.hero, p.name].filter(Boolean).join(", ");
      item.append(face(p.hero), node("b", p.hero), node("span", p.name));
      return item;
    }));
  }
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
  const drawn = [match.header.opened_at, match.swings.length, teamName(0), teamName(1)].join("|");
  if ($("swings").dataset.drawn === drawn) return;
  $("swings").dataset.drawn = drawn;
  $("swings").replaceChildren(...match.swings.toReversed().map(drawSwing));
}

// "Takes the Lead" alone in a list does not say who, or that it is the win probability.
function listTitle(card) {
  return card.cause === "Takes the lead" ? `${teamName(card.team)} takes the lead in win probability` : card.header;
}

function gainText({ before, after, team }) {
  return `${teamName(team)} ${percents(before)[team]}% to ${percents(after)[team]}%`;
}

function drawSwing(swing) {
  const { t, before, after, card } = swing;
  const colour = card.team ? "sapphire" : "amber";
  const button = node("button");
  button.type = "button";
  button.title = "Show on the chart";
  button.onclick = () => chart.pick(swing);

  const top = node("div", undefined, "swing-top");
  top.append(node("span", clock(t), "num"), node("span", listTitle(card)), node("span", gainText(swing), "gain"));

  // The mark moves right when Amber gains, like the line where the two colours meet in the odds bar above.
  const track = node("div", undefined, "track");
  const [from, to] = [100 * before, 100 * after];
  const bar = node("i", undefined, colour);
  bar.style.left = `${Math.min(from, to)}%`;
  bar.style.width = `${Math.abs(to - from)}%`;
  const end = node("em", undefined, colour);
  end.style.left = `${to}%`;
  track.append(bar, end);

  const more = node("div", undefined, "swing-more");
  const why = node("p");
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
  button.append(top, track, more);
  const item = node("li");
  item.append(button);
  return item;
}

function drawNotes(ticks) {
  const { header, ratings, rejuv } = match;
  const notes = [];
  const now = ticks[ticks.length - 1]?.t;
  if (rejuv?.window_end_s > now) notes.push(`Rejuvenators picked up: ${teamName(0)} ${rejuv.pickups[0]}, ${teamName(1)} ${rejuv.pickups[1]}. The buff lasts until ${clock(rejuv.window_end_s)}.`);
  if (lessCalibrated({ mode: header.mode, nightShift: ratings })) notes.push("Less calibrated: the model learned from ranked matches, and this is not a listed ranked match.");
  if (match.unsaved) notes.push("This match is no longer saved: its file could not be written.");
  if (header.ratings_note) notes.push(header.ratings_note);
  else if (header.ratings) notes.push(ratings ? "Night Shift odds are on: player ratings until 10:00, and a % adjusted to Night Shift games until 40:00." : "Night Shift odds are waiting: fewer than 6 of the players seen so far have a rating.");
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
setInterval(() => { if (!document.hidden) send("home"); }, 60000);
connect();
