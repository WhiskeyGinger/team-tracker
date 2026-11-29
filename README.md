# Team Tracker

A live Discord scoreboard for my teams: Oklahoma City Thunder, Oklahoma Sooners football and softball, Pittsburgh
Steelers and Bayern Munich (Bundesliga, Champions League, DFB-Pokal).

- One **scoreboard** message per day (from 6 AM Central), edited in place: live score and clock, start time, TV channel,
  final result, and the rest of the week's games.
- **🟢 Game starting** and **🏁 FINAL** alerts.
- Data: ESPN's public scoreboards. No keys or paid data.

Setup: secret `DISCORD_WEBHOOK_URL`. Optional variable `PING_USER_ID` (your Discord user ID) to be @mentioned on starts
and finals. Teams live in `TEAMS` in tracker.py.
