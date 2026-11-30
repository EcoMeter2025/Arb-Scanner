#!/usr/bin/env python3
"""
Illinois Arbitrage Betting Scanner
==================================
Finds "sure bets": games where betting every side at different sportsbooks
locks in a profit no matter who wins. It only FINDS them and tells you how
much to stake. You place the bets yourself, by hand.

Needs only Python 3.8+ (nothing to install). Odds come from The Odds API
(https://the-odds-api.com), which has a free tier of 500 credits per month.

Quick start:
    python3 arb_scanner.py --demo                 # try it with fake sample data
    python3 arb_scanner.py --key YOUR_KEY         # real scan, $100 bankroll
    python3 arb_scanner.py --bankroll 500         # key read from ODDS_API_KEY
    python3 arb_scanner.py --calc +150 -130 --bankroll 200   # stake calculator only

See README.md for the full guide.
"""

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://api.the-odds-api.com/v4"

# Sportsbooks live in Illinois that The Odds API covers (checked Nov 2026).
# key -> (display name, Illinois per-bet fee in $, bet size at/above which the fee is waived)
# Fees come from the Illinois per-wager tax that some books pass on to bettors.
# Check each book's current terms, because these change.
IL_BOOKS = {
    "draftkings":     ("DraftKings",   0.50, None),
    "fanduel":        ("FanDuel",      0.50, 25.0),
    "betmgm":         ("BetMGM",       0.00, None),
    "williamhill_us": ("Caesars",      0.00, None),
    "betrivers":      ("BetRivers",    0.00, None),
    "fanatics":       ("Fanatics",     0.25, None),
    "espnbet":        ("ESPN/theScore", 0.00, None),
    "hardrockbet":    ("Hard Rock Bet", 0.00, None),
}

# Sports scanned by default (only in-season ones return games).
DEFAULT_SPORTS = [
    "americanfootball_nfl",
    "americanfootball_ncaaf",
    "basketball_nba",
    "basketball_ncaab",
    "icehockey_nhl",
    "baseball_mlb",
    "soccer_epl",
    "soccer_usa_mls",
    "mma_mixed_martial_arts",
]

SUSPICIOUS_PROFIT_PCT = 8.0   # arbs bigger than this are usually stale odds or a bad line


# ---------------------------------------------------------------- odds math

def american_to_decimal(american: float) -> float:
    american = float(american)
    if american >= 100:
        return 1 + american / 100
    if american <= -100:
        return 1 + 100 / abs(american)
    raise ValueError(f"American odds must be <= -100 or >= +100, got {american}")


def decimal_to_american(dec: float) -> str:
    if dec >= 2:
        return f"+{round((dec - 1) * 100)}"
    return f"{round(-100 / (dec - 1))}"


def book_fee(book_key: str, stake: float) -> float:
    _, fee, waive_at = IL_BOOKS.get(book_key, (book_key, 0.0, None))
    if waive_at is not None and stake >= waive_at:
        return 0.0
    return fee


def calc_stakes(decimal_odds, bankroll, books=None, round_to=1.0):
    """Split a bankroll across all outcomes so every result pays the same.

    Returns dict with exact stakes, rounded stakes, and the worst-case profit
    after rounding and per-bet fees.
    """
    inv = [1 / d for d in decimal_odds]
    total_inv = sum(inv)
    exact = [bankroll * i / total_inv for i in inv]
    if round_to:
        rounded = [max(round_to, round(s / round_to) * round_to) for s in exact]
    else:
        rounded = exact[:]
    books = books or [None] * len(decimal_odds)
    fees = [book_fee(b, s) if b else 0.0 for b, s in zip(books, rounded)]
    total_out = sum(rounded) + sum(fees)
    payouts = [s * d for s, d in zip(rounded, decimal_odds)]
    profits = [p - total_out for p in payouts]
    return {
        "implied_total": total_inv,
        "edge_pct": (1 / total_inv - 1) * 100,
        "exact": exact,
        "stakes": rounded,
        "fees": fees,
        "total_out": total_out,
        "payouts": payouts,
        "profits": profits,
        "min_profit": min(profits),
    }


