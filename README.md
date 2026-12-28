# Deadlock Win Probability

This tool shows each team's chance of winning a Deadlock match, live on stream. Deadlock is Valve's six against six game, and the tool was made for the broadcasts of Night Shift, a tournament series.

<img src="docs/images/card-in-motion.webp" width="720" alt="Two swing cards glide in, and the dial and both % count from the odds before to the odds after: Walker Down, 32% to 57%, and Buff Enjoyers Takes the Lead, 18% to 65%">

- **On stream:** when a big moment changes the odds, a card shows each team's new %. The rest of the time the screen stays free.
- **For the casters:** a private page shows the live odds, and why they moved.
- **For the players:** nothing to install. The tool only needs the match id.

**Can you trust the %?** On 4,254 ranked matches it had never seen, it was **1.3 points off on average**. When it said 70%, the team won about 70% of the time. [All results](#how-good-is-the-)

To run it on a stream, go to [Install](#install-once) and [Each broadcast](#each-broadcast). To see how it was built, read on.

## How it works

1. **Data.** The model learned from 17,015 ranked matches at Ascendant and above, the top two ranks, published by [deadlock-api](https://deadlock-api.com). Each match becomes [rows of numbers](docs/training-data.md): souls (the game's money), kills, buildings, heroes, respawn times.
2. **Model.** A logistic regression whose weights change with game time. LightGBM, a more complex model, [did not beat it](docs/model-report.md). This one also splits every change in the odds exactly into its reasons: a building, a team fight, the soul lead.
3. **Live feed.** The tool reads Valve's spectator feed through an open source server, [with a patch](docs/how-it-works.md#live-feed), and works out the odds every second. The code that prepares the numbers is the same in training and live, [checked against the official match data](docs/live-parity.md).
4. **Cards.** [A set of rules](docs/how-it-works.md#swing-cards-and-causes) picks the moments worth showing and sends each card to the overlay in OBS.

Built with Python, NumPy, SciPy, scikit-learn, DuckDB and Docker. The pages are plain HTML, CSS and JavaScript.

## What viewers see

<img src="docs/images/swing-cards.png" width="720" alt="Eight cards, each a half circle split between the two teams with both win probabilities under it: Walker Down, Takes the Lead, Wins the Fight, Comeback, Holds the Base, Mid Boss Down, Patron Down and Rejuvenator Buff Recap">

The pictures on this page come from recorded ranked matches, with example teams that did not play them.

A **card** stays on screen for 8 seconds. Its dial and both % move from the old odds to the new ones.

| Card | What it tells |
|---|---|
| End of Lanes | how the first part of the game went; no card comes before it |
| Walker, Guardian, Base Guardian or Shrine Down | a team destroyed one of these buildings |
| Unstable Rift | a team secured a rift, which gives souls |
| Mid Boss Down | a team took the Mid Boss, the monster in the middle of the map |
| Rejuvenator Buff Recap | what happened during the buff that the Mid Boss gives |
| Takes the Lead | a fight changed the favourite |
| Wins the Fight | a team won a big fight, even if it is still behind |
| Comeback | a team that was behind won back 20 points or more, but is not ahead yet |
| Holds the Base | a nearly beaten team lost a building of its base, then killed the attackers |
| Patron Down | the boss of a base fell, and the match can end right after |

End of Lanes, the recap and Patron Down come even when the odds hardly moved. Most other cards need at least 8 points, such as from 60% to 68%. Cards are kept apart so they don't pile up. [The exact rule for each card](docs/how-it-works.md#swing-cards-and-causes)

**To keep the odds on screen all the time,** pick one of these instead of the cards, on the caster panel under **On stream**:

- **Odds line:** one line under the prize pool of the Night Shift stream.
- **Small dial:** above the minimap, also for streams without the Night Shift bar.

<img src="docs/images/odds-on-screen.png" width="720" alt="The two ways to keep the odds on screen: on the left the odds line, on the right the small dial, both with the team logos and the win probability of each team">

Both hide while the feed is late, so an old % does not stay on stream.

## What casters see

The **caster panel** is a private page next to the stream. It is not delayed, so keep it off stream.

<img src="docs/images/caster-panel.png" width="720" alt="The caster panel: the live odds and their curve, the timeline, and the list of swings with their causes in points">

- **The odds now,** with the game time they are for, and their curve.
- **A timeline** of kills and objectives, with how much the odds moved in that second.
- **Every swing with up to three reasons,** in points: Walker +8.9, Team fight +6.7.
- **What happened to each card,** and why one was held back. Cards go out by themselves, or wait for your click.

The **match viewer** is a second page, to look at one match in detail: the whole curve with every kill and objective, and the reasons for each swing. Click a hero to see what it adds to its team at 10, 20, 30 and 40 minutes. A sample match opens without a network.

<img src="docs/images/viewer.png" width="720" alt="The match viewer: both teams' odds and heroes, the win probability curve with a mark for every kill, building and Mid Boss, and the list of swings">

## Install, once

You need a Mac or a Windows computer, and Docker for live matches.

1. **Download.** On this page, press **Code**, then **Download ZIP**, and extract the zip: the program does not start from inside it. Or clone it with git.
2. **Start it.**
   - **Mac:** double-click `Start.command`. macOS blocks it the first time: open System Settings, Privacy & Security, and press **Open Anyway**.
   - **Windows:** double-click `Start.bat`. Tried on Windows 11.
3. **Answer `y`** if it asks to install [uv](https://docs.astral.sh/uv/), the free tool that runs the program. After a few minutes the start page opens in your browser.
4. **Get what is missing.** The start page has a button for each thing: [Docker](https://www.docker.com/products/docker-desktop/), the live feed (about 5 minutes and 4 GB of free disk) and the past Night Shift results.
   - **Docker on Windows:** if it says that Virtual Machine Platform is not enabled, choose **All-users installation**, then restart the computer.

**Only want to try it?** After step 3, press **Play it** on the start page. A recorded match runs on the overlay and the panel, marked TEST. It needs no Docker and no network.

## Each broadcast

<img src="docs/images/start-page.png" width="720" alt="The start page: the two teams with their logos, the match id with the Open button between them, and under them the Night Shift switch, the stream delay, the link for OBS, the test card and the recorded match">

1. **Start** the program with the same file, and pick the two teams. Amber is on the left.
2. **In OBS,** add a browser source of 1920 by 1080 and paste the link from **Copy link**. Press **Show a test card** to see where the cards land.
3. **Type the match id** and press **Open the match**. If Valve doesn't send the match yet, the program waits for it.
4. **Match the delay.** Under **Stream delay**, type a game time a few seconds ahead, and press **Match** when your stream shows it. The cards then come at the right moment, never before it.
5. **For the next match,** type its id and press **Switch**. The OBS link stays. Press **Match** again: the delay of the last match may not fit this one, and some cards wait a few seconds longer until you do.

Two settings to know:

- **Stream delay** is not your broadcast's own delay. It counts from Valve's spectator feed, which already runs behind the game. With your own delay typed there, the cards would come late.
- **Night Shift game** stays on for Night Shift matches. It counts the players' past results and corrects the odds. Turn it off for any other private match. Public matches are never changed.

## How good is the %

This table says how far the % was from how often teams really won, on matches the model had not learned from:

| Tested on | Off by, on average |
|---|---|
| 4,254 ranked matches | 1.3 points |
| 1,441 newer ranked matches | 2.1 points |
| 125 Night Shift games | about 3 points with the Night Shift correction, 7 without |

- **The favourite wins more often as a match goes on.** In the 4,254 ranked matches it won 61% of the time before 10 minutes, and 83% after 30.
- **Knowing the players helps before the first fight.** In 111 Night Shift games the favourite won 68.5% of the time with the players' past results, and 53.2% from the heroes alone.

[More numbers, with their intervals](docs/how-it-works.md#the-numbers)

## Known limits

- **Not tried on a live Night Shift game yet.** Live, it has only run on public matches.
- **It cannot be ahead of Valve's spectator feed.** Casters inside the lobby see a fight before the panel does, and a broadcast that is ahead of the feed gets its cards late. The start page says by how much.
- **OBS's own Stream Delay** holds back the overlay too. Adding the overlay after that delay, in a second OBS, should solve it. This has not been tried.
- **Valve does not send every match.** One connection can open 6 new matches an hour.
- **A match opened late** misses the Mid Boss and Base Guardian kills from before.
- **The Night Shift samples are small.** The first events of January 2027 will check the Night Shift correction, and it keeps its values until then.

## More

- **[How it works, in full](docs/how-it-works.md):** the model, the reasons behind a swing, every rule for the cards, the live feed.
- **[Developing](docs/developing.md):** commands, tests, making the model again, what is in each folder, updating by hand.
- **Reports:** [model](docs/model-report.md), [newer matches](docs/fresh-test.md), [cards](docs/swings-report.md), [odds before the game](docs/pregame-report.md), [Night Shift correction](docs/night-shift-calibration.md), [live feed](docs/live-parity.md), [replays](docs/replay-parity.md), [training data](docs/training-data.md).

## Credits and license

- **Match data and live feed:** [deadlock-api](https://deadlock-api.com) and its [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events) server, MIT licensed, with the patch in `server/`.
- **Night Shift matches, teams and results:** [edl.gg](https://edl.gg) and [dlns-stats.co.uk](https://dlns-stats.co.uk).
- **Pictures:** Valve's, from Deadlock, copied from the deadlock-api assets and the [Deadlock wiki](https://deadlock.wiki). Each team's logo is its own, from [edl.gg](https://edl.gg). [List of files](frontend/assets/README.md).
- **Fonts:** Poppins and Barlow Condensed, under the SIL Open Font License.

The code is under the MIT license, see [LICENSE](LICENSE). It does not cover Valve's pictures, the team logos or the fonts.
