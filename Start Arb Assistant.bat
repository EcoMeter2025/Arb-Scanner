@echo off
REM Arb Scanner laptop assistant. Double-click to start. Close this window to stop.
REM To size bets to your account balances, add e.g.  --balance fanduel=100 draftkings=250  to the python line below.
cd /d "%~dp0"
if "%ODDS_API_KEY%"=="" set /p ODDS_API_KEY=Paste your Odds API key and press Enter: 
echo.
echo Watching DraftKings, FanDuel and Caesars for pregame arbs every 30 minutes.
echo It beeps, rechecks both prices, and opens both bet slips. YOU place the bets.
echo.
python arb_scanner.py --laptop --books draftkings fanduel williamhill_us --sports basketball_nba icehockey_nhl americanfootball_nfl --bankroll 100 --watch 30
pause
