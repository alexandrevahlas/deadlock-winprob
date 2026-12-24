# Deadlock Win Probability

Live win probability for broadcasts of Night Shift, a tournament series for Deadlock, Valve's six against six game. When a fight or an objective swings the game, a card on stream shows each team's new odds.

A team shown at 70% should win about 70% of the time. On 4,254 ranked matches the model had not seen, the odds were **1.3 points off on average**. It learned from 17,015 others. [All results](#how-good-is-the-).

<img src="docs/images/card-in-motion.webp" width="720" alt="Two swing cards glide in, and the dial and both % count from the odds before to the odds after: Walker Down, 32% to 57%, and Buff Enjoyers Takes the Lead, 18% to 65%">

<img src="docs/images/swing-cards.png" width="720" alt="Eight cards, each a half circle split between the two teams with both win probabilities under it: Walker Down, Takes the Lead, Wins the Fight, Comeback, Holds the Base, Mid Boss Down, Patron Down and Rejuvenator Buff Recap">

- **On stream:** an overlay for OBS, empty until something happens.
- **For the casters:** a private page with the live odds and the reasons behind each swing.
- **For the players:** nothing to install. It only needs the match id.

The pictures on this page come from recorded ranked matches, with example teams that did not play them.

## How it works

1. **Match data:** ranked matches at Ascendant and above, the top two ranks, from the [deadlock-api](https://deadlock-api.com) dumps, become [rows of game states](docs/training-data.md): souls, kills, buildings, heroes, respawns.
2. **Model:** a logistic regression whose weights change with game time. LightGBM did not beat it on the [validation matches](docs/model-report.md), and this one splits every change in the odds exactly into its reasons: a Walker, a team fight, the soul lead.
3. **Live feed:** the open source deadlock-live-events server, [with a patch](docs/how-it-works.md#live-feed), reads Valve's spectator feed, and the odds are worked out every second. Training and live use the same function for the model's inputs, [checked against the official match data](docs/live-parity.md).
4. **Cards:** [a set of rules](docs/how-it-works.md#swing-cards-and-causes) picks the swings worth showing, writes the card and sends it to the overlay in OBS.

Built with Python, NumPy, SciPy, scikit-learn, DuckDB and Docker. The pages are plain HTML, CSS and JavaScript.

## Install, once

1. Download this repository as a zip and open it, or clone it with git.
2. **On a Mac,** double-click `Start.command`. macOS blocks it the first time: open System Settings, Privacy & Security, and press **Open Anyway**. **On Windows,** double-click `Start.bat`. It has not been tried on a real Windows computer yet.
3. It asks before it installs [uv](https://docs.astral.sh/uv/), the free tool that runs the program. Then the start page opens in your browser.
4. The start page lists what is missing, with a button for each: [Docker](https://www.docker.com/products/docker-desktop/), the live feed (about 5 minutes and 4 GB of free disk) and the past Night Shift results.

**To try it without a live match,** press **Play it**. A recorded match runs on the overlay and the panel, marked TEST. It needs no Docker and no network.

## Each broadcast

<img src="docs/images/start-page.png" width="720" alt="The start page: the two teams with their logos, the match id with the Open button between them, and under them the Night Shift switch, the stream delay, the link for OBS, the test card and the recorded match">

1. Double-click the same file, and pick the two teams. Amber is on the left.
2. In OBS, add a **browser source** of 1920 by 1080 and paste the link from **Copy link**. Press **Show a test card** to see where the cards land.
3. Type the match id and press **Open the match**. If Valve doesn't send it yet, the program waits for it.
4. Under **Stream delay**, type a game time a few seconds ahead and press **Match** when your stream shows it. The cards then come at the right moment. Don't type your broadcast's own delay instead: this one counts from Valve's spectator feed, which already runs behind the game, so the cards would come late.
5. For the next match, type its id and press **Switch**. The delay and the OBS link stay.

Leave **Night Shift game** on for Night Shift matches: it counts the players' past results and corrects the odds. Turn it off for any other private match. Public matches are never changed.

## On stream

**Swing cards** stay 8 seconds. The dial and both % move from the odds before to the odds after.

| Card | When it comes |
|---|---|
| End of Lanes | when the third lane Guardian or the first Walker falls, from 6:00 on; no card comes before it |
| Walker, Shrine, Unstable Rift | 10 seconds after it, if the odds moved by 8 points |
| Guardian, Base Guardian | at the end of the fight, from 8 points |
| Mid Boss | after the kill, from 5 points, or from 8 counting the fight that won it |
| Patron | always, in the second it falls |
| Takes the Lead | a fight that changed the favourite, from 10 points |
| Wins the Fight | any other big fight, from 12 points and 2 kills, even if the team is still behind |
| Comeback | a team that was under 45% climbs 20 points; if it is now ahead, the card says Takes the Lead |
| Holds the Base | a team at 25% or less loses a building of its base, then kills the attackers |
| Rejuvenator Buff Recap | always, when the buff ends |

Cards are kept apart so they don't pile up. In 8 recorded matches there were 3.6 per 10 minutes, up to 8. [All the rules](docs/how-it-works.md#swing-cards-and-causes).

**To keep the odds on screen instead,** choose one of these on the panel, under **On stream**:

- **Odds line:** one line under the prize pool of the Night Shift stream.
- **Small dial:** above the minimap, also for streams without the Night Shift bar.

<img src="docs/images/odds-on-screen.png" width="720" alt="The two ways to keep the odds on screen: on the left the odds line, on the right the small dial, both with the team logos and the win probability of each team">

Both hide while the feed is late, so an old % does not stay on stream.

## For the casters

<img src="docs/images/caster-panel.png" width="720" alt="The caster panel: the live odds and their curve, the timeline, and the list of swings with their causes in points">

The **caster panel** has the live odds, their curve, and up to three reasons for each swing, in points. The clock in the dial says which moment the odds are for. The panel also says what happened to every card, and why one was held back. Cards go out by themselves, or wait for a click. It is not delayed, so keep it off stream.

The **match viewer** shows one match on a page of its own: the curve with every kill and objective, and the causes of each swing. Click a hero to see what it adds to its team at 10, 20, 30 and 40 minutes. A sample match opens without a network.

<img src="docs/images/viewer.png" width="720" alt="The match viewer: both teams' odds and heroes, the win probability curve with a mark for every kill, building and Mid Boss, and the list of swings">

## How good is the %

A team shown at 70% should win about 70% of the time. The model learned from 17,015 ranked matches at Ascendant and above, and was checked on matches it had not seen:

| Checked on | Result |
|---|---|
| 4,254 ranked matches | 1.3 points off on average; the favourite won 61% of the time before 10 minutes, 69% from 10 to 20, 78% from 20 to 30 and 83% after |
| 1,441 newer ranked matches | 2.1 points off on average |
| 125 Night Shift games | about 3 points off on average with the Night Shift correction, 7 without |
| 111 Night Shift games, before the first fight | the favourite won 68.5% of the time with the players' past results, 53.2% from the heroes alone |

[More numbers, with their intervals](docs/how-it-works.md#the-numbers).

## Known limits

- **Not tried yet:** a live game in a Night Shift lobby (live, it has only run on public matches), and Windows.
- **It cannot be ahead of Valve's spectator feed.** Casters inside the lobby see a fight before the panel does, and a broadcast that is ahead of the feed gets its cards late. The start page says by how much.
- **OBS's own Stream Delay** holds back the overlay too. Adding the overlay after that delay, in a second OBS, should solve it. This has not been tried.
- **Valve does not send every match.** One connection can open 6 new matches an hour.
- **A match opened late** misses the Mid Boss and Base Guardian kills from before.
- **The Night Shift samples are small.** The correction keeps its values until the first events of January 2027 check them.

## More

- **[How it works, in full](docs/how-it-works.md):** the model, the causes, every rule for the cards, the live feed.
- **[Developing](docs/developing.md):** commands, tests, making the model again, what is in each folder, updating by hand.
- **Reports:** [model](docs/model-report.md), [newer matches](docs/fresh-test.md), [cards](docs/swings-report.md), [odds before the game](docs/pregame-report.md), [Night Shift correction](docs/night-shift-calibration.md), [live feed](docs/live-parity.md), [replays](docs/replay-parity.md), [training data](docs/training-data.md).

## Credits and license

- **Match data and live feed:** [deadlock-api](https://deadlock-api.com) and its [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events) server, MIT licensed, with the patch in `server/`.
- **Night Shift matches, teams and results:** [edl.gg](https://edl.gg) and [dlns-stats.co.uk](https://dlns-stats.co.uk).
- **Pictures:** Valve's, from Deadlock, copied from the deadlock-api assets and the [Deadlock wiki](https://deadlock.wiki). Each team's logo is its own, from [edl.gg](https://edl.gg). [List of files](frontend/assets/README.md).
- **Fonts:** Poppins and Barlow Condensed, under the SIL Open Font License.

The code is under the MIT license, see [LICENSE](LICENSE). It does not cover Valve's pictures, the team logos or the fonts.
