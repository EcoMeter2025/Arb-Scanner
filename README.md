# Illinois Arbitrage Betting Scanner: Setup and Playbook

This is a free, do-it-yourself version of the paid "arb finder" apps. It pulls live odds from the sportsbooks that are legal in Illinois. It finds games where betting every side at different books locks in a profit whatever the result, and it tells you exactly how much to bet on each side. **It never places bets.** You place them yourself in each sportsbook app.

---

## 1. How arbitrage works (30-second version)

Books disagree on prices. Say BetMGM has the Bulls at **+175** and BetRivers has the Celtics at **-159**:

- $186 on the Bulls at +175 pays $511.50
- $314 on the Celtics at -159 pays $511.82
- You staked $500, so you profit about **$11.50 whoever wins**.

Real arbs are usually 0.5% to 3%. Profits are small per bet, so this is a grind, not a jackpot.

---

## 2. One-time setup (about 10 minutes)

1. **Install Python** (if you don't have it): download it from https://www.python.org/downloads. On Windows, tick **"Add Python to PATH"** during install. Macs usually already have `python3`.
2. **Put this folder on your computer**, for example in `Documents/arb-scanner`.
3. **Get a free API key** at https://the-odds-api.com. Pick the free plan (500 credits a month) and the key arrives by email.
4. **Open a terminal in the folder.** On a Mac, open Terminal and type `cd ~/Documents/arb-scanner`. On Windows, open the folder, click the address bar, type `cmd` and press Enter.
5. **Try the demo first** (uses fake odds and no credits):
   ```
   python3 arb_scanner.py --demo
   ```
   On Windows, use `python` instead of `python3`.

---

## 3. Everyday use

| What you want | Command |
|---|---|
| Real scan, $100 split | `python3 arb_scanner.py --key YOUR_KEY` |
| Bigger bankroll | `python3 arb_scanner.py --key YOUR_KEY --bankroll 500` |
| Only books you have accounts with | `... --books draftkings fanduel betmgm caesars` (Caesars key is `williamhill_us`) |
| Also scan spreads and totals | `... --markets h2h spreads totals` (costs 3x the credits) |
| Only NFL and NBA | `... --sports americanfootball_nfl basketball_nba` |
| Rescan every 30 min | `... --watch 30` |
| NBA 2nd-half lines too | `... --second-half basketball_nba` (about 3 credits **per game**, max 10 games by default) |
| Skip FanDuel (account blocked) | `... --books draftkings betmgm williamhill_us betrivers fanatics espnbet hardrockbet` |
| Stake calculator only | `python3 arb_scanner.py --calc +150 -130 --bankroll 200` |

To avoid typing the key every time, set it once:
- Mac: `export ODDS_API_KEY=YOUR_KEY` (add it to `~/.zshrc` to make it permanent)
- Windows: `setx ODDS_API_KEY YOUR_KEY`, then open a new terminal

Every arb found is also saved to `arbs_found.csv`, which opens in Excel or Google Sheets.

**Book keys:** `draftkings`, `fanduel`, `betmgm`, `williamhill_us` (Caesars), `betrivers`, `fanatics`, `espnbet` (ESPN BET/theScore), `hardrockbet`. bet365 and Circa are legal in Illinois, but The Odds API doesn't cover them for US users.

### Deep scan: quarters, halves, alt lines, overtime and player props
These markets are fetched one game at a time:
```
python3 arb_scanner.py --books draftkings fanduel williamhill_us --deep basketball_nba americanfootball_nfl --deep-markets halves quarters alts game_props nba_props nfl_props
```
- Presets: `halves`, `quarters`, `alts` (alt spreads/totals, team totals), `game_props` (overtime yes/no, total TDs, odd/even), `nhl_periods` (period 2-way and 3-way moneylines, both teams to score, period totals and spreads), `nba_props`, `nfl_props`. You can also list raw Odds API market keys.
- Alt lines are matched against main lines at the same number, for example NE -10.5 alt at Caesars against LAC +10.5 at FanDuel.
- **Cost:** 1 credit for each market that comes back with odds, **per game**. A full NFL game with every preset is about 30 to 40 credits. A slate of NFL games is several hundred credits. This needs a paid plan: START 20K is $30/month and START 100K is $59/month.
- **Coverage gaps (Nov 2026):** The API's Caesars feed has main lines, alt lines, some first-half and first-quarter NFL lines, and some player props. It has **no Caesars NBA quarter or half lines**. Circa isn't in the API at all. Game-level "total field goals" isn't offered; only per-kicker field goals at DraftKings.
- Period and prop odds refresh about once a minute, which is slow for live betting.

### Credit budget (free tier = 500 per month)
- Each sport scanned with moneylines costs **1 credit**. Out-of-season sports are skipped for free.
- A default scan of about 6 in-season sports costs about **6 credits**, so you get roughly **80 scans a month**, or 2 to 3 a day.
- Adding spreads and totals triples the cost. `--watch 30` all day burns through the free tier in about 2 days.
- The scanner prints your remaining credits after each run. The $30/month plan (20,000 credits) makes `--watch` practical if this turns out to be worth it.

### Phone alerts (free)
1. Install the **ntfy** app (iOS or Android) and subscribe to a hard-to-guess topic name, for example `kyle-arbs-8k2x`.
2. Run `python3 arb_scanner.py --watch 30 --ntfy kyle-arbs-8k2x`.

You get a push notification with the stakes whenever a new arb appears. Anyone who knows the topic name can read it, so keep it obscure.

---

## 4. Which Illinois books to open first

Arbs only exist **between books you have funded accounts at**, so more books means more arbs. Recommended order:

1. **BetMGM.** Often has outlier prices, and it has no Illinois per-bet fee ($2.50 minimum bet).
2. **Caesars.** No per-bet fee, and its lines often differ from DraftKings and FanDuel.
3. **BetRivers.** Frequently the "other side" of an arb, and no per-bet fee.
4. **FanDuel.** Sharp-ish lines and a big promo. Charges a $0.50 fee per bet, **waived on bets of $25 or more**.
5. **DraftKings.** Biggest market, but it charges a **$0.50 fee on every bet**, so size up to make that negligible.
6. **Fanatics, ESPN BET/theScore, Hard Rock Bet.** Add these next for more coverage. Fanatics charges $0.25 per bet.

The per-bet fees come from Illinois' per-wager tax, which some books pass on to bettors. The scanner already subtracts them in its profit math. Check each book's current terms, because they change.

Start with 3 or 4 books and $100 to $300 parked in each. You need money sitting at both books before an arb appears, because arbs disappear in minutes.

---

## 5. Start with signup promos (the easiest money)

Before chasing arbs, harvest the **new-user bonuses**. This is called "matched betting" or "promo hedging," and it's the lowest-risk profit available to a new bettor:

- **"Bet $X, get $Y in bonus bets"**: place the qualifying bet, then hedge the bonus bets.
- **Converting bonus bets:** bonus bets usually pay winnings only, not the stake. Use them on a **longshot** (+300 or longer) and hedge the other side at a different book with cash. You can typically lock in **60% to 75%** of the bonus value as cash. Example: a $100 bonus bet at +400 wins $400 (the $100 bonus isn't returned). Bet $240 cash on the other side at -150 at another book. If the longshot wins you net $400 - $240 = $160, and if the hedge wins you net $160 profit on the $240. Either way you lock in about $160, which is 64% of the bonus. The hedge amount is: bonus winnings / decimal odds of the hedge side (here 400 / 1.667 = $240).
- **Read the rules:** minimum odds, expiry dates, and whether the bonus is "first bet insurance" (refund on a loss) or "bet and get" (bonus regardless).

Across 6 to 8 Illinois books, promos alone can be worth several hundred dollars, and they barely trigger account limits.

---

## 6. Practical rules so you don't get burned

- **Account limits are the real risk.** Books don't ban arbing outright, but they *limit* winning bettors, sometimes to a few dollars per bet. To last longer:
  - Round stakes ($245, not $244.37). The scanner rounds to $1 by default; use `--round 5` to look more casual.
  - Mix in normal bets: popular games, the occasional parlay.
  - Avoid obscure markets (lower leagues, player props), which get flagged fastest.
  - Don't only bet the instant a line moves.
- **Verify before you bet.** Open both apps and confirm both prices are still there. **Place the side most likely to move first**, usually the outlier price. If the second price vanishes, you're holding a one-sided bet.
- **Edges over about 8% are flagged.** They're usually stale data or a pricing error the book may void ("palpable error"). Be very careful with those.
- **Match the rules.** Both sides must settle the same way: same market, same overtime rules, same line. In soccer, the moneyline is 3-way (home, draw, away), and the scanner handles that.
- **Pre-game only by default.** Live odds move too fast to arb by hand. `--live` exists but isn't recommended.
- **Taxes:** gambling winnings are taxable income, and the books issue W-2Gs only on big wins. Keep the CSV log as your record.
- **Illinois limits:** no prop bets on college players, and no betting on Illinois college teams.
- Only use money you can afford to have tied up. "Guaranteed" assumes you get both bets down at the shown prices and neither book voids a bet.

If gambling ever stops feeling like math, call or text the Illinois helpline at 1-800-GAMBLER.

---

## Phone app version (arb-scanner.html)

`arb-scanner.html` is the same scanner as a mobile web page. It has a provider picker (The Odds API, plus untested SportsGameOdds and OpticOdds adapters), every US book with a Select all button, deep scans, a cost estimate before each scan, credits used and remaining after it, auto-scan, and a stake calculator. Each person's key is saved only in their own browser, and nothing is stored in the file.

**To use it on a phone:**
1. Go to https://app.netlify.com/drop on a computer and drag `arb-scanner.html` onto the page. Netlify Drop is free; you get a link like `https://random-name.netlify.app/arb-scanner.html`. Make a free account so the link doesn't expire.
2. Open the link on your phone, then use Share, then **Add to Home Screen**. It opens like an app.
3. Send the same link to anyone else. They paste their own key, and it stays on their phone.

On a computer you can also just double-click the file to open it in a browser.

It can't run as a Claude artifact, because artifact pages aren't allowed to call outside sites like the odds APIs.

---

## Laptop assistant (Windows)

The laptop assistant watches for **pregame** arbs. When one appears it:
1. Beeps.
2. Re-checks both prices right then, which costs about 1 credit. If the arb is gone, it says NO-GO and skips it.
3. On GO, it prints the exact stakes and opens both bet slips **side by side** in Chrome or Edge, so you can check each one and tap **Place** twice.

**It never places a bet.** You check every slip and place each bet yourself. That keeps you inside the sportsbooks' rules, which ban bots and automated betting.

**Setup (one time):**
1. Install Python from python.org and tick **Add Python to PATH**.
2. Put `arb_scanner.py` and `Start Arb Assistant.bat` in the same folder.
3. In Chrome (or Edge), log in to DraftKings, FanDuel and Caesars, and install each site's **location check plugin** when it asks. Illinois sportsbooks won't let you bet from a laptop without it. Usually it's GeoComply's "PlayerLocationCheck".
4. Double-click **Start Arb Assistant.bat**, paste your Odds API key, and leave the window open. Close the window to stop.

**Credits:** each scan costs about 3 credits (NBA, NHL and NFL moneylines), plus about 1 for each recheck. That's 48 scans a day at every 30 minutes, so the free 500 credits last only about 3 days. The assistant stops on its own before it runs out. With just a few credits left, wait for the monthly reset or use the $30 plan. You can change the sports, books or interval by editing the last line of the .bat file in Notepad.

Tips: place the side with the longer odds first, because it moves most. Bet slip links sometimes open only the game page; if so, tap the bet yourself.

**Account balances:** add `--balance fanduel=100 draftkings=250` (with your real amounts) to the python line in the .bat file. Bets are then sized down so no bet is bigger than what's in that account. The arb stays an arb, just smaller. If the profit ends up under $1, it says "too small". In the phone app, fill in "Money in each account". Update the numbers whenever your balances change.
