#!/usr/bin/env python3
"""Pull the league from Sleeper and save what the record book shows into data/sleeper.json.

GitHub runs this every few hours (.github/workflows/update.yml). It only uses the
Python standard library. Run it yourself with:  python scripts/update_sleeper.py

For every Sleeper season of the league it saves: regular-season games, playoff
games and the champion, each team's actual vs best-possible lineup every week,
team MVPs, best single-player weeks, trades, waiver pickups, FAAB spent, and the
draft with how every pick scored.
"""
import json, os, time, urllib.request, urllib.error
from collections import defaultdict
from datetime import datetime, timezone, date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
API = os.environ.get("SLEEPER_API", "https://api.sleeper.app/v1").rstrip("/")
NOW = time.time()

STARTED = {"in_season": 3, "post_season": 3, "complete": 3, "drafting": 1, "pre_draft": 0}
SLOT_POS = {
    "QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"}, "K": {"K"}, "DEF": {"DEF"},
    "FLEX": {"RB", "WR", "TE"}, "WRRB_FLEX": {"RB", "WR"}, "REC_FLEX": {"WR", "TE"},
    "SUPER_FLEX": {"QB", "RB", "WR", "TE"}, "DL": {"DL"}, "LB": {"LB"}, "DB": {"DB"},
    "IDP_FLEX": {"DL", "LB", "DB"},
}
NOT_PLAYING = {"BN", "IR", "TAXI"}
MISSING = object()
r2 = lambda x: round(float(x or 0), 2)


