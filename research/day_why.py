"""Why the bot did (not) trade on a day: decisions from the journal, grouped. Read-only, no login."""
from __future__ import annotations
import re, sqlite3, sys
from collections import Counter

day = sys.argv[1]
db = sqlite3.connect("data/journal.sqlite")
print("TRADES")
for r in db.execute("SELECT profile, idx, direction, entry_time, exit_time, pnl, exit_reason FROM trades WHERE day=? ORDER BY entry_time", (day,)):
    print(" ", r)
rows = db.execute("SELECT ts, profile, idx, action, detail FROM decisions WHERE day=? ORDER BY ts", (day,)).fetchall()
print(f"\nDECISIONS: {len(rows)}")
c = Counter()
for ts, prof, idx, act, det in rows:
    c[(prof, act, re.sub(r"-?[\d.]+", "#", det or ""))] += 1
for (prof, act, det), n in sorted(c.items(), key=lambda kv: (kv[0][0], -kv[1])):
    print(f"  {prof:12s} {act:10s} {n:4d}  {det[:160]}")
print("\nLAST 3 PER PROFILE/INDEX")
last = {}
for ts, prof, idx, act, det in rows:
    last.setdefault((prof, idx), []).append(f"{ts[11:16]} {act} {det}")
for k in sorted(last):
    for line in last[k][-3:]:
        print(f"  {k[0]:12s} {k[1]:10s} {line[:200]}")

print("\nLOG AFTER 13:50 (no rate-limit lines)")
from pathlib import Path
lp = Path("data/logs/optbot.log")
if lp.exists():
    lines = [l for l in lp.read_text(errors="ignore").splitlines() if l.startswith(day) and l[11:16] >= "13:50"
             and "access rate" not in l and "Too many" not in l]
    for l in lines[:80]:
        print("  " + l[11:260])
    print(f"  ... {len(lines)} lines")

print("\nCLOSED THIS DAY (any entry day)")
for r in db.execute("SELECT profile, idx, direction, day, entry_time, exit_time, pnl, exit_reason FROM trades "
                    "WHERE substr(exit_time,1,10)=? ORDER BY exit_time", (day,)):
    print(" ", r)
print("\nOPEN NOW")
for r in db.execute("SELECT profile, idx, direction, day, entry_time FROM trades WHERE exit_time IS NULL"):
    print(" ", r)
print("\nTOTALS BY ACCOUNT SINCE 2026-11-17 (closed trades)")
for r in db.execute("SELECT profile, COUNT(*), SUM(pnl>0), ROUND(SUM(pnl)), ROUND(MIN(pnl)), ROUND(MAX(pnl)) FROM trades "
                    "WHERE exit_time IS NOT NULL AND day>='2026-11-17' GROUP BY profile ORDER BY SUM(pnl) DESC"):
    print("  {:14s} trades {:3d}  winners {:3d}  net ₹{:>8}  worst {:>7}  best {:>7}".format(*r))
