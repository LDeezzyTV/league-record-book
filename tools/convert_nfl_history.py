"""Convert the Colab export (nfl_history.json) into the site's full history.

python3 convert_nfl_history.py nfl_history.json old_history.json out_history.json out_recaps.json

old_history.json is the totals-only history parsed from the original record book;
the conversion must reproduce it exactly (every season record, PF, PA, every
head-to-head record) or it stops.
"""
import json, sys
from collections import defaultdict

src, old_path, out_path, recap_path = sys.argv[1:5]
raw = json.load(open(src))["games"]
old = json.load(open(old_path))
r2 = lambda x: round(float(x or 0), 2)
# Lineup shape is read from the data (your league started 2 RB/WR/TE flex spots)
SLOTS = None
ELIG = {"QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"}, "K": {"K"}, "DEF": {"DEF"}, "R/W/T": {"RB", "WR", "TE"}}
WINNERS = {"Quarterfinal", "Semifinal", "Championship", "3rd place", "5th place"}

# ---------------------------------------------------------------- NFL.com team id -> franchise id
reg_raw = [g for g in raw if g["data"].get("playoff") is not True]
last_name = {}
for g in sorted(reg_raw, key=lambda g: g["week"]):
    for t in g["data"]["teams"]:
        last_name[(g["year"], t["id"])] = t["name"]
by_name = {(int(y), nm.lower()): f["id"] for f in old["franchises"] for y, nm in f["names"].items()}
fid_of = {}
for (y, tid), nm in last_name.items():
    f = by_name[(y, nm.lower())]
    assert fid_of.setdefault(tid, f) == f, f"team {tid} maps to two franchises"
assert len(set(fid_of.values())) == len(fid_of) == len(old["franchises"])

from collections import Counter
shape = Counter()
for g in raw:
    for t in g["data"]["teams"]:
        shape[tuple(sorted(p["slot"] for p in t["players"] if p["starter"]))] += 1
SLOTS = list(shape.most_common(1)[0][0])
ORDER = sorted(SLOTS, key=lambda s: len(ELIG[s]))
print("✓ starting lineup:", " ".join(SLOTS), f"({shape.most_common(1)[0][1]} of {sum(shape.values())} team-weeks)")

# ---------------------------------------------------------------- per-week rosters
players = {}                       # pid -> [name, pos, nfl team]
week_team = {}                     # (y, w, fid) -> {"pts", "starters": [(pid, pts)], "bench": [(pid, pts)], "acq": {pid: method}}
def pid_of(p):
    pid = f"n{p['id']}"
    name = p["name"] + (" D/ST" if p["position"] == "DEF" else "")
    players[pid] = [name, p["position"], p.get("team_abbr") or ""]
    return pid

games, playoff_raw, recaps = [], [], {}
for g in sorted(raw, key=lambda g: (g["year"], g["week"])):
    y, w, data = g["year"], g["week"], g["data"]
    side = []
    for t in data["teams"]:
        fid = fid_of[t["id"]]
        st, bn, acq = [], [], {}
        for p in t["players"]:
            pid = pid_of(p)
            acq[pid] = p.get("acquisition_method")
            if p["slot"] == "RES":
                continue
            (st if p["starter"] else bn).append((pid, r2(p["points"])))
        week_team[(y, w, fid)] = {"pts": r2(t["points"]), "starters": st, "bench": bn, "acq": acq, "coach": t.get("coach_points")}
        side.append((fid, t["name"], r2(t["points"])))
    (a, an, ap), (b, bn_, bp) = side
    paras = [p["text"] for p in data.get("paragraphs", []) if "Preview" not in p["key"]]
    recaps["|".join([str(y), str(w)] + sorted([a, b]))] = {"t": data.get("title", ""), "p": paras}
    if data.get("playoff") is True:
        playoff_raw.append({"y": y, "week": w, "a": a, "an": an, "ap": ap, "b": b, "bn": bn_, "bp": bp})
    else:
        games.append([y, w, a, an, ap, b, bn_, bp])

# ---------------------------------------------------------------- check against the original record book
years = sorted({g[0] for g in games})
for y in years:
    rows = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for _, _, a, _, ap, b, _, bp in (g for g in games if g[0] == y):
        rows[a][0 if ap > bp else 1] += 1; rows[b][0 if bp > ap else 1] += 1
        rows[a][2] += ap; rows[a][3] += bp; rows[b][2] += bp; rows[b][3] += ap
    for r in old["seasons"][str(y)]:
        got = rows[r["id"]]
        assert (got[0], got[1]) == (r["w"], r["l"]) and abs(got[2] - r["pf"]) < 0.02 and abs(got[3] - r["pa"]) < 0.02, (y, r, got)
h2h = defaultdict(lambda: [0, 0, 0.0])
for _, _, a, _, ap, b, _, bp in games:
    h2h[(a, b)][0 if ap > bp else 1] += 1; h2h[(a, b)][2] += ap - bp
    h2h[(b, a)][0 if bp > ap else 1] += 1; h2h[(b, a)][2] += bp - ap
for x in old["h2h"]:
    got = h2h[(x["a"], x["b"])]
    assert (got[0], got[1]) == (x["w"], x["l"]) and abs(got[2] - x["diff"]) < 0.05, (x, got)
print(f"✓ {len(games)} regular-season games reproduce every season record, PF/PA and all {len(old['h2h'])} head-to-head records")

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
print("✓ champions found:", champions, "| seasons with no championship game:", [y for y in years if str(y) not in champions])