BALANCES = {}          # book key -> $ available, from --balance
MIN_WORTH = 1.00       # below this worst-case profit, a capped arb is called "too small"


def sized_stakes(prices, books, bankroll, round_to):
    """Like calc_stakes, but shrinks the whole bet so no leg (plus its fee) is more than
    what you have at that book. Keeps the arb's proportions, so it stays an arb."""
    res = calc_stakes(prices, bankroll, books, round_to)
    if not BALANCES:
        res["capped"] = False
        return res
    bank = bankroll
    for _ in range(400):
        per_book = {}
        for b, st, fee in zip(books, res["stakes"], res["fees"]):
            per_book[b] = per_book.get(b, 0) + st + fee
        over = [b for b, need in per_book.items() if b in BALANCES and need > BALANCES[b] + 1e-9]
        if not over:
            break
        ratio = min(BALANCES[b] / per_book[b] for b in over)
        bank = max(0.0, min(bank * ratio, bank - (round_to or 0.5)))
        if bank <= 0:
            break
        res = calc_stakes(prices, bank, books, round_to)
    res["capped"] = bank < bankroll
    res["bank"] = bank
    return res


# ---------------------------------------------------------------- API

def api_get(path, params):
    url = f"{API_BASE}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "arb-scanner/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            remaining = resp.headers.get("x-requests-remaining")
            used = resp.headers.get("x-requests-used")
            return json.loads(resp.read().decode()), remaining, used
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        if e.code == 401:
            sys.exit("API key was rejected. Double-check ODDS_API_KEY / --key.")
        if e.code == 429:
            sys.exit("Out of API credits (or too many requests). Free tier resets monthly.")
        if e.code == 422:
            return [], None, None  # sport not available / out of season
        sys.exit(f"API error {e.code}: {body[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"Could not reach The Odds API: {e.reason}")


def fetch_odds(key, sport, markets, books):
    params = {
        "apiKey": key,
        "bookmakers": ",".join(books),
        "markets": ",".join(markets),
        "oddsFormat": "decimal",
        "dateFormat": "iso",
        "includeLinks": "true",
    }
    return api_get(f"/sports/{sport}/odds", params)


def fetch_events(key, sport):
    data, _, _ = api_get(f"/sports/{sport}/events", {"apiKey": key})  # free
    return data


def fetch_event_odds(key, sport, event_id, markets, books):
    params = {
        "apiKey": key,
        "bookmakers": ",".join(books),
        "markets": ",".join(markets),
        "oddsFormat": "decimal",
        "dateFormat": "iso",
        "includeLinks": "true",
    }
    data, rem, used = api_get(f"/sports/{sport}/events/{event_id}/odds", params)
    return ([data] if isinstance(data, dict) and data else []), rem, used


def fetch_active_sports(key):
    data, _, _ = api_get("/sports", {"apiKey": key})  # this call is free
    return {s["key"] for s in data if s.get("active")}


# ---------------------------------------------------------------- arb finder

def find_arbs(events, sport, min_edge, include_live=False):
    """Return a list of arbitrage opportunities across bookmakers."""
    now = dt.datetime.now(dt.timezone.utc)
    arbs = []
    for ev in events:
        start = dt.datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if start <= now and not include_live:
            continue
        home = ev.get("home_team")
        # group[(market, line)][outcome_name] = best (price, book, point, last_update)
        groups = {}
        for bm in ev.get("bookmakers", []):
            for mk in bm.get("markets", []):
                # alternate lines compare against main lines (NE -10.5 alt vs LAC +10.5)
                mkey = mk["key"].replace("alternate_", "").replace("_alternate", "")
                for oc in mk.get("outcomes", []):
                    point = oc.get("point")
                    desc = oc.get("description")  # player name / team for props & team totals
                    if mkey.startswith("h2h"):
                        line = None
                    elif mkey.startswith("spreads"):
                        # Same game line: home -3.5 pairs with away +3.5
                        line = point if oc["name"] == home else -point
                    else:  # totals/props: Over 45.5 pairs with Under 45.5, Yes with No
                        line = point
                    g = groups.setdefault((mkey, desc, line), {})
                    best = g.get(oc["name"])
                    if best is None or oc["price"] > best["price"]:
                        g[oc["name"]] = {
                            "price": oc["price"],
                            "book": bm["key"],
                            "point": point,
                            "desc": desc,
                            "updated": mk.get("last_update") or bm.get("last_update"),
                            "raw_market": mk["key"],
                            "link": oc.get("link") or mk.get("link"),
                            "game": bm.get("link"),
                        }
        for (mkey, desc, line), sides in groups.items():
            if len(sides) < 2:
                continue
            # soccer moneylines are 3-way (home/away/draw): need all three
            if mkey.startswith("h2h") and (sport.startswith("soccer") or "3_way" in mkey) and len(sides) < 3:
                continue
            if len({s["book"] for s in sides.values()}) < 2:
                continue  # one book can't be arbed against itself (practically never happens)
            inv = sum(1 / s["price"] for s in sides.values())
            edge = (1 / inv - 1) * 100
            if edge >= min_edge:
                arbs.append({
                    "sport": sport,
                    "event_id": ev.get("id"),
                    "event": f'{ev.get("away_team")} @ {home}',
                    "start": start,
                    "market": mkey,
                    "line": (desc, line),
                    "sides": sides,
                    "edge": edge,
                })
    return arbs


# ---------------------------------------------------------------- output

_BASE = {"btts": "Both teams to score", "h2h_ot": "Moneyline incl. OT", "h2h": "Moneyline", "spreads": "Spread", "totals": "Total", "team_totals": "Team total",
         "h2h_3_way": "3-way moneyline"}
_PERIOD = {"q1": "1st-quarter", "q2": "2nd-quarter", "q3": "3rd-quarter", "q4": "4th-quarter",
           "h1": "1st-half", "h2": "2nd-half", "p1": "1st-period", "p2": "2nd-period", "p3": "3rd-period"}


def market_name(key):
    if key.startswith("player_"):
        return "Player prop: " + key[7:].replace("_", " ")
    base, _, period = key.rpartition("_")
    if period in _PERIOD and base in _BASE:
        return f"{_PERIOD[period]} {_BASE[base].lower()}"
    return _BASE.get(key, key.replace("_", " "))


class _Names(dict):
    def get(self, k, default=None):
        return market_name(k)


MARKET_NAMES = _Names()

# Extra markets fetched game-by-game with --deep. Each preset is a list of Odds API market keys.
# Cost: 1 credit per market that actually comes back with odds, per game.
DEEP_PRESETS = {
    "halves":   ["h2h_h1", "spreads_h1", "totals_h1", "h2h_h2", "spreads_h2", "totals_h2"],
    "quarters": ["h2h_q1", "h2h_q2", "h2h_q3", "h2h_q4", "totals_q1", "totals_q2", "totals_q3",
                 "totals_q4", "spreads_q1", "spreads_q2", "spreads_q3", "spreads_q4"],
    "alts":     ["alternate_spreads", "alternate_totals", "team_totals", "alternate_team_totals"],
    "game_props": ["overtime", "total_tds", "odd_even"],
    "nhl_periods": ["h2h_p1", "h2h_p2", "h2h_p3", "h2h_3_way_p1", "h2h_3_way_p2", "h2h_3_way_p3",
                    "h2h_3_way", "btts", "btts_p1", "btts_p2", "btts_p3", "totals_p1", "totals_p2",
                    "totals_p3", "spreads_p1", "spreads_p2", "spreads_p3"],
    # Alternate prop lines are matched against main prop lines at the same number.
    "nba_props": ["player_points", "player_rebounds", "player_assists", "player_threes",
                  "player_points_rebounds_assists", "player_points_alternate",
                  "player_rebounds_alternate", "player_assists_alternate", "player_threes_alternate",
                  "player_points_rebounds_assists_alternate"],
    "nfl_props": ["player_pass_tds", "player_pass_yds", "player_rush_yds", "player_reception_yds",
                  "player_receptions", "player_tds_over", "player_field_goals", "player_kicking_points",
                  "player_pass_tds_alternate", "player_pass_yds_alternate", "player_rush_yds_alternate",
                  "player_reception_yds_alternate", "player_receptions_alternate"],
}
SECOND_HALF_MARKETS = ["h2h_h2", "spreads_h2", "totals_h2"]


def deep_markets(names):
    out = []
    for n in names:
        for m in DEEP_PRESETS.get(n, [n]):
            if m not in out:
                out.append(m)
    return out


def fmt_side(name, s):
    label = f'{s["desc"]} {name}' if s.get("desc") else name
    if s["point"] is not None:
        label += f' {s["point"]:+g}' if name not in ("Over", "Under") else f' {s["point"]:g}'
    return label


def print_arb(a, bankroll, round_to):
    names = list(a["sides"].keys())
    sides = [a["sides"][n] for n in names]
    res = sized_stakes([s["price"] for s in sides], [s["book"] for s in sides], bankroll, round_to)
    local_start = a["start"].astimezone()
    flag = "  ⚠ VERY HIGH, likely stale or a bad line, double-check!" if a["edge"] > SUSPICIOUS_PROFIT_PCT else ""
    print("=" * 72)
    print(f'{a["event"]}  [{a["sport"]}]')
    print(f'Starts {local_start:%a %b %d %I:%M %p}  |  {MARKET_NAMES.get(a["market"], a["market"])}'
          f'  |  Edge {a["edge"]:.2f}%{flag}')
    print("-" * 72)
    for n, s, stake, fee, pay in zip(names, sides, res["stakes"], res["fees"], res["payouts"]):
        book = IL_BOOKS.get(s["book"], (s["book"],))[0]
        fee_txt = f" (+${fee:.2f} fee)" if fee else ""
        print(f'  Bet ${stake:>8.2f}{fee_txt:<14} on {fmt_side(n, s):<28} at {book:<14}'
              f' {decimal_to_american(s["price"]):>5}  -> pays ${pay:.2f}')
    print(f'  Total out ${res["total_out"]:.2f}  |  Guaranteed profit at least '
          f'${res["min_profit"]:.2f} after rounding and fees')
    if res.get("capped"):
        print(f'  Sized down to fit your book balances (was ${bankroll:.0f}, now ${res["total_out"]:.2f} total).')
        if 0 < res["min_profit"] < MIN_WORTH:
            print(f'  Too small to be worth it after sizing down (under ${MIN_WORTH:.2f}). Add money to the book that is limiting it.')
    if res["min_profit"] <= 0:
        print("  ✗ Rounding/fees wipe out the profit at this bankroll. Skip, or use a bigger bankroll.")
    return res


def log_csv(path, a, res):
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["found_at", "sport", "event", "start", "market", "edge_pct",
                        "sides", "stakes", "min_profit"])
        w.writerow([
            dt.datetime.now().isoformat(timespec="seconds"), a["sport"], a["event"],
            a["start"].isoformat(), a["market"], f'{a["edge"]:.2f}',
            " | ".join(f'{fmt_side(n, s)} @ {s["book"]} {s["price"]}' for n, s in a["sides"].items()),
            " | ".join(f"{x:.2f}" for x in res["stakes"]),
            f'{res["min_profit"]:.2f}',
        ])


