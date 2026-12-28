#!/usr/bin/env python3
"""Pondering: go ponder, ponderhit, stop.  No python-chess needed.     ENGINE=./zeval python3 tests/t_ponder.py   (about 1 minute)

With Threads 1 and 4:
  1. ponderhit after 0.05 s, 0.3 s and at least 6 s of pondering on a 60 s clock: no bestmove before it, one after it.  The clock counts from the go:
     after 0.05 s the engine still searches (more than 100 ms); in 6 s or more the search went on past the time it would have used: more than twice
     the nodes of the same search with go alone.  On a 4 s clock the hard limit (at most 56 % of the clock) is gone after 3 s of pondering:
     ponderhit then gives the bestmove at once (under 150 ms).  Under the hard limit the answer may wait for the end of the iteration: on the
     60 s clock that is usually 1 to 3 s and at most the hard limit of 6.5 s, so the checks wait up to SLOW s for a bestmove, and the long
     ponder search lasts at least three times as long as the plain search did.  The nodes are those of the last info line, which comes at the end of
     an iteration: ponderhit waits until a line shows more than twice the nodes, LONG s at most (a search that has ended never shows it).
  2. ponder miss: stop answers at once; go ponder with movetime, depth, nodes, searchmoves: the limit acts from ponderhit on;
     go ponder infinite: ponderhit does not end it, stop does.
  3. a finished game (mate, stalemate), a single legal move and a mate in 1: no bestmove before ponderhit (and before stop under go infinite).
  4. isready during pondering and while a finished ponder search waits; ponderhit in the same write as go ponder; a later go movetime is
     unchanged; 150 go ponder followed at random by ponderhit or stop: exactly one bestmove per go.
  5. the option Ponder is announced and accepted; EOF while pondering: bestmove, then exit.
Exit code 0 = everything passed."""
import os, sys, time, random, subprocess, threading, queue
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _eng import ENGINE, need_engine
need_engine(ENGINE)