# ---------------------------------------------------------------- player stats per season
def best_lineup(cands):
    used, total = set(), 0.0
    for s in ORDER:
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
    for (_, w, fid) in keys:
        d = week_team[(y, w, fid)]
        opt = max(best_lineup(d["starters"] + d["bench"]), d["pts"])
        lineups[fid][str(w)] = [d["pts"], opt]
        if d["coach"] is not None:
            coach_check.append(abs((d["pts"] - opt) - d["coach"]))
        if w <= last_reg:
            for pid, pts in d["starters"]:
                mvp[fid][pid][0] += pts; mvp[fid][pid][1] += 1
                pweeks.append([w, fid, pid, pts])

    def started(fid, pid, first, last=99):
        return r2(sum(pts for (yy, w, f), d in week_team.items() if yy == y and f == fid and first <= w <= last for p, pts in d["starters"] if p == pid))

    # who had whom, week by week -> trades and pickups
    seen = defaultdict(list)            # pid -> [(w, fid, acq)]
    for (_, w, fid) in keys:
        for pid, how in week_team[(y, w, fid)]["acq"].items():
            seen[pid].append((w, fid, how))
    trades, pickups, firsts = defaultdict(lambda: defaultdict(list)), [], set()
    for pid, hist in seen.items():
        hist.sort()
        prev = None
        for w, fid, how in hist:
            if prev and fid != prev[1] and how == "trade":
                trades[(w, frozenset((prev[1], fid)))][fid].append(pid)
            if how == "add_drop" and (fid, pid) not in firsts and (not prev or prev[1] != fid):
                firsts.add((fid, pid))
                pickups.append({"week": w, "rid": fid, "pid": pid, "bid": 0, "type": "add", "pts": started(fid, pid, w)})
            prev = (w, fid)
    trade_list = []
    for (w, pair), sides in sorted(trades.items(), key=lambda kv: kv[0][0]):
        trade_list.append({"week": w, "sides": [{"rid": f, "players": [[p, started(f, p, w)] for p in sides.get(f, [])], "picks": [], "faab": 0} for f in sorted(pair)]})
    draft_class, draft_best = defaultdict(float), []
    for (fid, pid) in {(f, p) for (yy, w, f), d in week_team.items() if yy == y for p, how in d["acq"].items() if how == "draft_pick"}:
        pts = started(fid, pid, 1, last_reg)
        draft_class[fid] += pts
        draft_best.append([fid, pid, pts])
    # every starter's record: starts, wins, losses, ties, points (regular season)
    result = {}
    for _, w, a, _, ap, b, _, bp in (g for g in games if g[0] == y):
        result[(w, a)] = "w" if ap > bp else "l" if ap < bp else "t"
        result[(w, b)] = "w" if bp > ap else "l" if bp < ap else "t"
    pst = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    pf = defaultdict(float)
    for (_, w, fid) in keys:
        r = result.get((w, fid))
        if not r:
            continue
        for pid, pts in week_team[(y, w, fid)]["starters"]:
            v = pst[(pid, fid)]
            v[0] += 1; v["wlt".index(r) + 1] += 1; v[4] += pts
            pf[fid] += pts
    for row in old["seasons"][str(y)]:
        assert abs(pf[row["id"]] - row["pf"]) < 0.1, (y, row["id"], pf[row["id"]], row["pf"])
    extras[str(y)] = {
        "pstats": [[pid, fid, *v[:4], r2(v[4])] for (pid, fid), v in sorted(pst.items())],
        "lineups": lineups,
        "mvps": {f: [[p, r2(v[0]), v[1]] for p, v in sorted(ps.items(), key=lambda kv: -kv[1][0])[:5]] for f, ps in mvp.items()},
        "player_weeks": sorted(pweeks, key=lambda x: -x[3])[:25],
        "trades": trade_list,
        "pickups": sorted(pickups, key=lambda p: -p["pts"])[:25],
        "draft_class": {f: r2(v) for f, v in draft_class.items()},
        "draft_best": sorted(draft_best, key=lambda x: -x[2])[:10],
    }
    print(f"  {y}: {len(trade_list)} trades, {len(pickups)} pickups, {sum(len(v) for v in lineups.values())} team-weeks of lineups")
print("✓ every team's starters add up to its points for every season")
print(f"✓ best-lineup math vs NFL.com's own 'coach points': {sum(c < 0.01 for c in coach_check)}/{len(coach_check)} match")

shown = set()
for e in extras.values():
    shown.update(p for ps in e["mvps"].values() for p, _, _ in ps)
    shown.update(x[2] for x in e["player_weeks"])
    shown.update(p for t in e["trades"] for s in t["sides"] for p, _ in s["players"])
    shown.update(p["pid"] for p in e["pickups"])
    shown.update(x[1] for x in e["draft_best"])
    shown.update(x[0] for x in e["pstats"])
out = {"source": "NFL.com", "years": years, "full": True, "totalGames": len(games),
       "franchises": old["franchises"], "games": games,
       "playoffs": [{k: p[k] for k in ("y", "week", "r", "label", "a", "an", "ap", "b", "bn", "bp", "win")} for p in playoffs],
       "champions": champions, "extras": extras, "players": {p: players[p] for p in sorted(shown)}}
json.dump(out, open(out_path, "w"), ensure_ascii=False, separators=(",", ":"))
json.dump(recaps, open(recap_path, "w"), ensure_ascii=False, separators=(",", ":"))
print(f"wrote {out_path} and {recap_path} ({len(recaps)} recaps)")