def send_ntfy(topic, a, res):
    """Free phone push via the ntfy app (https://ntfy.sh). No account needed."""
    lines = [f'{a["event"]} - {MARKET_NAMES.get(a["market"], a["market"])} - edge {a["edge"]:.2f}%']
    for (n, s), stake in zip(a["sides"].items(), res["stakes"]):
        lines.append(f'${stake:.0f} {fmt_side(n, s)} @ {IL_BOOKS.get(s["book"], (s["book"],))[0]} '
                     f'{decimal_to_american(s["price"])}')
    lines.append(f'Min profit ${res["min_profit"]:.2f}')
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(topic)}",
        data="\n".join(lines).encode(),
        headers={"Title": "Arb found", "Priority": "high"},
    )
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:  # alerts are best-effort
        print(f"  (phone alert failed: {e})")


# ---------------------------------------------------------------- demo data

def demo_events():
    soon = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5)).isoformat()
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=26)).isoformat()

    def bm(key, outcomes, market="h2h"):
        return {"key": key, "markets": [{"key": market, "outcomes": outcomes}]}

    return [
        ("basketball_nba", [{
            "home_team": "Chicago Bulls", "away_team": "Boston Celtics", "commence_time": soon,
            "bookmakers": [
                bm("draftkings", [{"name": "Chicago Bulls", "price": 2.60}, {"name": "Boston Celtics", "price": 1.53}]),
                bm("fanduel",    [{"name": "Chicago Bulls", "price": 2.50}, {"name": "Boston Celtics", "price": 1.57}]),
                bm("betmgm",     [{"name": "Chicago Bulls", "price": 2.75}, {"name": "Boston Celtics", "price": 1.48}]),
                bm("betrivers",  [{"name": "Chicago Bulls", "price": 2.55}, {"name": "Boston Celtics", "price": 1.63}]),
            ]}]),
        ("americanfootball_nfl", [{
            "home_team": "Chicago Bears", "away_team": "Green Bay Packers", "commence_time": later,
            "bookmakers": [
                bm("williamhill_us", [{"name": "Over", "price": 2.08, "point": 41.5},
                                      {"name": "Under", "price": 1.80, "point": 41.5}], "totals"),
                bm("fanatics",       [{"name": "Over", "price": 1.87, "point": 41.5},
                                      {"name": "Under", "price": 2.00, "point": 41.5}], "totals"),
                bm("draftkings",     [{"name": "Chicago Bears", "price": 1.91, "point": 2.5},
                                      {"name": "Green Bay Packers", "price": 1.91, "point": -2.5}], "spreads"),
            ]}]),
        ("soccer_epl", [{
            "home_team": "Arsenal", "away_team": "Chelsea", "commence_time": later,
            "bookmakers": [
                bm("betmgm",      [{"name": "Arsenal", "price": 2.10}, {"name": "Chelsea", "price": 3.60}, {"name": "Draw", "price": 3.40}]),
                bm("hardrockbet", [{"name": "Arsenal", "price": 1.95}, {"name": "Chelsea", "price": 4.20}, {"name": "Draw", "price": 3.30}]),
                bm("espnbet",     [{"name": "Arsenal", "price": 2.00}, {"name": "Chelsea", "price": 3.80}, {"name": "Draw", "price": 3.90}]),
            ]}]),
    ]


