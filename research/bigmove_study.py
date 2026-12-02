"""Big-move day study (2 Dec 2026, Chinmay: "it misses huge move days, takes trades after the move happened").

Variants on the index 15-minute history (3 years), one ATM option bought (delta 0.5), ₹150 charges per lot:
  A  current adaptive trend rule (after 10:15, fixed target 2x risk, skip "jumpy" days)
  B  A but jumpy days allowed
  C  A with a trailing stop (1.5 ATR behind the best close) and no fixed target
  D  B + C
  E  early entry: first 15m close beyond the 9:15-9:45 range, 9:45-11:00, stop = other side of that range
     (capped at 1.5 ATR), trailing 1.5 ATR, no target
  F  E but only in the direction of the 1-hour EMA9/21
Everything squares off at 15:10. A "big day" = open-to-close move over 1.2x the 20-day average absolute move.
Reports per variant: trades, net ₹ and ₹/trade last year vs 2 years before, big days caught in the right direction,
and losing trades ("fake starts").
Usage: python research/bigmove_study.py --data sniper_data --report bigmove_report.md
"""
from __future__ import annotations

import argparse
import sys
from datetime import time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edge_study as es  # noqa: E402
import sniper_study as ss  # noqa: E402
import optbot.adaptive as adm  # noqa: E402
from optbot.sniper_rules import atr, ema  # noqa: E402

TRAIL_ATR = 1.5
OR_END = time(9, 45)
EARLY_LAST = time(11, 0)


def _end(b):
    return (b.ts + timedelta(minutes=15)).time()


def manage(b15, a, i, d, stop, tgt, trail):
    """Exit price and bar index for a trade entered at bar i's close."""
    n, day, best = len(b15), b15[i].ts.date(), b15[i].c
    m = i + 1
    while m < n:
        x = b15[m]
        if x.ts.date() != day:
            return b15[m - 1].c, m - 1
        if (x.l <= stop) if d == 1 else (x.h >= stop):
            return (min(stop, x.o) if d == 1 else max(stop, x.o)), m
        if tgt is not None and ((x.h >= tgt) if d == 1 else (x.l <= tgt)):
            return tgt, m
        if _end(x) >= ss.SQUARE_OFF:
            return x.c, m
        if trail:
            best = max(best, x.c) if d == 1 else min(best, x.c)
            k = TRAIL_ATR * (a[m] or 0)
            stop = max(stop, best - k) if d == 1 else min(stop, best + k)
        m += 1
    return b15[-1].c, n - 1


def sim_adaptive(b15, jumpy_ok, trail):
    old = adm.JUMPY_X
    adm.JUMPY_X = 1e9 if jumpy_ok else old
    try:
        ad = adm.Adaptive(b15, ("trend",))
        out, i, n = [], 0, len(b15)
        while i < n:
            d, _, stop, tgt = ad.signal(i)
            if not d:
                i += 1
                continue
            px, m = manage(b15, ad.a, i, d, stop, None if trail else tgt, trail)
            out.append((b15[i].ts.date(), d, d * (px - b15[i].c)))
            i = m + 1
        return out
    finally:
        adm.JUMPY_X = old


