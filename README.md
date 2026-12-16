# The League Record Book

Our fantasy league's all-time record book: 2015–2025 from NFL.com, 2026 on from Sleeper.

## How it stays up to date
Every 4 hours GitHub runs `scripts/update_sleeper.py`. It pulls the league from Sleeper,
saves the results in `data/sleeper.json`, and republishes the site. Nobody has to do anything.
It also follows the league into next season after it's renewed on Sleeper.

To update right now: **Actions** tab → **Update from Sleeper and publish** → **Run workflow**.

## Files
| File | What it is |
|---|---|
| `index.html` | The site |
| `data/config.json` | League setup: Sleeper league, manager names, pre-Sleeper champions. **The only file you should need to edit.** |
| `data/history.json` | 2015–2025 NFL.com seasons |
| `data/recaps.json` | NFL.com's write-up of every 2015–2025 game |
| `data/sleeper.json` | Sleeper seasons (written automatically) |
| `data/players.json` | Player names cache (written automatically) |

## Editing `data/config.json`
- `managers`: one line per team. Don't change the `id`s (they tie people to their NFL.com history).
  `name` shows under the team; `sleeper` is their Sleeper username.
- `champions`: playoff champions before Sleeper, by team id, e.g. `"2023": "t2"`.
  Sleeper seasons fill in automatically.

- `owners`: who had each team in the older NFL.com leagues (2015–2020), one line per team, listed
  in order of finish. Put a current manager's Sleeper username (e.g. `"logandunleavy"`), or a
  former member's name (e.g. `"Alex"`; use the same spelling every year so their seasons join up).
  Leave it `""` if nobody knows yet: that team still counts in its own season, just not in anyone's
  all-time record. The Standings tab lists every team that still needs an owner.

Edit it right on GitHub (pencil icon → Commit changes). The site updates in about a minute.