# ---------------------------------------------------------------- main

def run_calc(args):
    odds = [american_to_decimal(o) if abs(float(o)) >= 100 else float(o) for o in args.calc]
    res = calc_stakes(odds, args.bankroll, round_to=args.round)
    print(f"Combined implied probability: {res['implied_total'] * 100:.2f}%  "
          f"({'ARB! ' if res['implied_total'] < 1 else 'no arb, '}edge {res['edge_pct']:.2f}%)")
    for i, (o, s, p) in enumerate(zip(args.calc, res["stakes"], res["payouts"]), 1):
        print(f"  Side {i}: bet ${s:.2f} at {o}  -> pays ${p:.2f}")
    print(f"  Total staked ${sum(res['stakes']):.2f}  |  worst-case profit ${res['min_profit']:.2f} "
          "(before any per-bet fees)")


# ---------------------------------------------------------------- laptop mode
# Finds an arb, re-checks both prices right then, and opens both bet slips side by side.
# It never places a bet: you check each slip and tap Place yourself.

BOOK_HOME = {
    "draftkings": "https://sportsbook.draftkings.com",
    "fanduel": "https://sportsbook.fanduel.com",
    "williamhill_us": "https://sportsbook.caesars.com/us/il/bet",
    "betmgm": "https://sports.il.betmgm.com",
    "betrivers": "https://il.betrivers.com",
    "fanatics": "https://sportsbook.fanatics.com",
    "espnbet": "https://espnbet.com",
    "hardrockbet": "https://app.hardrock.bet",
}
LAST_REMAINING = {"credits": None}


