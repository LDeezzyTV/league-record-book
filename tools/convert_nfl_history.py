"""Convert the Colab exports (nfl_history.json, nfl_history_older.json, ...) into the site's full history.

python3 convert_nfl_history.py record_book_totals.json out_history.json out_recaps.json raw1.json [raw2.json ...]

record_book_totals.json is the totals-only history parsed from the original record book (2021-2025).
Those seasons must reproduce it exactly (every season record, PF, PA, every head-to-head record)
or this stops, and their teams get the franchise ids t1..t10.

Seasons that aren't in the record book (the older NFL.com leagues) keep NFL.com's own team
numbers as "o<year>-<team>". The site matches those to people with the "owners" list in
data/config.json, so owners can be filled in later without running this again.
"""
import json, sys
from collections import Counter, defaultdict

book_path, out_path, recap_path, *srcs = sys.argv[1:]
book = json.load(open(book_path))
BOOK_YEARS = {int(y) for y in book["seasons"]}
r2 = lambda x: round(float(x or 0), 2)
clean = lambda s: " ".join(str(s).split())
ELIG = {"QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"}, "K": {"K"}, "DEF": {"DEF"}, "R/W/T": {"RB", "WR", "TE"}}

# ---------------------------------------------------------------- load every export, once per game
raw, keys = [], set()
for src in srcs:
    for g in json.load(open(src))["games"]:
        k = (g["year"], g["week"], tuple(sorted(t["id"] for t in g["data"]["teams"])))
        if k not in keys:
            keys.add(k)
            raw.append(g)
raw.sort(key=lambda g: (g["year"], g["week"]))
print("✓ loaded", dict(sorted(Counter(g["year"] for g in raw).items())), "games per season")

# ---------------------------------------------------------------- NFL.com team id -> franchise id
last_name = {}
for g in raw:
    if g["data"].get("playoff") is not True:
        for t in g["data"]["teams"]:
            last_name[(g["year"], t["id"])] = t["name"]
by_name = {(int(y), nm.lower()): f["id"] for f in book["franchises"] for y, nm in f["names"].items()}
fid_of = {}
for (y, tid), nm in last_name.items():
    if y in BOOK_YEARS:
        f = by_name[(y, nm.lower())]
        assert fid_of.setdefault(tid, f) == f, f"team {tid} maps to two franchises"
assert len(set(fid_of.values())) == len(fid_of) == len(book["franchises"])
fid = lambda y, tid: fid_of[tid] if y in BOOK_YEARS else f"o{y}-{tid}"

# lineup shape per season, read from the data
shape = defaultdict(Counter)
for g in raw:
    for t in g["data"]["teams"]:
        shape[g["year"]][tuple(sorted(p["slot"] for p in t["players"] if p["starter"]))] += 1
SLOTS = {y: list(c.most_common(1)[0][0]) for y, c in shape.items()}
ORDER = {y: sorted(s, key=lambda s: len(ELIG[s])) for y, s in SLOTS.items()}
for sl in {tuple(s) for s in SLOTS.values()}:
    print("✓ starting lineup", " ".join(sl), "in", [y for y, s in sorted(SLOTS.items()) if tuple(s) == sl])

# ---------------------------------------------------------------- per-week rosters
players = {}                       # pid -> [name, pos, nfl team]
week_team = {}                     # (y, w, fid) -> {"pts", "starters", "bench", "acq", "coach"}
def pid_of(p):
    pid = f"n{p['id']}"
    players[pid] = [p["name"] + (" D/ST" if p["position"] == "DEF" else ""), p["position"], p.get("team_abbr") or ""]
    return pid

games, playoff_raw, recaps = [], [], {}
for g in raw:
    y, w, data = g["year"], g["week"], g["data"]
    side = []
    for t in data["teams"]:
        f = fid(y, t["id"])
        st, bn, acq = [], [], {}
        for p in t["players"]:
            pid = pid_of(p)
            acq[pid] = p.get("acquisition_method")
            if p["slot"] == "RES":
                continue
            (st if p["starter"] else bn).append((pid, r2(p["points"])))
        week_team[(y, w, f)] = {"pts": r2(t["points"]), "starters": st, "bench": bn, "acq": acq, "coach": t.get("coach_points")}
        side.append((f, t["name"], r2(t["points"])))
    (a, an, ap), (b, bn_, bp) = side
    paras = [p["text"] for p in data.get("paragraphs", []) if "Preview" not in p["key"]]
    recaps["|".join([str(y), str(w)] + sorted([a, b]))] = {"t": data.get("title", ""), "p": paras}
    if data.get("playoff") is True:
        playoff_raw.append({"y": y, "week": w, "a": a, "an": an, "ap": ap, "b": b, "bn": bn_, "bp": bp})
    else:
        games.append([y, w, a, an, ap, b, bn_, bp])

