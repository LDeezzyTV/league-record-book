# =====================================================================
#  OLDER SEASONS exporter — run in Google Colab (Runtime > Run all)
#
#  League IDs found in Logan's NFL.com emails:
#    The League (8647926) was created July 2020, so 2020 is new here.
#    Before that, Joe's "NFL All-Stars" leagues were re-created each year.
#  2020 is tried in BOTH leagues, because All-Stars 19-20 was also
#  reactivated that year; the printout shows which one played games.
#
#  It prints the team names it finds for each year, so you can tell right
#  away whether an ID is right, then downloads nfl_history_older.zip.
#  Send that zip to Claude.
# =====================================================================
import urllib.request, urllib.error, gzip, json, hashlib, re, zipfile, time
from itertools import combinations
from concurrent.futures import ThreadPoolExecutor
from google.colab import files

LEAGUES = [
    # (season, league ID)
    (2020, "8647926"),   # The League (created by Logan)
    (2020, "7475036"),   # NFL All-Stars 19-20, reactivated for 2020
    (2019, "7475036"),   # NFL All-Stars 19-20
    (2018, "6188844"),   # NFL All-Stars 18-19
    (2017, "4831322"),   # NFL All-Stars 17-18
    (2016, "3973563"),   # NFL All-Stars 16-17
    (2015, "3201925"),   # NFL All-Star 15-16
]

WEEKS = range(1, 19)     # regular season + playoffs
TEAMS = range(1, 21)     # NFL.com team slots (leagues up to 20 teams)
BASE = "https://nfl-fantasy" + ".automatedinsights" + ".com/content" + "-prod"


def fetch(args):
    year, league_id, week, t1, t2 = args
    tag = hashlib.md5(league_id.encode()).hexdigest()[:4]
    url = f"{BASE}/{year}/week{week}/recap/{tag}/{league_id}/{t1}-{t2}.json.gzip"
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
            return {"year": year, "league_id": league_id, "week": week, "slots": [t1, t2], "data": json.loads(m.group(0))}
        except urllib.error.HTTPError:
            return None                      # no game between these two slots that week
        except Exception:
            time.sleep(1 + attempt)          # timeout / dropped connection: try again
    return {"year": year, "league_id": league_id, "week": week, "slots": [t1, t2], "error": "failed after 3 tries"}


found, failed = [], []
for year, league_id in LEAGUES:
    league_id = str(league_id).strip()
    if not league_id:
        print(f"{year}: no league ID yet, skipping")
        continue
    tasks = [(year, league_id, w, a, b) for w in WEEKS for a, b in combinations(TEAMS, 2)]
    with ThreadPoolExecutor(max_workers=32) as pool:
        res = [r for r in pool.map(fetch, tasks) if r]
    ok = [r for r in res if "error" not in r]
    failed += [r for r in res if "error" in r]
    found += ok
    if not ok:
        print(f"{year} (league {league_id}): NOTHING FOUND — double-check this ID and year")
        continue
    po = [g for g in ok if g["data"].get("playoff") is True]
    names = {}
    for g in sorted(ok, key=lambda g: g["week"]):
        for t in g["data"]["teams"]:
            names[t["id"]] = t["name"]
    weeks = sorted({g["week"] for g in ok})
    print(f"\n{year} (league {league_id}): {len(ok) - len(po)} regular-season games, {len(po)} playoff games, weeks {weeks[0]}–{weeks[-1]}")
    print("   teams:", " | ".join(names[k] for k in sorted(names)))

print(f"\nTotal: {len(found)} games")
if failed:
    print(f"WARNING: {len(failed)} requests kept failing. Run this cell again before sending the file.")

with zipfile.ZipFile("nfl_history_older.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("nfl_history_older.json", json.dumps({"leagues": LEAGUES, "games": found, "failed": failed}))
print("\nDone! Downloading nfl_history_older.zip — send it to Claude.")
files.download("nfl_history_older.zip")