def side_url(s):
    for u in (s.get("link"), s.get("game"), BOOK_HOME.get(s["book"])):
        if u and str(u).startswith("https://"):
            return str(u).replace("{state}", "il")
    return None


def alert_sound():
    try:
        import winsound
        for f in (880, 1175, 880):
            winsound.Beep(f, 250)
    except Exception:
        print("\a", end="", flush=True)


def find_browser():
    """Chrome or Edge on Windows/Mac, so the two slips can open side by side."""
    cands = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    return next((c for c in cands if os.path.isfile(c)), None)


def screen_size():
    try:
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except Exception:
        return 1440, 900


def open_side_by_side(urls):
    import subprocess
    import webbrowser
    exe = find_browser()
    w, h = screen_size()
    col = w // max(1, len(urls))
    for i, u in enumerate(urls):
        if exe:
            # Uses your normal browser profile, so you stay logged in to each sportsbook.
            subprocess.Popen([exe, "--new-window", f"--window-position={i * col},0",
                              f"--window-size={col},{h - 40}", u])
        else:
            webbrowser.open_new(u)
        time.sleep(0.8)


def recheck(key, a, books):
    """Fetch the same game again and read the current price of each leg. ~1 credit per market."""
    markets = sorted({s["raw_market"] for s in a["sides"].values()})
    legs_books = sorted({s["book"] for s in a["sides"].values()})
    data, rem, _ = fetch_event_odds(key, a["sport"], a["event_id"], markets, legs_books)
    LAST_REMAINING["credits"] = rem or LAST_REMAINING["credits"]
    if not data:
        return None
    fresh = []
    for name, s in a["sides"].items():
        price = None
        for bm in data[0].get("bookmakers", []):
            if bm["key"] != s["book"]:
                continue
            for mk in bm.get("markets", []):
                if mk["key"] != s["raw_market"]:
                    continue
                for oc in mk.get("outcomes", []):
                    if oc["name"] == name and oc.get("point") == s["point"] and oc.get("description") == s["desc"]:
                        price = oc["price"]
                        if oc.get("link"):
                            s["link"] = oc["link"]
        fresh.append(price)
    return fresh