class E:
    def __init__(s):
        s.p = subprocess.Popen(ENGINE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        s.q = queue.Queue(); s.nodes = 0                 # nodes: of the last info line read (set before its line is queued)
        threading.Thread(target=s.reader, daemon=True).start()
        s.send("uci"); s.wait("uciok")
    def reader(s):
        for l in s.p.stdout:
            w = l.split()
            if w[:1] == ["info"] and "nodes" in w: s.nodes = int(w[w.index("nodes") + 1])
            s.q.put((time.time(), l.rstrip()))
    def send(s, *ls):
        for l in ls: s.p.stdin.write(l + "\n")
        s.p.stdin.flush()
    def wait(s, pre, t=8):
        end = time.time() + t
        while True:
            try: ts, l = s.q.get(timeout=max(0, end - time.time()))
            except queue.Empty: return None, None
            if l.startswith(pre): return ts, l
    def drain(s, secs):
        """the lines of the next secs seconds, or up to a bestmove -> (deepest depth of an info line, a bestmove came)"""
        end = time.time() + secs; d = 0
        while True:
            try: ts, l = s.q.get(timeout=max(0, end - time.time()))
            except queue.Empty: return d, False
            w = l.split()
            if l.startswith("info") and "depth" in w: d = max(d, int(w[w.index("depth") + 1]))
            if l.startswith("bestmove"): return d, True
    def close(s):
        s.send("quit")
        try: s.p.wait(2)
        except Exception: s.p.kill()

fails = []
ms_ = lambda ms: "no answer" if ms is None else f"{ms:.0f} ms"
SP = "position startpos moves e2e4 e7e5"
CLK = "wtime 60000 btime 60000 winc 0 binc 0"
SLOW = 15                     # s, well above the hard limit on CLK (6.5 s)
LONG = 60                     # s, for the info line that shows twice the nodes of the plain search: one iteration can take longer than all before it
def chk(n, ok, info=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  [{info}]" if info else ""))
    if not ok: fails.append(n)
def new(threads):
    e = E(); e.send(f"setoption name Threads value {threads}", SP, "isready"); e.wait("readyok"); return e
def bm(e, cmd, t=SLOW):
    t0 = time.time(); e.send(cmd) if cmd else None
    ts, l = e.wait("bestmove", t); return (None if l is None else 1000*(ts-t0)), l
e = E(); e.send("uci"); ts, l = e.wait("option name Ponder", 3)
chk("option Ponder announced (type check, default false)", l == "option name Ponder type check default false", l)
e.send("setoption name Ponder value true", "isready"); chk("setoption Ponder accepted", e.wait("readyok", 3)[1] is not None); e.close()
for th in (1, 4):
    print(f"--- Threads={th}")
    e = new(th)
    def silent(go, secs=2.0):
        e.send(go); ms, l = bm(e, None, secs); return l is None
    t0 = time.time(); e.send("ucinewgame", SP, f"go {CLK}"); dplain, b = e.drain(SLOW); nplain = e.nodes; tplain = time.time() - t0
    chk("plain clock search answers", b, f"depth {dplain}, {nplain} nodes")
    for hold in (0.05, 0.3, max(6.0, 3 * tplain)):
        e.send("ucinewgame", SP, f"go ponder {CLK}"); dp, b = e.drain(hold); end = time.time() + LONG
        while hold >= 6 and not b and e.nodes <= 2 * nplain and time.time() < end: d, b = e.drain(0.5); dp = max(dp, d)
        npond = e.nodes; ok = not b; ms, l = bm(e, "ponderhit")
        chk(f"ponderhit after {hold:.4g}s: quiet before, one bestmove after", ok and l is not None, ms_(ms))
        if hold == 0.05: chk("ponderhit early: the search goes on with the clock (more than 100 ms)", ms is not None and ms > 100, ms_(ms))
        if hold >= 6:                                   # well past the time that the plain search used
            chk("pondering goes on after the time is up: twice the nodes of the plain search", npond > 2 * nplain,
                f"{npond} nodes against {nplain}, depth {dp} against {dplain}")
    e.send("ucinewgame", SP, "go ponder wtime 4000 btime 4000 winc 0 binc 0"); _, b = e.drain(3.0); ms, l = bm(e, "ponderhit")
    chk("ponderhit past the hard limit: bestmove at once (under 150 ms)", not b and ms is not None and ms < 150, ms_(ms))
    ok = silent(f"go ponder {CLK}", 1.5); ms, l = bm(e, "stop"); chk("ponder miss: stop answers at once", ok and ms is not None and ms < 100, ms_(ms))
    for go in ("go ponder movetime 500", "go ponder depth 4", "go ponder nodes 3000", f"go ponder infinite", f"go ponder searchmoves g1f3 {CLK}"):
        ok = silent(go, 1.2); ms, l = bm(e, "ponderhit", 2)
        if "infinite" in go:
            chk(go + ": ponderhit does not end infinite", ok and l is None); ms, l = bm(e, "stop"); chk(go + ": stop ends it", l is not None)
        else:
            chk(go, ok and l is not None, ms_(ms) if l else "no answer")
    for name, pos, go in (("mated root", "position startpos moves f2f3 e7e5 g2g4 d8h4", f"go ponder {CLK}"),
                          ("stalemate", "position fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", f"go ponder {CLK}"),
                          ("single legal move", "position fen 7k/8/8/8/8/8/1q6/K7 w - - 0 1", f"go ponder {CLK}"),
                          ("mate in 1", "position fen 6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", f"go ponder {CLK}")):
        e.send(pos); ok = silent(go, 1.5); ms, l = bm(e, "ponderhit"); chk(f"{name}: quiet until ponderhit", ok and l is not None, l)
    e.send(SP); e.send(f"go ponder {CLK}"); e.send("isready"); ts, l = e.wait("readyok", 2); chk("isready during ponder", l is not None)
    e.send("ponderhit"); bm(e, None)
    e.send(f"go ponder {CLK}", "ponderhit"); ms, l = bm(e, None); chk("ponderhit in the same write as go ponder", l is not None, ms_(ms))
    ms, l = bm(e, "go movetime 300"); chk("search after all of this still obeys movetime", l is not None and 200 < ms < 450, ms_(ms))
    for name, pos in (("mated root", "position startpos moves f2f3 e7e5 g2g4 d8h4"), ("stalemate", "position fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")):
        e.send(pos); ok = silent("go infinite", 1.0); ms, l = bm(e, "stop"); chk(f"go infinite, {name}: quiet until stop", ok and l is not None, l)
    e.send("position fen 6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", f"go ponder {CLK}"); time.sleep(0.5); e.send("isready")
    ts, l = e.wait("readyok", 2); chk("isready while the finished ponder search waits", l is not None); e.send("ponderhit"); bm(e, None)
    e.send(SP)
    random.seed(1); bad = 0
    for i in range(150):
        e.send("go ponder wtime 1000 btime 1000"); time.sleep(random.random()*0.03); e.send(random.choice(("ponderhit", "stop")))
        ms, l = bm(e, None, 5)
        if l is None: bad += 1; break
    chk("150 random ponderhit / stop races: every go gets one bestmove", bad == 0 and e.wait("bestmove", 0.5)[1] is None)
    e.close()
e = E(); e.send(SP, f"go ponder {CLK}"); time.sleep(0.5); e.p.stdin.close(); ts, l = e.wait("bestmove", 3)
try: e.p.wait(3); gone = True
except Exception: gone = False; e.p.kill()
chk("EOF while pondering: bestmove and exit", l is not None and gone)
print(f"{len(fails)} FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