def sim_early(b15, with_trend):
    a = atr(b15)
    # 1-hour EMA direction from hourly closes, mapped back to 15m bars (only completed hours)
    hc, hidx, last_hour = [], [], None
    for j, b in enumerate(b15):
        if _end(b).minute == 15 or j + 1 == len(b15) or b15[j + 1].ts.date() != b.ts.date():
            hc.append(b.c)
            hidx.append(j)
    e9, e21 = ema(hc, 9), ema(hc, 21)
    hdir, k = [0] * len(b15), 0
    for j in range(len(b15)):
        while k + 1 < len(hidx) and hidx[k + 1] <= j:
            k += 1
        if hidx and hidx[k] <= j:
            hdir[j] = 1 if e9[k] > e21[k] else -1
    out, i, n = [], 0, len(b15)
    while i < n:
        b = b15[i]
        if not (OR_END < _end(b) <= EARLY_LAST) or i < 30:
            i += 1
            continue
        day = b.ts.date()
        orb = [x for x in b15[max(0, i - 8):i] if x.ts.date() == day and _end(x) <= OR_END]
        if len(orb) < 2:
            i += 1
            continue
        hi, lo = max(x.h for x in orb), min(x.l for x in orb)
        d = 1 if b.c > hi else -1 if b.c < lo else 0
        if d and with_trend and hdir[i - 1] != d:
            d = 0
        if not d:
            i += 1
            continue
        cap = TRAIL_ATR * (a[i] or 0)
        stop = max(lo, b.c - cap) if d == 1 else min(hi, b.c + cap)
        px, m = manage(b15, a, i, d, stop, None, True)
        out.append((day, d, d * (px - b.c)))
        # one early trade per day
        while m < n and b15[m].ts.date() == day:
            m += 1
        i = m
    return out


def big_days(b15):
    days = {}
    for b in b15:
        o, c = days.get(b.ts.date(), (b.o, b.c))
        days[b.ts.date()] = (o, b.c)
    ks = sorted(days)
    out = {}
    for j, dd in enumerate(ks):
        prev = [abs(days[x][1] - days[x][0]) for x in ks[max(0, j - 20):j]]
        mv = days[dd][1] - days[dd][0]
        if len(prev) >= 10 and abs(mv) > 1.2 * sum(prev) / len(prev):
            out[dd] = 1 if mv > 0 else -1
    return out


def analyze(data: Path, test_days: int = 250) -> str:
    lots = {}
    for line in (data / "lots.csv").read_text().splitlines():
        k, lot, kind = line.split(",")
        lots[k] = (int(lot), kind)
    idx = [k for k in es.INDEX_NAMES if k in lots and (data / f"{k}_5m.csv").exists() and lots[k][0] > 0]
    cost = ss.COST_RS["index"]
    variants = {
        "A now (after 10:15, fixed target, skip jumpy days)": lambda b: sim_adaptive(b, False, False),
        "B trade jumpy days too": lambda b: sim_adaptive(b, True, False),
        "C trailing stop, no fixed target": lambda b: sim_adaptive(b, False, True),
        "D jumpy days + trailing": lambda b: sim_adaptive(b, True, True),
        "E early entry 9:45-11:00, trailing": lambda b: sim_early(b, False),
        "F early entry with 1-hour trend, trailing": lambda b: sim_early(b, True),
    }
    out = ["# Big-move day study: 3 years, 5 indices", "",
           "Per trade per lot after charges (ATM option bought). Last year = last 250 trading days.", "",
           "| Variant | ₹/trade last year | ₹/trade 2 yrs before | Net ₹ last year | Big days caught (last yr) | Losing trades (last yr) |",
           "|---|---|---|---|---|---|"]
    data_k = {}
    for k in idx:
        b5 = ss.load_bars(data / f"{k}_5m.csv")
        days = sorted({b.ts.date() for b in b5})
        b15 = ss.resample(b5, 15)
        data_k[k] = (b15, days[-test_days], big_days(b15))
    nbig = sum(sum(1 for d in bd if d >= cut) for _, cut, bd in data_k.values())
    for label, fn in variants.items():
        te, tr, caught, losers = [], [], 0, 0
        for k, (b15, cut, bd) in data_k.items():
            lot = lots[k][0]
            for day, d, pts in fn(b15):
                rs = pts * ss.OPTION_DELTA * lot - cost
                if day >= cut:
                    te.append(rs)
                    losers += rs <= 0
                    caught += bd.get(day) == d and rs > 0
                else:
                    tr.append(rs)
        out.append(f"| {label} | {es.summ(te)} | {es.summ(tr)} | {sum(te):+,.0f} | {caught} of {nbig} | {losers} |")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="sniper_data")
    ap.add_argument("--report", default="bigmove_report.md")
    a = ap.parse_args()
    rep = analyze(Path(a.data))
    Path(a.report).write_text(rep)
    print(rep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