def laptop_handle(args, key, a):
    names = list(a["sides"])
    sides = [a["sides"][n] for n in names]
    print("\n" + "#" * 72)
    print(f"NEW ARB: {a['event']} - {MARKET_NAMES.get(a['market'])} - {a['edge']:.2f}% edge")
    alert_sound()
    if args.demo:
        prices = [s["price"] for s in sides]
        print("Demo: skipping the live price recheck.")
    else:
        print("Re-checking both prices right now...")
        prices = recheck(key, a, args.books)
        if not prices or any(p is None for p in prices):
            print("NO-GO: at least one price is no longer offered. Skipping.")
            return
    res = sized_stakes(prices, [s["book"] for s in sides], args.bankroll, args.round)
    if res.get("capped"):
        print(f"Sized down to fit your book balances: ${res['total_out']:.2f} total instead of ${args.bankroll:.0f}.")
        if 0 < res["min_profit"] < MIN_WORTH:
            print(f"NO-GO: after sizing down to your balances the profit is only ${res['min_profit']:.2f}. "
                  "Add money to the book that is limiting it.")
            return
    if res["min_profit"] <= 0:
        print(f"NO-GO: the prices moved and the arb is gone (worst case ${res['min_profit']:.2f}). Skipping.")
        return
    print(f"GO: worst-case profit ${res['min_profit']:.2f} on ${res['total_out']:.2f}. Place these yourself:")
    for n, s, p, st in zip(names, sides, prices, res["stakes"]):
        book = IL_BOOKS.get(s["book"], (s["book"],))[0]
        print(f"  {book:<14} ${st:>8.2f} on {fmt_side(n, s):<30} at {decimal_to_american(p)}")
    urls = [side_url(s) for s in sides]
    if all(urls):
        print("Opening both bet slips side by side. Check the price and stake on each, then tap Place.")
        print("Place the side that moves most first (usually the longer odds).")
        open_side_by_side(urls)
    else:
        print("No web link for one of these books. Open it yourself.")
    if args.ntfy:
        send_ntfy(args.ntfy, a, res)