years = sorted({g[0] for g in games})
totals = defaultdict(lambda: [0, 0, 0.0, 0.0])          # (y, fid) -> w, l, pf, pa
for y, _, a, _, ap, b, _, bp in games:
    totals[(y, a)][0 if ap > bp else 1] += 1; totals[(y, b)][0 if bp > ap else 1] += 1
    totals[(y, a)][2] += ap; totals[(y, a)][3] += bp; totals[(y, b)][2] += bp; totals[(y, b)][3] += ap

# ---------------------------------------------------------------- check against the original record book
for y in sorted(BOOK_YEARS):
    for r in book["seasons"][str(y)]:
        got = totals[(y, r["id"])]
        assert (got[0], got[1]) == (r["w"], r["l"]) and abs(got[2] - r["pf"]) < 0.02 and abs(got[3] - r["pa"]) < 0.02, (y, r, got)
h2h = defaultdict(lambda: [0, 0, 0.0])
for y, _, a, _, ap, b, _, bp in games:
    if y in BOOK_YEARS:
        h2h[(a, b)][0 if ap > bp else 1] += 1; h2h[(a, b)][2] += ap - bp
        h2h[(b, a)][0 if bp > ap else 1] += 1; h2h[(b, a)][2] += bp - ap
for x in book["h2h"]:
    got = h2h[(x["a"], x["b"])]
    assert (got[0], got[1]) == (x["w"], x["l"]) and abs(got[2] - x["diff"]) < 0.05, (x, got)
print(f"✓ {sum(g[0] in BOOK_YEARS for g in games)} games in {min(BOOK_YEARS)}–{max(BOOK_YEARS)} reproduce every season record, PF/PA and all {len(book['h2h'])} head-to-head records")

# weeks NFL.com's archive no longer has
missing = {}
for y in years:
    per = Counter(g[1] for g in games if g[0] == y)
    gone = [w for w in range(1, max(per) + 1) if w not in per]
    short = [w for w, n in per.items() if n < max(per.values())]
    assert not short, (y, "weeks with some games missing", short)
    if gone:
        missing[str(y)] = gone
print("✓ weeks missing from NFL.com's archive:", missing or "none")

# ---------------------------------------------------------------- playoffs: label the bracket
playoffs, champions = [], {}
for y in years:
    ps = [p for p in playoff_raw if p["y"] == y]
    weeks = sorted({p["week"] for p in ps})
    win = lambda p: p["a"] if p["ap"] >= p["bp"] else p["b"]
    lose = lambda p: p["b"] if p["ap"] >= p["bp"] else p["a"]
    qf = [p for p in ps if p["week"] == weeks[0]]
    qw, ql = {win(p) for p in qf}, {lose(p) for p in qf}
    sf = [p for p in ps if len(weeks) > 1 and p["week"] == weeks[1] and ({p["a"], p["b"]} & qw)]
    sw, sl = {win(p) for p in sf}, {lose(p) for p in sf}
    for p in ps:
        both = {p["a"], p["b"]}
        if p in qf: label, r = "Quarterfinal", 1
        elif p in sf: label, r = "Semifinal", 2
        elif len(weeks) > 2 and p["week"] == weeks[2] and both <= sw and len(sw) == 2: label, r = "Championship", 3
        elif len(weeks) > 2 and p["week"] == weeks[2] and both <= sl and len(sl) == 2: label, r = "3rd place", 3
        elif len(weeks) > 2 and p["week"] == weeks[2] and both <= ql and len(ql) == 2: label, r = "5th place", 3
        else: label, r = "Consolation", (weeks.index(p["week"]) + 1)
        playoffs.append({**p, "label": label, "r": r, "win": win(p)})
        if label == "Championship":
            champions[str(y)] = win(p)
print("✓ champions found:", {y: (c if y and int(y) in BOOK_YEARS else last_name[(int(y), int(c.split('-')[1]))]) for y, c in champions.items()},
      "| seasons with no championship game:", [y for y in years if str(y) not in champions])

# ---------------------------------------------------------------- player stats per season
def best_lineup(cands, y):
    used, total = set(), 0.0
    for s in ORDER[y]:
        pick = max((c for c in cands if c[0] not in used and players[c[0]][1] in ELIG[s]), key=lambda c: c[1], default=None)
        if pick:
            used.add(pick[0]); total += pick[1]
    return r2(total)

