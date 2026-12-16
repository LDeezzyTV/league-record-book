# The League Record Book

Our fantasy league's all-time record book: 2021–2025 from NFL.com, 2026 on from Sleeper.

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
| `data/history.json` | 2021–2025 NFL.com seasons |
| `data/sleeper.json` | Sleeper seasons (written automatically) |
| `data/players.json` | Player names cache (written automatically) |

## Editing `data/config.json`
- `managers`: one line per team. Don't change the `id`s (they tie people to their NFL.com history).
  `name` shows under the team; `sleeper` is their Sleeper username.
- `champions`: playoff champions before Sleeper, by team id, e.g. `"2023": "t2"`.
  Sleeper seasons fill in automatically.

Edit it right on GitHub (pencil icon → Commit changes). The site updates in about a minute.