def scan_once(args, key, books, seen):
    found = []
    if args.demo:
        batches = demo_events()
        print("DEMO MODE: fake odds, not real games.\n")
    else:
        active = fetch_active_sports(key)
        sports = [s for s in args.sports if s in active]
        skipped = [s for s in args.sports if s not in active]
        if skipped:
            print(f"Out of season / not listed, skipping (no credits used): {', '.join(skipped)}")
        cost = len(sports) * len(args.markets)
        print(f"Scanning {len(sports)} sport(s) x {len(args.markets)} market(s) = ~{cost} API credits")
        batches, remaining = [], None
        for s in sports:
            data, rem, _ = fetch_odds(key, s, args.markets, books)
            remaining = rem or remaining
            batches.append((s, data))
        deep = {}
        if args.second_half:
            for sp in args.second_half:
                deep.setdefault(sp, []).extend(SECOND_HALF_MARKETS)
        for sp in (args.deep or []):
            deep.setdefault(sp, []).extend(deep_markets(args.deep_markets))
        for s, mlist in deep.items():
            mlist = list(dict.fromkeys(mlist))
            if s not in active:
                continue
            events = fetch_events(key, s)
            now = dt.datetime.now(dt.timezone.utc)
            if not args.live:
                events = [e for e in events if dt.datetime.fromisoformat(
                    e["commence_time"].replace("Z", "+00:00")) > now]
            events = events[: args.max_games]
            print(f"Deep scan: {len(mlist)} extra market(s) x {len(events)} {s} game(s) = up to "
                  f"~{len(events) * len(mlist)} API credits (only markets with odds are charged)")
            for e in events:
                data, rem, _ = fetch_event_odds(key, s, e["id"], mlist, books)
                remaining = rem or remaining
                batches.append((s, data))
        if remaining is not None:
            LAST_REMAINING["credits"] = remaining
            print(f"API credits remaining this month: {remaining}")
    for sport, events in batches:
        found += find_arbs(events, sport, args.min_edge, args.live)
    found.sort(key=lambda a: -a["edge"])
    print(f"\nFound {len(found)} arb(s) at or above {args.min_edge}% edge "
          f"(bankroll ${args.bankroll:.0f}) - {dt.datetime.now():%I:%M %p}\n")
    handled = 0
    for a in found:
        if args.laptop and a["edge"] > args.max_edge:
            continue  # almost always stale odds or a bad line
        res = print_arb(a, args.bankroll, args.round)
        log_csv(args.log, a, res)
        sig = (a["event"], a["market"], a["line"], tuple(sorted((n, s["book"], s["price"]) for n, s in a["sides"].items())))
        if args.laptop:
            if (sig not in seen and res["min_profit"] > 0 and a["edge"] <= args.max_edge
                    and not a.get("live") and handled < 2):
                handled += 1
                laptop_handle(args, key, a)
        elif args.ntfy and sig not in seen and res["min_profit"] > 0:
            send_ntfy(args.ntfy, a, res)
        seen.add(sig)
    if found:
        print("=" * 72)
        print("Before betting: open BOTH apps, confirm the odds are still there, "
              "place the riskier/faster-moving side first.")
    return found