def get(path, default=MISSING):
    """GET a Sleeper endpoint. Retries hiccups; returns `default` on 404 if one is given."""
    for attempt in range(5):
        try:
            req = urllib.request.Request(API + path, headers={"User-Agent": "league-record-book"})
            with urllib.request.urlopen(req, timeout=90) as r:
                body = r.read()
            return json.loads(body) if body.strip() else None
        except urllib.error.HTTPError as e:
            if e.code == 404 and default is not MISSING:
                return default
            if e.code < 500 and e.code != 429:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"Sleeper kept failing on {path}")


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(name, obj):
    path = os.path.join(DATA, name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(path + ".tmp", path)


# ------------------------------------------------------------------ which leagues
def find_leagues(cfg, state, known_ids):
    sc = cfg.get("sleeper", {})
    first = int(sc.get("firstSeason") or 2026)
    top = max(int(state["season"]), int(state.get("league_season") or 0))
    user = get(f"/user/{sc['username']}", default=None) if sc.get("username") else None

    start = None
    for lid in [sc.get("leagueId")] + list(reversed(known_ids)):
        if lid:
            start = get(f"/league/{lid}", default=None)
            if start:
                break
    if not start and user:
        ls = get(f"/user/{user['user_id']}/leagues/nfl/{first}", default=[]) or []
        named = [l for l in ls if (l.get("name") or "").lower() == (cfg.get("leagueName") or "").lower()]
        start = ls[0] if len(ls) == 1 else (named[0] if len(named) == 1 else None)
    if not start:
        raise SystemExit("Couldn't find the Sleeper league: set sleeper.leagueId in data/config.json")

    chain = [start]
    # Walk back: the link may point at next year's league that hasn't drafted yet
    while chain[0].get("previous_league_id") and int(chain[0]["season"]) > first:
        prev = get(f"/league/{chain[0]['previous_league_id']}", default=None)
        if not prev:
            break
        chain.insert(0, prev)
    # Walk forward into renewed seasons
    if user:
        s = int(chain[-1]["season"]) + 1
        while s <= top:
            ls = get(f"/user/{user['user_id']}/leagues/nfl/{s}", default=[]) or []
            nxt = [l for l in ls if l.get("previous_league_id") == chain[-1]["league_id"]]
            if not nxt:
                break
            nxt.sort(key=lambda l: STARTED.get(l.get("status"), 0), reverse=True)
            chain.append(nxt[0])
            s += 1
    best = {}   # one league per season, preferring one that has started
    for l in chain:
        s = int(l["season"])
        if s >= first and (s not in best or STARTED.get(l.get("status"), 0) > STARTED.get(best[s].get("status"), 0)):
            best[s] = l
    return [best[s] for s in sorted(best)]


# ------------------------------------------------------------------ download one season
def download_season(L, state, need):
    season, lid = int(L["season"]), L["league_id"]
    st = L.get("settings") or {}
    status = L.get("status")
    pws = int(st.get("playoff_week_start") or 0)
    last_reg = pws - 1 if pws > 1 else 17

    if status in ("pre_draft", "drafting"):
        done = 0
    elif status == "complete" or season < int(state["season"]) or state.get("season_type") in ("post", "off"):
        done = 18
    elif state.get("season_type") == "pre":
        done = 0
    else:
        done = max(0, int(state.get("week") or 1) - 1)      # weeks that are fully over

    s = {"L": L, "season": season, "lid": lid, "status": status, "last_reg": last_reg,
         "through_reg": min(done, last_reg), "through_all": 0, "weeks": {}, "bracket": [],
         "round_weeks": {}, "teams": [], "transactions": [], "picks": [],
         "slots": [x for x in (L.get("roster_positions") or []) if x not in NOT_PLAYING]}
    if not done:
        return s

    wb = (get(f"/league/{lid}/winners_bracket", default=[]) or []) if pws else []
    rounds = max((m.get("r") or 0 for m in wb), default=0)
    prt = int(st.get("playoff_round_type") or 0)
    for r in range(1, rounds + 1):
        if prt == 2:
            s["round_weeks"][r] = [pws + 2 * (r - 1), pws + 2 * (r - 1) + 1]
        else:
            w = pws + r - 1
            s["round_weeks"][r] = [w, w + 1] if prt == 1 and r == rounds else [w]
    last_week = max((max(v) for v in s["round_weeks"].values()), default=last_reg)
    s["through_all"] = min(done, last_week)
    s["bracket"] = wb

    users = {u["user_id"]: u for u in (get(f"/league/{lid}/users") or [])}
    for r in get(f"/league/{lid}/rosters") or []:
        u = users.get(r.get("owner_id")) or {}
        s["teams"].append({
            "rid": r["roster_id"], "uid": r.get("owner_id"), "user": u.get("display_name") or "",
            "team": ((u.get("metadata") or {}).get("team_name") or u.get("display_name") or f"Team {r['roster_id']}").strip(),
        })

    for w in range(1, s["through_all"] + 1):
        for m in get(f"/league/{lid}/matchups/{w}", default=[]) or []:
            rid = m["roster_id"]
            pts = m.get("custom_points") if m.get("custom_points") is not None else m.get("points")
            pp = m.get("players_points") or {}
            sids = m.get("starters") or []
            spts = m.get("starters_points") or []
            starters = [(p, r2(spts[i] if i < len(spts) else pp.get(p))) for i, p in enumerate(sids) if p and p != "0"]
            bench = [(p, r2(pp.get(p))) for p in (m.get("players") or []) if p not in set(sids)]
            need.update(p for p, _ in starters + bench)
            s["weeks"][(rid, w)] = {"pts": r2(pts), "mid": m.get("matchup_id"), "starters": starters, "bench": bench}

    for w in range(1, min(18, s["through_all"] + 1) + 1):
        for t in get(f"/league/{lid}/transactions/{w}", default=[]) or []:
            if t.get("status") == "complete" and t.get("type") in ("trade", "waiver", "free_agent"):
                t["_week"] = int(t.get("leg") or w)
                s["transactions"].append(t)
                need.update((t.get("adds") or {}).keys())

    for d in get(f"/league/{lid}/drafts", default=[]) or []:
        if d.get("status") == "complete" and str(d.get("season")) == str(season):
            s["picks"] = [p for p in (get(f"/draft/{d['draft_id']}/picks", default=[]) or []) if p.get("player_id")]
            need.update(p["player_id"] for p in s["picks"])
            break
    return s


def refresh_players(need, cache):
    """Names and positions. Sleeper's full player list is big, so it's only
    downloaded when a new player shows up, or once a week."""
    stale = NOW - cache.get("fetched", 0) > 7 * 86400
    missing = [p for p in need if p not in cache.get("players", {})]
    if need and (missing or stale):
        print(f"Downloading Sleeper player list ({len(missing)} players not saved yet)...")
        allp = get("/players/nfl") or {}
        keep = dict(cache.get("players", {}))
        for pid in need:
            p = allp.get(pid)
            if not p:
                continue
            if p.get("position") == "DEF":
                name = f"{p.get('first_name', '')} {p.get('last_name', '')} D/ST".strip()
            else:
                name = p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
            keep[pid] = [name, p.get("position") or "", p.get("team") or "", p.get("fantasy_positions") or []]
        cache = {"fetched": NOW, "players": keep}
    return cache


# ------------------------------------------------------------------ work out the stats
def build_season(s, players):
    weeks, through_reg, through_all = s["weeks"], s["through_reg"], s["through_all"]
    out = {"season": s["season"], "league_id": s["lid"], "name": s["L"].get("name"), "status": s["status"],
           "last_reg": s["last_reg"], "through_reg": through_reg, "through_all": through_all,
           "teams": s["teams"], "games": [], "playoffs": [], "champion": None, "runner_up": None,
           "lineups": {}, "mvps": {}, "player_weeks": [], "trades": [], "pickups": [], "faab": {}, "draft": [], "pstats": [], "playoff_teams": [], "bracket": []}

    for p in s["picks"]:   # draft metadata names anyone Sleeper's list didn't have
        md, pid = p.get("metadata") or {}, p["player_id"]
        if pid not in players and (md.get("first_name") or md.get("last_name")):
            players[pid] = [f"{md.get('first_name', '')} {md.get('last_name', '')}".strip(),
                            md.get("position") or "", md.get("team") or "", [md["position"]] if md.get("position") else []]

    # Regular-season games
    by = defaultdict(list)
    for (rid, w), d in weeks.items():
        if w <= through_reg and d["mid"] is not None:
            by[(w, d["mid"])].append((rid, d["pts"]))
    for (w, _), pair in sorted(by.items()):
        if len(pair) == 2 and (pair[0][1] or pair[1][1]):
            out["games"].append([w, pair[0][0], pair[0][1], pair[1][0], pair[1][1]])

    # Playoffs
    rounds = max(s["round_weeks"], default=0)
    label_for = {rounds: "Championship", rounds - 1: "Semifinal", rounds - 2: "Quarterfinal"}
    for m in s["bracket"]:
        a, b, r = m.get("t1"), m.get("t2"), m.get("r")
        if not isinstance(a, int) or not isinstance(b, int) or r not in s["round_weeks"]:
            continue
        wks = s["round_weeks"][r]
        if max(wks) > through_all:
            continue
        p = m.get("p")
        out["playoffs"].append({
            "r": r, "label": {1: "Championship", 3: "3rd place", 5: "5th place"}.get(p) or label_for.get(r, f"Round {r}"),
            "weeks": wks, "a": a, "ap": r2(sum(weeks.get((a, w), {}).get("pts", 0) for w in wks)),
            "b": b, "bp": r2(sum(weeks.get((b, w), {}).get("pts", 0) for w in wks)), "win": m.get("w")})
        if p == 1 and m.get("w"):
            out["champion"], out["runner_up"] = m["w"], m.get("l")
    out["playoffs"].sort(key=lambda g: (g["r"], {"Championship": 0, "3rd place": 1}.get(g["label"], 2)))
    # every team placed in the winners bracket (byes included), so the site can tell who missed
    out["playoff_teams"] = sorted({m[k] for m in s["bracket"] for k in ("t1", "t2") if isinstance(m.get(k), int)})
    # the bracket's shape (who plays whom, byes, where each team came from) so the site can draw it
    out["bracket"] = [{k: m[k] for k in ("r", "m", "t1", "t2", "w", "l", "p", "t1_from", "t2_from") if m.get(k) is not None}
                      for m in s["bracket"] if isinstance(m, dict)]

    # Best possible lineup each week
    def positions(pid):
        p = players.get(pid)
        return set(p[3]) if p and p[3] else ({p[1]} if p and p[1] else set())
    order = sorted(s["slots"], key=lambda x: len(SLOT_POS[x]) if x in SLOT_POS else 99)

    def best_lineup(cands):
        used, total = set(), 0.0
        for slot in order:
            ok = SLOT_POS.get(slot)
            pick = max((c for c in cands if c[0] not in used and (ok is None or positions(c[0]) & ok)),
                       key=lambda c: c[1], default=None)
            if pick:
                used.add(pick[0]); total += pick[1]
        return r2(total)

    mvp = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))
    pweeks = []
    for (rid, w), d in sorted(weeks.items()):
        if order:
            out["lineups"].setdefault(str(rid), {})[str(w)] = [d["pts"], max(best_lineup(d["starters"] + d["bench"]), d["pts"])]
        if w <= through_reg:
            for pid, pts in d["starters"]:
                mvp[rid][pid][0] += pts; mvp[rid][pid][1] += 1
                pweeks.append([w, rid, pid, pts])
    for rid, ps in mvp.items():
        out["mvps"][str(rid)] = [[pid, r2(v[0]), v[1]] for pid, v in sorted(ps.items(), key=lambda kv: -kv[1][0])[:5]]
    out["player_weeks"] = sorted(pweeks, key=lambda x: -x[3])[:25]

    # every starter's record with each team: starts, wins, losses, ties, points (regular season)
    result = {}
    for w, a, ap, b, bp in out["games"]:
        result[(a, w)] = "w" if ap > bp else "l" if ap < bp else "t"
        result[(b, w)] = "w" if bp > ap else "l" if bp < ap else "t"
    pst = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    for (rid, w), d in weeks.items():
        r = result.get((rid, w))
        if r:
            for pid, pts in d["starters"]:
                v = pst[(pid, rid)]
                v[0] += 1; v["wlt".index(r) + 1] += 1; v[4] += pts
    out["pstats"] = [[pid, rid, *v[:4], r2(v[4])] for (pid, rid), v in sorted(pst.items(), key=lambda kv: (kv[0][0], kv[0][1]))]

    def started(rid, pid, first, last):
        return r2(sum(pts for w in range(first, last + 1) for p, pts in weeks.get((rid, w), {}).get("starters", []) if p == pid))

    # Trades and pickups (points = what the player scored in the new team's starting lineup afterwards)
    spent, pickups = defaultdict(int), []
    for t in sorted(s["transactions"], key=lambda t: (t["_week"], t.get("status_updated") or t.get("created") or 0)):
        leg, adds = t["_week"], t.get("adds") or {}
        if t["type"] == "trade":
            sides = {rid: {"rid": rid, "players": [], "picks": [], "faab": 0} for rid in t.get("roster_ids") or []}
            for pid, rid in adds.items():
                sides.setdefault(rid, {"rid": rid, "players": [], "picks": [], "faab": 0})["players"].append([pid, started(rid, pid, leg, through_all)])
            for pk in t.get("draft_picks") or []:
                if pk.get("owner_id") in sides:
                    sides[pk["owner_id"]]["picks"].append(f"{pk.get('season')} round {pk.get('round')} pick")
            for fb in t.get("waiver_budget") or []:
                if fb.get("receiver") in sides:
                    sides[fb["receiver"]]["faab"] += int(fb.get("amount") or 0)
            out["trades"].append({"week": leg, "sides": list(sides.values())})
        else:
            bid = int((t.get("settings") or {}).get("waiver_bid") or 0) if t["type"] == "waiver" else 0
            for pid, rid in adds.items():
                spent[rid] += bid
                pickups.append({"week": leg, "rid": rid, "pid": pid, "bid": bid, "type": t["type"],
                                "pts": started(rid, pid, leg, through_all)})
    out["pickups"] = sorted(pickups, key=lambda p: -p["pts"])[:25]
    out["faab"] = {str(k): v for k, v in sorted(spent.items())}

    # Draft: every pick and its regular-season starting-lineup points (for the drafting team, and for anyone)
    for p in sorted(s["picks"], key=lambda p: p.get("pick_no") or 0):
        pid, rid = p["player_id"], p.get("roster_id")
        total = r2(sum(pts for (r, w), d in weeks.items() if w <= through_reg for pp, pts in d["starters"] if pp == pid))
        out["draft"].append({"pick": p.get("pick_no"), "round": p.get("round"), "rid": rid, "pid": pid,
                             "pts_team": started(rid, pid, 1, through_reg), "pts_total": total})
    return out


