# =====================================================================
#  League history exporter — run once in Google Colab (Runtime > Run all)
#
#  Pulls EVERY NFL.com game for 2021–2025 — regular season AND playoffs —
#  with the full game data, and downloads one file: nfl_history.zip
#  Send that zip to Claude. Takes a few minutes.
# =====================================================================
import urllib.request, urllib.error, gzip, json, hashlib, re, zipfile, time
from itertools import combinations
from concurrent.futures import ThreadPoolExecutor
from google.colab import files

LEAGUE_ID = "8647926"
YEARS = [2021, 2022, 2023, 2024, 2025]
WEEKS = range(1, 19)          # covers regular season + playoffs
TEAMS = range(1, 20)          # NFL.com team slots
HASH = hashlib.md5(LEAGUE_ID.encode()).hexdigest()[:4]
BASE = "https://nfl-fantasy" + ".automatedinsights" + ".com/content" + "-prod"


def fetch(args):
    year, week, t1, t2 = args
    url = f"{BASE}/{year}/week{week}/recap/{HASH}/{LEAGUE_ID}/{t1}-{t2}.json.gzip"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
            try:
                text = gzip.decompress(raw).decode("utf-8")
            except Exception:
                text = raw.decode("utf-8", "replace")
            m = re.search(r"\{.*\}", text, re.DOTALL)
            if not m:
                return None
            return {"year": year, "week": week, "slots": [t1, t2], "data": json.loads(m.group(0))}
        except urllib.error.HTTPError:
            return None                      # no game between these two slots that week
        except Exception:
            time.sleep(1 + attempt)          # timeout / dropped connection: try again
    return {"year": year, "week": week, "slots": [t1, t2], "error": "failed after 3 tries"}


found, failed = [], []
print("Pulling every 2021–2025 game (regular season + playoffs)...\n")
for year in YEARS:
    tasks = [(year, w, a, b) for w in WEEKS for a, b in combinations(TEAMS, 2)]
    with ThreadPoolExecutor(max_workers=32) as pool:
        for res in pool.map(fetch, tasks):
            if not res:
                continue
            (failed if "error" in res else found).append(res)
    yr = [g for g in found if g["year"] == year]
    po = [g for g in yr if g["data"].get("playoff") is True]
    print(f"  {year}: {len(yr) - len(po):>3} regular-season games, {len(po):>2} playoff games"
          f"  (weeks {min(g['week'] for g in yr)}–{max(g['week'] for g in yr)})")

reg_total = sum(1 for g in found if g["data"].get("playoff") is not True)
print(f"\nTotal: {len(found)} games ({reg_total} regular season — your record book has 345)")
if failed:
    print(f"WARNING: {len(failed)} requests kept failing. Run this cell again before sending the file.")

with zipfile.ZipFile("nfl_history.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("nfl_history.json", json.dumps({"league_id": LEAGUE_ID, "games": found, "failed": failed}))
print("\nDone! Downloading nfl_history.zip — send it to Claude.")
files.download("nfl_history.zip")