def main():
    p = argparse.ArgumentParser(description="Find arbitrage bets across Illinois sportsbooks.")
    p.add_argument("--key", default=os.environ.get("ODDS_API_KEY"), help="The Odds API key (or set ODDS_API_KEY)")
    p.add_argument("--bankroll", type=float, default=100, help="Total $ to split across both/all sides (default 100)")
    p.add_argument("--min-edge", type=float, default=0.5, help="Minimum profit %% to show (default 0.5)")
    p.add_argument("--markets", nargs="+", default=["h2h"], choices=["h2h", "spreads", "totals"],
                   help="Markets to scan. Each extra market costs 1 more credit per sport. Default: h2h (moneyline)")
    p.add_argument("--sports", nargs="+", default=DEFAULT_SPORTS, help="Sport keys to scan")
    p.add_argument("--books", nargs="+", default=list(IL_BOOKS), help="Bookmaker keys (default: all IL books). "
                   "Set this to just the books you have accounts with.")
    p.add_argument("--second-half", nargs="*", metavar="SPORT",
                   help="Also scan 2nd-half moneyline/spread/total, e.g. --second-half basketball_nba. "
                        "Costs ~3 credits PER GAME. Most books only post these near halftime.")
    p.add_argument("--deep", nargs="+", metavar="SPORT",
                   help="Game-by-game scan of extra markets for these sports, e.g. --deep basketball_nba")
    p.add_argument("--deep-markets", nargs="+", default=["halves", "quarters", "alts", "game_props"],
                   help="Presets and/or market keys for --deep: halves quarters alts game_props nhl_periods nba_props "
                        "nfl_props (default: halves quarters alts game_props)")
    p.add_argument("--max-games", type=int, default=10,
                   help="Max games per sport for --second-half (default 10, protects your credits)")
    p.add_argument("--round", type=float, default=1.0, help="Round stakes to this many $ (default 1, 0 = no rounding)")
    p.add_argument("--live", action="store_true", help="Include games already in progress (risky, odds move fast)")
    p.add_argument("--watch", type=float, metavar="MINUTES", help="Rescan every N minutes (watch your credits!)")
    p.add_argument("--ntfy", metavar="TOPIC", help="Send phone alerts to this ntfy.sh topic")
    p.add_argument("--log", default="arbs_found.csv", help="CSV log file (default arbs_found.csv)")
    p.add_argument("--demo", action="store_true", help="Use built-in fake odds (no API key needed)")
    p.add_argument("--balance", nargs="+", metavar="BOOK=AMOUNT", default=[],
                   help="Money available at each book, e.g. --balance fanduel=82 draftkings=240. "
                        "Stakes are sized down so no bet is bigger than that book's balance.")
    p.add_argument("--laptop", action="store_true",
                   help="Laptop assistant: beep on a new pregame arb, re-check both prices, and open both bet "
                        "slips side by side. You still place every bet yourself.")
    p.add_argument("--max-edge", type=float, default=8.0,
                   help="Ignore edges above this %% in --laptop mode; they are almost always stale (default 8)")
    p.add_argument("--calc", nargs="+", metavar="ODDS",
                   help="Stake calculator only: give the odds for each side, e.g. --calc +150 -130")
    args = p.parse_args()

    for item in args.balance:
        try:
            b, amt = item.split("=", 1)
            BALANCES[b.strip().lower()] = float(amt.replace("$", ""))
        except ValueError:
            sys.exit(f"Couldn't read --balance {item!r}. Use the form fanduel=82")
    if BALANCES:
        print("Book balances: " + ", ".join(f"{IL_BOOKS.get(b, (b,))[0]} ${v:.2f}" for b, v in BALANCES.items()))
    if args.calc:
        return run_calc(args)
    if args.laptop:
        args.live = False  # pregame only: live odds move too fast to place both legs by hand
    if not args.demo and not args.key:
        sys.exit("No API key. Get a free one at https://the-odds-api.com, then run:\n"
                 "  python3 arb_scanner.py --key YOUR_KEY\n"
                 "Or try it first with:  python3 arb_scanner.py --demo")

    seen = set()
    while True:
        scan_once(args, args.key, args.books, seen)
        if not args.watch or args.demo:
            break
        rem = LAST_REMAINING["credits"]
        need = len(args.sports) * len(args.markets) + (4 if args.laptop else 0)
        if rem is not None and float(rem) < need:
            print(f"\nStopping: {float(rem):.0f} credits left, and the next scan plus a recheck could need ~{need}.")
            break
        print(f"\nNext scan in {args.watch:g} min (Ctrl+C to stop)...\n")
        time.sleep(args.watch * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