def main():
    cfg = load("config.json", {})
    old = load("sleeper.json", {})
    state = get("/state/nfl")
    leagues = find_leagues(cfg, state, old.get("league_ids", []))
    print("Leagues:", ", ".join(f"{l['season']} {l['league_id']} ({l.get('status')})" for l in leagues))

    need = set()
    raw = [download_season(L, state, need) for L in leagues]
    cache = refresh_players(need, load("players.json", {"fetched": 0, "players": {}}))
    players = dict(cache["players"])
    seasons = []
    for s in raw:
        out = build_season(s, players)
        seasons.append(out)
        print(f"  {out['season']}: {len(out['games'])} games through week {out['through_reg']}, "
              f"{len(out['playoffs'])} playoff games, {len(out['trades'])} trades, "
              f"{len(out['pickups'])} pickups, {len(out['draft'])} draft picks")

    shown = set()
    for s in seasons:
        shown.update(p for ps in s["mvps"].values() for p, _, _ in ps)
        shown.update(x[2] for x in s["player_weeks"])
        shown.update(pl for t in s["trades"] for sd in t["sides"] for pl, _ in sd["players"])
        shown.update(p["pid"] for p in s["pickups"] + s["draft"])
        shown.update(x[0] for x in s.get("pstats", []))
    new = {"league_ids": [l["league_id"] for l in leagues], "seasons": seasons,
           "players": {p: players[p][:3] for p in sorted(shown) if p in players}}

    if {k: v for k, v in old.items() if k != "updated"} == new:
        print("No changes.")
    else:
        new["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save("sleeper.json", new)
        save("players.json", cache)
        print("Saved data/sleeper.json")

    # GitHub pauses scheduled jobs after 60 days with no commits, so write a dated file monthly
    hb = os.path.join(DATA, "heartbeat.txt")
    try:
        last = date.fromisoformat(open(hb).read().strip())
    except (FileNotFoundError, ValueError):
        last = date(2000, 1, 1)
    if (date.today() - last).days > 25:
        with open(hb, "w") as f:
            f.write(date.today().isoformat() + "\n")


if __name__ == "__main__":
    main()