extras, coach_check = {}, []
for y in years:
    reg_weeks = sorted({g[1] for g in games if g[0] == y})
    last_reg = max(reg_weeks)
    keys = sorted(k for k in week_team if k[0] == y)
    lineups, mvp, pweeks = defaultdict(dict), defaultdict(lambda: defaultdict(lambda: [0.0, 0])), []
    for (_, w, f) in keys:
        d = week_team[(y, w, f)]
        opt = max(best_lineup(d["starters"] + d["bench"], y), d["pts"])
        lineups[f][str(w)] = [d["pts"], opt]
        if d["coach"] is not None:
            coach_check.append(abs((d["pts"] - opt) - d["coach"]))
        if w <= last_reg:
            for pid, pts in d["starters"]:
                mvp[f][pid][0] += pts; mvp[f][pid][1] += 1
                pweeks.append([w, f, pid, pts])

    def started(f, pid, first, last=99):
        return r2(sum(pts for (yy, w, ff), d in week_team.items() if yy == y and ff == f and first <= w <= last for p, pts in d["starters"] if p == pid))

    # who had whom, week by week -> trades and pickups
    seen = defaultdict(list)            # pid -> [(w, fid, acq)]
    for (_, w, f) in keys:
        for pid, how in week_team[(y, w, f)]["acq"].items():
            seen[pid].append((w, f, how))
    trades, pickups, firsts = defaultdict(lambda: defaultdict(list)), [], set()
    for pid, hist in seen.items():
        hist.sort()
        prev = None
        for w, f, how in hist:
            if prev and f != prev[1] and how == "trade":
                trades[(w, frozenset((prev[1], f)))][f].append(pid)
            if how == "add_drop" and (f, pid) not in firsts and (not prev or prev[1] != f):
                firsts.add((f, pid))
                pickups.append({"week": w, "rid": f, "pid": pid, "bid": 0, "type": "add", "pts": started(f, pid, w)})
            prev = (w, f)
    trade_list = []
    for (w, pair), sides in sorted(trades.items(), key=lambda kv: kv[0][0]):
        trade_list.append({"week": w, "sides": [{"rid": f, "players": [[p, started(f, p, w)] for p in sides.get(f, [])], "picks": [], "faab": 0} for f in sorted(pair)]})
    draft_class, draft_best = defaultdict(float), []
    for (f, pid) in {(ff, p) for (yy, w, ff), d in week_team.items() if yy == y for p, how in d["acq"].items() if how == "draft_pick"}:
        pts = started(f, pid, 1, last_reg)
        draft_class[f] += pts
        draft_best.append([f, pid, pts])
    # every starter's record: starts, wins, losses, ties, points (regular season)
    result = {}
    for _, w, a, _, ap, b, _, bp in (g for g in games if g[0] == y):
        result[(w, a)] = "w" if ap > bp else "l" if ap < bp else "t"
        result[(w, b)] = "w" if bp > ap else "l" if bp < ap else "t"
    pst = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    pf = defaultdict(float)
    for (_, w, f) in keys:
        r = result.get((w, f))
        if not r:
            continue
        for pid, pts in week_team[(y, w, f)]["starters"]:
            v = pst[(pid, f)]
            v[0] += 1; v["wlt".index(r) + 1] += 1; v[4] += pts
            pf[f] += pts
    for (yy, f), t in totals.items():
        if yy == y:
            assert abs(pf[f] - t[2]) < 0.1, (y, f, pf[f], t[2])
    extras[str(y)] = {
        "pstats": [[pid, f, *v[:4], r2(v[4])] for (pid, f), v in sorted(pst.items())],
        "lineups": lineups,
        "mvps": {f: [[p, r2(v[0]), v[1]] for p, v in sorted(ps.items(), key=lambda kv: -kv[1][0])[:5]] for f, ps in mvp.items()},
        "player_weeks": sorted(pweeks, key=lambda x: -x[3])[:25],
        "trades": trade_list,
        "pickups": sorted(pickups, key=lambda p: -p["pts"])[:25],
        "draft_class": {f: r2(v) for f, v in draft_class.items()},
        "draft_best": sorted(draft_best, key=lambda x: -x[2])[:10],
    }
    print(f"  {y}: {sum(1 for g in games if g[0] == y)} games, {len(trade_list)} trades, {len(pickups)} pickups, {sum(len(v) for v in lineups.values())} team-weeks of lineups")
print("✓ every team's starters add up to its points in every season")
print(f"✓ best-lineup math vs NFL.com's own 'coach points': {sum(c < 0.01 for c in coach_check)}/{len(coach_check)} match")

# each older season's teams, by their last regular-season name (the names the owners list uses)
teams = {}
for (y, tid), nm in sorted(last_name.items()):
    if y not in BOOK_YEARS:
        teams.setdefault(str(y), {})[fid(y, tid)] = clean(nm)

shown = set()
for e in extras.values():
    shown.update(p for ps in e["mvps"].values() for p, _, _ in ps)
    shown.update(x[2] for x in e["player_weeks"])
    shown.update(p for t in e["trades"] for s in t["sides"] for p, _ in s["players"])
    shown.update(p["pid"] for p in e["pickups"])
    shown.update(x[1] for x in e["draft_best"])
    shown.update(x[0] for x in e["pstats"])
out = {"source": "NFL.com", "years": years, "full": True, "totalGames": len(games),
       "franchises": book["franchises"], "teams": teams, "missing": missing, "games": games,
       "playoffs": [{k: p[k] for k in ("y", "week", "r", "label", "a", "an", "ap", "b", "bn", "bp", "win")} for p in playoffs],
       "champions": champions, "extras": extras, "players": {p: players[p] for p in sorted(shown)}}
json.dump(out, open(out_path, "w"), ensure_ascii=False, separators=(",", ":"))
json.dump(recaps, open(recap_path, "w"), ensure_ascii=False, separators=(",", ":"))
print(f"wrote {out_path} and {recap_path} ({len(recaps)} recaps)")
