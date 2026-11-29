"""The browser model's vectors, built from the Python model at test time.

A seeded Python ``Recording`` (three segments: a tree swap and a same-tree
restart after an outage, chunks with duplicate timestamps, early chunks
evicted, blackboard changes and removals) is streamed through
``klein.streaming`` twice: to a client subscribed from the start (every
incremental frame) and to one that joins at the end (the backfill). The
vectors feed both frame lists into a ``KleinRecording.createStore()`` under gjs
(``tests/js/run.js``) and expect, for each, what the Python model answers.

Functions the Python model has (``state_at_seq``, ``seq_at_time``,
``iter_records``, ``BlackboardTrack.at``) give their own expectations; the
rest (``intervals``, ``timeAtSeq``, the cursor) are written out
here in Python from their definitions in docs/architecture.md, "Browser
model", and the Timeline's window (``window.js``) step by step from its
rules in "The Timeline view".

Chunks are 8 records here, not 1024, so the vectors stay small: the browser
takes chunk boundaries from the frames and never assumes a size.

``build_named`` is a second scenario, on trees with named nodes and
subtrees, for the Log's and the Timeline's helpers (``test_log_rows``,
``test_timeline_model``); ``store_cases`` feeds any frames into a store.

    python -m tests.make_vectors FILE.json   # write them out, e.g. to read a failure
"""
import base64
import json
import math
import random
from pathlib import Path
from unittest import mock

from klein import mock_robot, recording
from klein.groot2_protocol import decode_transitions
from klein.layout import parse_layout
from klein.recording import BlackboardTrack, Recording, apply_transition, decode_state
from klein.streaming import Streamer
from tests.harness.model import (BB_RECENT, BB_STREAMING, Model, change_words, children, flag_place, fmt_abs,
                                 fmt_elapsed, fmt_log, fmt_range, fmt_span, fmt_wall, long_strip, strip_window,
                                 transitions)
from tests.helpers import layout

STATIC = Path(__file__).resolve().parents[1] / "klein" / "static"
CHUNK_SIZE = 8
T0 = 1_759_300_000_000_000          # absolute robot µs, as the gateway records them


def _layout(generation, uids):
    tree = {"id": f"{generation}:1", "uid": uids[0], "name": f"Tree{generation}",
            "children": [{"id": f"{generation}:{u}", "uid": u, "children": []}
                         for u in uids[1:]]}
    return layout(tree=tree, uids=uids, generation=generation)


def build():
    """``(recording, live frames, late frames)``, built under the small chunk size."""
    rng = random.Random(20261001)
    rec = Recording(keep_us=3_000)
    frames = {"live": [], "late": []}
    streamer = Streamer(rec, lambda clients, f: [frames[c].append(f) for c in clients])
    streamer.subscribe("live")
    t = T0
    live = set()                    # uids last seen in a live (non-IDLE) status

    def begin(layout, baseline):
        live.clear()
        live.update(uid for uid, value in enumerate(baseline) if 0 < value < 10)
        rec.begin_segment(layout, t, baseline)

    def drains(layout, count, bb_every=3):
        nonlocal t
        for i in range(count):
            records = []
            for _ in range(rng.randint(1, 6)):
                t += rng.choice((0, 0, 1, 7, 40))       # duplicates on purpose
                uid, status = rng.choice(layout.uids), rng.choice((0, 1, 1, 2, 3))
                if status == 0 and uid not in live:     # a robot never idles an idle node
                    status = 1
                (live.add if status else live.discard)(uid)
                records.append((t, uid, status))
            rec.append(records)
            t += 50
            if i % bb_every == 0:
                boards = {"Main": {"n": i, "pose": {"x": i % 4, "y": [1, 2]}}}
                if i % 2:
                    boards["Main"]["flag"] = True       # removed again next time
                if layout.generation == 2:
                    boards["Sub"] = {} if i % 4 else {"goal": "door"}
                rec.add_blackboard(t, boards)
            rec.advance_head(t)
            rec.evict(t)

    a, b = _layout(1, [1, 2, 3, 4, 5]), _layout(2, [1, 2, 3, 4, 5, 6, 7])
    begin(a, bytearray([0, 0, 0, 12, 0, 0]))
    drains(a, 14)
    t += 100
    begin(b, bytearray(b.size))          # a swap: ends segment 0
    drains(b, 9)
    end = t
    rec.end_segment(end)                                # an outage
    t += 900
    rec.add_gap(end, t, "outage")
    begin(b, bytearray([0, 1, 1, 0, 0, 0, 0, 0]))   # same tree: layout shared
    # The arm overlap: records from before the baseline S, which already holds
    # them, replayed on top. An IDLE on an idle node (here 0 and "was
    # SUCCESS") changes nothing.
    rec.append([(t, 3, 0), (t, 4, 2), (t, 4, 0), (t, 4, 0)])
    drains(b, 10)
    streamer.subscribe("late")
    return rec, frames["live"], frames["late"]


def _node(uid, name, children=(), subtree=False):
    node = {"id": f"n{uid}", "uid": uid, "name": name, "children": list(children)}
    if subtree:
        node["is_subtree_root"] = True
    return node


# Two trees with named nodes and a subtree each, for the Log's and the
# Timeline's helpers (which show names).
CROSS = layout(tree={**_node(1, "Sequence", [
    _node(2, "PickLock"), _node(3, "IsDoorOpen"),
    _node(4, "DoorClosed", [_node(5, "tryOpen", [_node(6, "OpenDoor")])], subtree=True)]),
    "root_tree_id": "MainTree"}, uids=[1, 2, 3, 4, 5, 6], generation=1)
PATROL = layout(tree={**_node(1, "ReactiveSequence", [
    _node(2, "VisitWaypoints", [_node(3, "MoveTo"), _node(4, "Dwell")], subtree=True)]),
    "root_tree_id": "PatrolTree"}, uids=[1, 2, 3, 4], generation=2)
# CROSS's XML loaded again: a new layout of a tree of the same name.
CROSS_AGAIN = layout(tree=CROSS.tree, uids=CROSS.uids, generation=3)


def build_named():
    """``(recording, frames)`` on ``CROSS`` and ``PATROL``: a same-tree
    restart, then a tree swap, then after an outage ``CROSS_AGAIN``, left
    open with a blackboard sample after the head; the oldest chunks evicted.
    ``frames`` is every frame a dashboard subscribed from the start got.
    Build it under a small chunk size."""
    rng = random.Random(8)
    rec = Recording(keep_us=40_000)
    frames = []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("x")
    t = T0
    for tree, count in ((CROSS, 40), (CROSS, 15), (PATROL, 20), (CROSS_AGAIN, 10)):
        if tree is CROSS_AGAIN:
            rec.add_gap(t - 500, t, "outage")
        live = set()
        rec.begin_segment(tree, t, bytes(tree.size))
        for _ in range(count):
            records = []
            for _ in range(rng.randint(1, 5)):
                t += rng.choice((0, 3, 40, 900))
                uid, status = rng.choice(tree.uids), rng.choice((0, 1, 1, 2, 3))
                if status == 0 and uid not in live:
                    status = 1
                (live.add if status else live.discard)(uid)
                records.append((t, uid, status))
            rec.append(records)
            rec.advance_head(t)
            rec.evict(t)
            t += 30
        if tree is CROSS_AGAIN:
            break
        rec.end_segment(t)
        t += 500
    rec.add_blackboard(t, {"Main": {"door": "open"}})
    return rec, frames


# --------------------------------------------------------------------------- #
# Reference definitions for what the Python model has no function for
# --------------------------------------------------------------------------- #
def time_at_seq(segment, seq):
    if seq <= segment.start_seq:
        return segment.t_start
    return next(segment.iter_records(seq - 1, seq))[1]


def intervals(segment, uid, t0, t1):
    t0 = max(t0, segment.t_start)
    if t0 > t1:
        return []
    state = bytearray(segment.state_at(t0))
    out, start, value = [], t0, state[uid]
    for _seq, ts, u, status in segment.iter_records(segment.seq_at_time(t0),
                                                    segment.seq_at_time(t1)):
        if u != uid:
            continue
        apply_transition(state, uid, status)
        if state[uid] != value:
            out.append({"t0": start, "t1": ts, "status": value})
            start, value = ts, state[uid]
    out.append({"t0": start, "t1": t1, "status": value})
    return out


def _head_pos(rec):
    last = rec.segments[-1]
    return {"seg": last.id, "seq": last.head_seq,
            "t": rec.head if rec.head is not None else last.t_begin, "live": True, "mode": "live"}


def _retained(rec, seg_id, seq):
    segment = next((s for s in rec.segments if s.id == seg_id), None)
    if segment is None:
        return rec.segments[0], rec.segments[0].start_seq
    return segment, min(max(seq, segment.start_seq), segment.head_seq)


def cursor_pos(clock, now_ms, rec):
    if not rec.segments:
        return None
    if clock["mode"] == "live":
        return _head_pos(rec)
    start, from_seq = _retained(rec, clock["seg"], clock["seq"])
    # A clock's own t holds where eviction moved nothing; a playing one's always.
    kept = start.id == clock["seg"] and from_seq == clock["seq"]
    t0 = (clock["t"] if "t" in clock and (kept or clock["mode"] == "playing")
          else time_at_seq(start, from_seq))
    if clock["mode"] == "paused":
        return {"seg": start.id, "seq": from_seq, "t": t0, "live": False, "mode": "paused"}
    t = t0 + (now_ms - clock["startMs"]) * 1000
    if rec.head is not None and t >= rec.head:
        return _head_pos(rec)
    i = rec.segments.index(start)
    while i + 1 < len(rec.segments) and rec.segments[i + 1].t_begin <= t:
        i += 1
    segment = rec.segments[i]
    seq = segment.start_seq if t < segment.t_start else segment.seq_at_time(t)
    if segment is start:
        seq = max(seq, from_seq)
    return {"seg": segment.id, "seq": seq, "t": t, "live": False, "mode": "playing"}


def evicted(clock, now_ms, rec):
    """True when eviction dropped the moment a clock shows."""
    if clock["mode"] == "live" or not rec.segments:
        return False
    if clock["mode"] == "paused":
        segment = next((s for s in rec.segments if s.id == clock["seg"]), None)
        return segment is None or clock["seq"] < segment.start_seq
    pos = cursor_pos(clock, now_ms, rec)
    return not pos["live"] and pos["t"] < next(s for s in rec.segments
                                               if s.id == pos["seg"]).t_start


def history_dropped(rec):
    first = rec.segments[0] if rec.segments else None
    return first is not None and (first.id > 0 or first.t_start > first.t_begin)


# --------------------------------------------------------------------------- #
# Cases
# --------------------------------------------------------------------------- #
def _arg(frame):
    if isinstance(frame, bytes):
        return {"$base64": base64.b64encode(frame).decode()}
    return json.loads(frame)


def _state(state):
    return None if state is None else {str(i): v for i, v in enumerate(state)}


def _describe(rec):
    segment = rec.segments[-1]
    return {
        "segments": [{"id": s.id, "layoutId": s.layout.generation, "startSeq": s.start_seq,
                      "headSeq": s.head_seq, "tBegin": s.t_begin, "tStart": s.t_start,
                      "tEnd": s.t_end} for s in rec.segments],
        "gaps": [list(g) for g in rec.gaps],
        "head": rec.head,
        "tMin": rec.t_min,
        "tOrigin": rec.t_origin,
        "stateAtHead": {str(k): v for k, v in decode_state(segment.state,
                                                           segment.layout.uids).items()},
        "backfillDone": True,
    }


def store_cases(name, frames):
    """Cases feeding ``frames`` into a new store saved as ``name``, its
    recording then saved as ``<name>_rec``."""
    cases = [{"name": f"{name}: a store", "call": "KleinRecording.createStore", "save": name}]
    cases += [{"name": f"{name}: ingest frame {i} ({'binary' if isinstance(f, bytes) else json.loads(f)['type']})",
               "call": f"${name}.ingest", "args": [_arg(f)], "expect": True}
              for i, f in enumerate(frames)]
    cases.append({"name": f"{name}: the recording", "get": f"${name}.recording",
                  "save": f"{name}_rec"})
    return cases


def _store_cases(name, frames, rec):
    cases = store_cases(name, frames)
    cases.append({"name": f"{name}: a status frame is not the recording's",
                  "call": f"${name}.ingest", "args": [{"type": "status", "data": {}}],
                  "expect": False})
    cases.append({"name": f"{name}: describe", "call": "KleinRecording.describe",
                  "args": [{"$ref": f"{name}_rec"}], "expect": _describe(rec)})
    cases.append({"name": f"{name}: historyDropped", "call": "KleinRecording.historyDropped",
                  "args": [{"$ref": f"{name}_rec"}], "expect": history_dropped(rec)})
    for s in rec.segments:
        seg = f"{name}_s{s.id}"
        ref = {"$ref": seg}
        cases.append({"name": f"{seg}: get", "call": f"${name}_rec.segment", "args": [s.id],
                      "save": seg})
        # Every seq, one evicted one before them, one past the head.
        for seq in range(max(0, s.start_seq - 1), s.head_seq + 1):
            cases.append({"name": f"{seg}: stateAtSeq {seq}", "call": "KleinRecording.stateAtSeq",
                          "args": [ref, seq], "expect": _state(s.state_at_seq(seq))})
            cases.append({"name": f"{seg}: timeAtSeq {seq}", "call": "KleinRecording.timeAtSeq",
                          "args": [ref, seq], "expect": time_at_seq(s, max(seq, s.start_seq))})
        times = sorted({ts + d for _q, ts, _u, _s in s.iter_records(s.start_seq, s.head_seq)
                        for d in (-1, 0, 1)})
        for t in times:
            cases.append({"name": f"{seg}: seqAtTime {t - T0}", "call": "KleinRecording.seqAtTime",
                          "args": [ref, t], "expect": s.seq_at_time(t)})
        for t in [s.t_start - 1, s.t_start, *times[::5]]:
            expect = None if t < s.t_start else _state(s.state_at(t))
            cases.append({"name": f"{seg}: stateAt {t - T0}", "call": "KleinRecording.stateAt",
                          "args": [ref, t], "expect": expect})
        for a, b in [(s.start_seq, s.head_seq), (s.start_seq + 3, s.start_seq + 11),
                     (s.head_seq - 2, s.head_seq + 5), (0, s.start_seq)]:
            cases.append({"name": f"{seg}: recordsRange {a}..{b}",
                          "call": "KleinRecording.recordsRange", "args": [ref, a, b],
                          "expect": [list(r) for r in s.iter_records(a, b)]})
        end = s.t_end if s.t_end is not None else rec.head
        mid = (s.t_start + end) // 2
        for uid in s.layout.uids[1:4]:
            for t0, t1 in [(s.t_begin, end), (mid, end), (s.t_start + 5, mid), (end, end - 1)]:
                cases.append({"name": f"{seg}: intervals uid {uid} {t0 - T0}..{t1 - T0}",
                              "call": "KleinRecording.intervals", "args": [ref, uid, t0, t1],
                              "expect": intervals(s, uid, t0, t1)})
        track = s.blackboard
        samples = sorted({t for t, *_ in track.changes()} | set(track.boards.values()))
        for t in sorted({t + d for t in samples for d in (-1, 0, 1)} | {end}):
            cases.append({"name": f"{seg}: bbAt {t - T0}", "call": "KleinRecording.bbAt",
                          "args": [ref, t], "expect": track.at(t)})
    return cases


def _cursor_cases(name, rec):
    ref = {"$ref": f"{name}_rec"}
    s0, s1, s2 = rec.segments
    mid0 = (s0.start_seq + s0.head_seq) // 2
    clocks = [
        {"mode": "live"},
        {"mode": "paused", "seg": s0.id, "seq": mid0},
        {"mode": "paused", "seg": s0.id, "seq": 0},                 # evicted: clamped
        {"mode": "paused", "seg": 99, "seq": 3},                    # gone: oldest retained
        {"mode": "paused", "seg": s2.id, "seq": s2.head_seq},
        {"mode": "paused", "seg": s1.id, "seq": s1.start_seq},
        {"mode": "paused", "seg": s0.id, "seq": s0.start_seq},
        {"mode": "playing", "seg": s0.id, "seq": mid0, "startMs": 1000},
        {"mode": "playing", "seg": s1.id, "seq": 2, "startMs": 1000},
        # With their own times: kept, a playing one whose start was evicted
        # (it plays on from its time), and one whose time is evicted too.
        {"mode": "paused", "seg": s0.id, "seq": mid0, "t": time_at_seq(s0, mid0) + 7},
        {"mode": "paused", "seg": s0.id, "seq": 0, "t": s0.t_begin},
        {"mode": "playing", "seg": s0.id, "seq": 0, "startMs": 1000,
         "t": time_at_seq(s0, mid0)},
        {"mode": "playing", "seg": 99, "seq": 3, "startMs": 1000, "t": s0.t_start - 5000},
    ]
    cases = [
        {"name": "cursor: live", "call": "KleinCursor.live", "expect": {"mode": "live"}},
        {"name": "cursor: pause", "call": "KleinCursor.pause", "args": [1, 5],
         "expect": {"mode": "paused", "seg": 1, "seq": 5}},
        {"name": "cursor: play", "call": "KleinCursor.play", "args": [1, 5, 1234.5],
         "expect": {"mode": "playing", "seg": 1, "seq": 5, "startMs": 1234.5}},
    ]
    for i, clock in enumerate(clocks):
        nows = [1000, 1000.2, 1001, 1003, 1010, 1100] if clock["mode"] == "playing" else [0]
        for now in nows:
            cases.append({"name": f"{name} cursor {i}: cursorPos at {now}",
                          "call": "KleinCursor.cursorPos", "args": [clock, now, ref],
                          "expect": cursor_pos(clock, now, rec)})
            cases.append({"name": f"{name} cursor {i}: evicted at {now}",
                          "call": "KleinCursor.evicted", "args": [clock, now, ref],
                          "expect": evicted(clock, now, rec)})
    return cases


# --------------------------------------------------------------------------- #
# The Timeline's window (window.js)
# --------------------------------------------------------------------------- #
def _window(t1, span, follow):
    return {"t0": t1 - span, "t1": t1, "span": span, "follow": follow}


def _window_call(w, name, call, args, expect):
    """``call`` on the window saved as ``w`` (it returns nothing), then the
    window its ``get()`` gives."""
    return [{"name": f"{name}: {call}", "call": f"${w}.{call}", "args": args, "save": f"{w}_"},
            {"name": f"{name}: get after {call}", "call": f"${w}.get", "expect": expect}]


def _paused_at(rec, t):
    """The cursor paused at robot time t, as KleinCursor.pauseAt gives it."""
    segment = [s for s in rec.segments if s.t_begin <= t][-1]
    return {"seg": segment.id, "seq": segment.seq_at_time(t), "t": t, "live": False}


def _window_cases(name, rec):
    """A fresh ``KleinWindow`` over the recording (3 ms kept), one call at a
    time, each expecting the window after it (the steps say what each pins)."""
    ref = {"$ref": f"{name}_rec"}
    head, t_min = rec.head, rec.t_min       # no blackboard sample after the head
    live, at = _head_pos(rec), lambda t: _paused_at(rec, t)
    c = t_min + 1200                        # where the scrubs leave the cursor
    steps = [
        ("live: 30 s, longer than the recording, ends at the head",
         "sync", [ref, live], _window(head, 30_000_000, True)),
        ("1 ms at the head follows", "set", [head, 1000], _window(head, 1000, True)),
        ("panned off the head, it stops following", "set", [head - 500],
         _window(head - 500, 1000, False)),
        ("live, it stays there", "sync", [ref, live], _window(head - 500, 1000, False)),
        ("never before the oldest record", "set", [t_min - 5000],
         _window(t_min + 1000, 1000, False)),
        ("never past the head; back on it, it follows", "set", [head + 5000],
         _window(head, 1000, True)),
        ("a cursor moved outside is brought in, two thirds along", "sync",
         [ref, at(t_min + 1500)], _window(t_min + 1833, 1000, True)),
        ("paused, panned off the cursor", "set", [head], _window(head, 1000, False)),
        ("a cursor that stayed is left outside", "sync", [ref, at(t_min + 1500)],
         _window(head, 1000, False)),
        ("a scrub holds it", "hold", [True], _window(head, 1000, False)),
        ("held, a moved cursor is left outside", "sync", [ref, at(c)],
         _window(head, 1000, False)),
        ("the playhead's release leaves it", "hold", [False], _window(head, 1000, False)),
        ("and so does the next sync", "sync", [ref, at(c)], _window(head, 1000, False)),
        ("the overview's release reveals the cursor, two thirds along", "reveal", [],
         _window(c + 333, 1000, False)),
        ("playing out of it, centred: as much ahead as behind", "sync",
         [ref, {**at(c + 400), "mode": "playing"}], _window(c + 900, 1000, False)),
        ("paused back inside it, it stays", "sync", [ref, at(c)], _window(c + 900, 1000, False)),
        ("panned to centre it", "set", [c + 500], _window(c + 500, 1000, False)),
        ("zoomed around an anchor, 200 µs at least", "zoomBy", [-1e4, c + 250],
         _window(c + 300, 200, False)),
        ("panned back over the cursor", "set", [c + 150], _window(c + 150, 200, False)),
        ("+ around the cursor in view", "step", [1], _window(c + 375, 500, False)),
        ("panned off the cursor", "set", [c + 1000], _window(c + 1000, 500, False)),
        ("+ around the middle", "step", [1], _window(c + 1250, 1000, False)),
        ("zoomed around an anchor outside, held at its edge", "zoomBy", [-1e4, t_min - 10**6],
         _window(c + 450, 200, False)),
        ("1 h at most, which ends at the head", "zoomBy", [1e4, c + 500],
         _window(head, 3_600_000_000, False)),
        ("+ at the longest rung", "step", [1], _window(head, 3_600_000_000, False)),
        ("fit: everything kept", "fit", [], _window(head, head - t_min, False)),
        ("back to live, it follows", "sync", [ref, live], _window(head, head - t_min, True)),
        ("live, − keeps the head at the right edge", "step", [-1], _window(head, 2000, True)),
        ("a typed length, live, keeps the head at the right edge", "setSpan", [45_000_000],
         _window(head, 45_000_000, True)),
        ("a typed length below the ladder is 200 µs", "setSpan", [50], _window(head, 200, True)),
    ]
    w = f"{name}_window"
    cases = [{"name": f"{w}: a fresh one", "call": "KleinWindow.create", "save": w}]
    for i, (what, call, args, expect) in enumerate(steps):
        cases += _window_call(w, f"{w} {i}: {what}", call, args, expect)
    return cases


def _file_window_cases():
    """An opened file's window: one shorter than the default 30 s window
    opens fitted to it (the whole file shown, not a window of mostly empty
    time before it), once, so a length the reader sets afterwards stays; a
    longer one opens at 30 s."""
    cases = []
    for name, length in (("short_file", 2_000_000), ("long_file", 40_000_000)):
        rec, frames = Recording(), []
        lay = _layout(1, [1, 2])
        rec.begin_segment(lay, T0, bytearray(lay.size))
        rec.append([(T0 + 10, 1, 1), (T0 + length, 1, 2)])
        rec.advance_head(T0 + length)
        rec.end_segment(T0 + length)
        Streamer(rec, lambda clients, f, out=frames: out.append(f), source="file",
                 name=f"{name}.btlog").subscribe(name)
        cases += store_cases(name, frames)
        ref, end, w = {"$ref": f"{name}_rec"}, _head_pos(rec), f"{name}_window"
        opened = _window(T0 + length, min(length, 30_000_000), True)
        cases.append({"name": f"{w}: a fresh one", "call": "KleinWindow.create", "save": w})
        cases += _window_call(w, f"{w}: opened", "sync", [ref, end], opened)
        # A length longer than the file: fitting again would undo it.
        cases += _window_call(w, f"{w}: 1 min set", "set", [T0 + length, 60_000_000],
                              _window(T0 + length, 60_000_000, True))
        cases += _window_call(w, f"{w}: synced again, the set length stays", "sync", [ref, end],
                              _window(T0 + length, 60_000_000, True))
    return cases


# A typed window length (docs/ui-rules.md §7.8): the µs it names, held to the
# ladder's 200 µs … 1 h, or null for anything that names none.
SPAN_TYPED = [
    ("45", 45e6), ("45s", 45e6), ("45 s", 45e6), (" 30 S ", 30e6), ("500ms", 5e5),
    ("2m", 1.2e8), ("2 min", 1.2e8), ("1h", 3.6e9), ("1:30", 9e7), ("0:05", 5e6),
    ("1.5", 1.5e6), ("1,5 s", 1.5e6), ("4.45 s", 4.45e6), ("200 µs", 200), ("300us", 300),
    ("50 µs", 200), ("2h", 3.6e9), ("1:02:03", 3.6e9), ("0.0001", 200),
    ("", None), ("0", None), ("-5", None), ("abc", None), ("5 parsecs", None), ("1:75", None),
    ("1:", None), ("s", None), ("1 2", None),
]


def _span_cases():
    """``parseSpan``: a typed window length, as the bar's `− 30 s +` reads it."""
    return [{"name": f"parseSpan: {text!r}", "call": "KleinWindow.parseSpan", "args": [text],
             "expect": want} for text, want in SPAN_TYPED]


def _strip_cases():
    """``longStrip`` and ``stripWindow``: the bar's long strip, from
    ``long_strip`` / ``strip_window`` (tests/harness/model.py). A recording
    1 s long (from 1000 µs) under windows of 100 ms (it fits: exactly 8
    windows, then shorter ones it doesn't), the window at either end and
    between; an opened file always fits; a scrub hands its strip back
    unchanged; a recording of no length still has one µs."""
    t_min, sec = 1000, 1_000_000
    table = [
        ("8 windows long: it fits", t_min + sec, t_min + sec - 125_000, 125_000, False),
        ("shorter than a window: it fits", t_min + sec, t_min + sec - 30 * sec, 30 * sec, False),
        ("9 windows long, following: the strip ends at the head", t_min + 9 * 100_000,
         t_min + 8 * 100_000, 100_000, False),
        ("at the oldest: the strip starts there", t_min + sec, t_min, 100_000, False),
        ("before the oldest: held there", t_min + sec, t_min - 5000, 100_000, False),
        ("a third along: the box a third along too", t_min + sec, t_min + 300_000, 100_000, False),
        ("past the head (offline): held at the end", t_min + sec, t_min + sec, 100_000, False),
        ("an opened file fits however long", t_min + 60 * sec, t_min + 30 * sec, 100_000, True),
        ("no length yet", t_min, t_min - 30 * sec, 30 * sec, False),
    ]
    cases = []
    for what, end, t0, span, file in table:
        r0, r1, fits = long_strip(t_min, end, t0, span, file)
        cases.append({"name": f"longStrip: {what}", "call": "KleinWindow.longStrip",
                      "args": [{"tMin": t_min, "end": end, "t0": t0, "span": span, "file": file}],
                      "expect": {"r0": r0, "r1": r1, "fits": fits}})
    held = {"r0": 5, "r1": 6, "fits": False}
    cases.append({"name": "longStrip: a scrub holds it still", "call": "KleinWindow.longStrip",
                  "args": [{"tMin": t_min, "end": t_min + sec, "t0": t_min, "span": 100_000, "held": held}],
                  "expect": held})
    for what, r0 in (("at the oldest", t_min), ("a third along", t_min + 66_666),
                     ("before the oldest: the oldest", 0), ("past the end: the end", t_min + sec)):
        cases.append({"name": f"stripWindow: {what}", "call": "KleinWindow.stripWindow",
                      "args": [{"tMin": t_min, "end": t_min + sec, "span": 100_000}, r0],
                      "expect": strip_window(t_min, t_min + sec, 100_000, r0)})
    return cases


# --------------------------------------------------------------------------- #
# bbChange, expected from the harness Model (not from klein)
# --------------------------------------------------------------------------- #
SEC = 1_000_000
# (seconds after T0, boards): every sample whole, as the gateway polls them.
# Main/n changes at every sample from 1.5 s (streaming), Sub/goal is removed
# and set again, Main/k removed and set again, Main/late appears mid-way.
BB_SAMPLES = [
    (0.0, {"Main": {"phase": "a", "n": 0, "k": 1}, "Sub": {"goal": "door"}}),
    (0.5, {"Main": {"phase": "a", "n": 0, "k": 1}, "Sub": {"goal": "door"}}),
    (1.0, {"Main": {"phase": "b", "n": 0, "k": 1}, "Sub": {"goal": "door"}}),
    *[(1.5 + i / 2, {"Main": {"phase": "b", "n": i + 1, "k": 1}, "Sub": {"goal": "door"}})
      for i in range(5)],
    (4.0, {"Main": {"phase": "b", "n": 5, "k": 1}, "Sub": {}}),
    (4.5, {"Main": {"phase": "b", "n": 5}, "Sub": {}}),
    (5.0, {"Main": {"phase": "b", "n": 5}, "Sub": {"goal": {"x": 1}}}),
    (5.5, {"Main": {"phase": "b", "n": 5, "k": 2, "late": "new"}, "Sub": {"goal": {"x": 1}}}),
    (6.0, {"Main": {"phase": "c", "n": 5, "k": 2, "late": "new"}, "Sub": {"goal": {"x": 1}}}),
]
BB_KEYS = [("Main", "phase"), ("Main", "n"), ("Main", "k"), ("Main", "late"),
           ("Sub", "goal"), ("Sub", "nope")]


def bb_track_cases(name, evict_before=None):
    """``(cases, model, seg)``: the BB_SAMPLES recording streamed into a
    store, then (with ``evict_before``, seconds) evicted up to that time; the
    cases save its segment's track as ``<name>_track``, and ``model`` is the
    harness Model of its blackboard (the /debug/state entry)."""
    keep = 10 * SEC
    rec = Recording(keep_us=keep)
    frames = []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe(name)
    tree = _layout(1, [1, 2])
    rec.begin_segment(tree, T0, bytearray(tree.size))
    for dt, boards in BB_SAMPLES:
        rec.add_blackboard(T0 + int(dt * SEC), boards)
        rec.advance_head(T0 + int(dt * SEC))
    if evict_before is not None:
        rec.evict(T0 + int(evict_before * SEC) + keep)
    # The /debug/state blackboard entry, which is all bb_change reads.
    model = Model({"segments": [], "records": [], "blackboard": [
        {"seg": s.id, "t_start": s.blackboard.t_start, "boards": dict(s.blackboard.boards),
         "changes": [list(c) for c in s.blackboard.changes()]} for s in rec.segments]})
    seg = rec.segments[0].id
    cases = store_cases(name, frames)
    cases.append({"name": f"{name}: segment", "call": f"${name}_rec.segment", "args": [seg],
                  "save": f"{name}_seg"})
    cases.append({"name": f"{name}: its track", "get": f"${name}_seg.bb", "save": f"{name}_track"})
    return cases, model, seg


def bb_times():
    """Every BB_SAMPLES time and a µs either side, the 3 s boundaries of
    Main/n's streaming, and a time after the last sample."""
    samples = [T0 + int(dt * SEC) for dt, _ in BB_SAMPLES]
    return sorted({t + d for t in samples for d in (-1, 0, 1)}
                  | {T0 + int(4.5 * SEC) - 1, T0 + int(4.5 * SEC) + 1,  # n's (t - 3 s, t]
                     T0 + 7 * SEC})


def _bb_change_cases(name, evict_before=None):
    """The BB_SAMPLES track (``bb_track_cases``): each key's ``bbChange``
    around every sample, at the 3 s boundaries and at live t (the newest
    change), and its previous and next change (``keyChange``, the ``[`` and
    ``]`` keys' step), expected from ``Model.bb_change``."""
    cases, model, seg = bb_track_cases(name, evict_before)
    times = bb_times()
    for t in times:
        for board, key in BB_KEYS:
            t_change, recent = model.bb_change(seg, board, key, t)
            expect = {"tChange": t_change, "recent": recent}
            cases.append({"name": f"{name}: bbChange {board}/{key} at {(t - T0) / SEC:+}",
                          "call": "KleinRecording.bbChange",
                          "args": [{"$ref": f"{name}_track"}, board, key, t], "expect": expect})
            for direction in (-1, 1):
                cases.append({"name": f"{name}: keyChange {board}/{key} at {(t - T0) / SEC:+}"
                                      f" {direction:+}",
                              "call": "KleinRecording.keyChange",
                              "args": [{"$ref": f"{name}_track"}, board, key, t, direction],
                              "expect": model.key_change(seg, board, key, t, direction)})
            # [ and ] on the selected key, paused at t: the cursor paused at
            # each change (the track holds no transition: seq 0).
            steps = [model.key_change(seg, board, key, t, d) for d in (-1, 1)]
            cases.append({"name": f"{name}: changeSteps {board}/{key} at {(t - T0) / SEC:+}",
                          "call": "KleinCursor.changeSteps",
                          "args": [{"$ref": f"{name}_rec"}, {"kind": "key", "board": board, "key": key},
                                   {"seg": seg, "seq": 0, "t": t, "live": False}],
                          "expect": [None if at is None else {"mode": "paused", "seg": seg, "seq": 0, "t": at}
                                     for at in steps]})
    return cases + _row_mark_sweep(name, model, seg, times)


FADE = 1_800_000                    # µs: the fade's length (styles.css, --fade)


def _row_mark_sweep(name, model, seg, times):
    """``rowMarks`` for every key shown at each of ``times``, given its
    ``bbChange`` from the Model: paused, the static marks are exactly the
    keys the Model calls fresh; painted live at each time in turn, a key's
    fade restarts exactly when it is fresh and changed since the last paint
    (not at its first)."""
    cases, seen = [], {}
    for t in times:
        fresh = model.bb_fresh(seg, t)
        for board, keys in sorted((model.bb_at(seg, t) or {}).items()):
            for key in sorted(keys):
                t_change, recent = model.bb_change(seg, board, key, t)
                change, streaming = {"tChange": t_change, "recent": recent}, recent >= BB_STREAMING
                at = f"{board}/{key} at {(t - T0) / SEC:+}"
                paused = {"change": change, "t": t, "mode": "paused", "primed": True,
                          "reducedMotion": False, "shown": True, "seen": t_change}
                cases.append({"name": f"{name}: rowMarks paused {at}", "call": "KleinView.rowMarks",
                              "args": [paused], "expect": {
                                  "streaming": streaming, "marked": (board, key) in fresh,
                                  "fade": "clear"}})
                live = {**paused, "mode": "live"}
                if (board, key) in seen:
                    live["seen"] = seen[(board, key)]
                else:
                    del live["seen"]                    # the row's first paint
                restart = (board, key) in fresh and "seen" in live and t_change != live["seen"]
                over = t_change is None or t - t_change >= FADE
                fade = "restart" if restart else "clear" if streaming or over else "keep"
                cases.append({"name": f"{name}: rowMarks live {at}", "call": "KleinView.rowMarks",
                              "args": [live], "expect": {
                                  "streaming": streaming, "marked": False, "fade": fade}})
                seen[(board, key)] = t_change
    return cases


def _row_mark_cases():
    """``rowMarks``, behaviour by behaviour (docs/architecture.md,
    "Rendering"), each written out as ``(streaming, marked, fade)``."""
    t = 10 * SEC
    news = {"tChange": t - 100_000, "recent": 1}            # a change 0.1 s ago
    painted = t - 600_000                                   # the change painted before it
    live = {"t": t, "mode": "live", "primed": True, "reducedMotion": False, "shown": True,
            "change": news, "seen": painted}
    paused = {**live, "mode": "paused"}
    ago = lambda us, recent=1: {"tChange": t - us, "recent": recent}
    table = [
        ("live, a change as it passes fades", live,
         (False, False, "restart")),
        ("playing, alike", {**live, "mode": "playing"}, (False, False, "restart")),
        ("just under a sample old is still news", {**live, "change": ago(499_999)},
         (False, False, "restart")),
        ("a change painted already: its fade runs on", {**live, "seen": news["tChange"]},
         (False, False, "keep")),
        ("a row's first paint is not a change", {k: v for k, v in live.items() if k != "seen"},
         (False, False, "keep")),
        ("a row painted before any change", {**live, "seen": None},
         (False, False, "restart")),
        ("after a mode or source switch the rows are only primed", {**live, "primed": False},
         (False, False, "keep")),
        ("a hidden row (a closed board) never starts a fade",
         {**live, "shown": False}, (False, False, "clear")),
        ("BB_STREAMING changes in 3 s stream: no fade",
         {**live, "change": ago(100_000, BB_STREAMING)}, (True, False, "clear")),
        ("one fewer is not streaming", {**live, "change": ago(100_000, BB_STREAMING - 1)},
         (False, False, "restart")),
        ("a change first painted a sample late is not news", {**live, "change": ago(500_000)},
         (False, False, "keep")),
        ("a fade still running is kept", {**live, "change": ago(FADE - 1), "seen": t - FADE + 1},
         (False, False, "keep")),
        ("a fade run out is cleared", {**live, "change": ago(FADE), "seen": t - FADE},
         (False, False, "clear")),
        ("a key that never changed", {**live, "change": {"tChange": None, "recent": 0},
                                      "seen": None}, (False, False, "clear")),
        ("paused, news is marked and nothing fades", paused, (False, True, "clear")),
        ("paused, a hidden row's key is marked too", {**paused, "shown": False},
         (False, True, "clear")),
        ("paused, streaming is not marked", {**paused, "change": ago(100_000, BB_STREAMING)},
         (True, False, "clear")),
        ("paused, an old change is not marked", {**paused, "change": ago(500_000)},
         (False, False, "clear")),
        ("reduced motion, news is marked instead of fading", {**live, "reducedMotion": True},
         (False, True, "clear")),
        ("reduced motion, streaming is not marked",
         {**live, "reducedMotion": True, "change": ago(100_000, BB_STREAMING)},
         (True, False, "clear")),
    ]
    return [{"name": f"rowMarks: {what}", "call": "KleinView.rowMarks", "args": [args],
             "expect": dict(zip(("streaming", "marked", "fade"), want))}
            for what, args, want in table]


def _chord_cases():
    """``chord``: the press a key table row names, from ``event.key`` and its
    modifiers. A symbol counts as typed, whatever Shift or AltGr (Ctrl+Alt
    on Windows) the layout needs for it; Ctrl/Cmd and Alt otherwise leave
    the press to the browser; on a letter or a named key Shift is its own."""
    table = [
        ("a letter, lower case", {"key": "r"}, "r"),
        ("caps lock: the same letter", {"key": "R"}, "r"),
        ("Shift+letter is its own", {"key": "R", "shift": True}, "Shift+r"),
        ("Shift+arrow is its own", {"key": "ArrowLeft", "shift": True}, "Shift+ArrowLeft"),
        ("Space is a named key", {"key": " "}, " "),
        ("Shift+Space is its own", {"key": " ", "shift": True}, "Shift+ "),
        ("AltGr \\ is \\", {"key": "\\", "altGraph": True}, "\\"),
        ("Ctrl+Alt \\ (AltGr on Windows) is \\", {"key": "\\", "ctrl": True, "alt": True}, "\\"),
        ("Shift ? is ?", {"key": "?", "shift": True}, "?"),
        ("Ctrl+\\ is the browser's", {"key": "\\", "ctrl": True}, None),
        ("Alt+\\ is the browser's", {"key": "\\", "alt": True}, None),
        ("Cmd+\\ is the browser's", {"key": "\\", "meta": True}, None),
        ("Ctrl+Alt+letter is not AltGr", {"key": "r", "ctrl": True, "alt": True}, None),
        ("Ctrl+R is the browser's", {"key": "r", "ctrl": True}, None),
        ("Cmd+R is the browser's", {"key": "r", "meta": True}, None),
        ("Alt+← is the browser's Back", {"key": "ArrowLeft", "alt": True}, None),
        ("Ctrl+F is search's", {"key": "f", "ctrl": True}, "Ctrl+f"),
        ("Cmd+F too", {"key": "f", "meta": True}, "Ctrl+f"),
        ("Ctrl+Shift+F is the browser's", {"key": "F", "ctrl": True, "shift": True}, None),
        ("Ctrl+Alt+F is the browser's", {"key": "f", "ctrl": True, "alt": True}, None),
        ("no key", {"key": ""}, None),
    ]
    return [{"name": f"chord: {what}", "call": "KleinKeys.chord", "args": [_press(press)],
             "expect": want} for what, press, want in table]


def _press(press):
    return {"shift": False, "ctrl": False, "meta": False, "alt": False, "altGraph": False,
            **press}


def _resolve_cases():
    """``resolve``: the action a press names (docs/ui-rules.md, "Keyboard"),
    or null for a key with nothing bound, a press the browser keeps, or the
    focus keeping it (``ctx.focus``: a text field keeps every key, the
    search field every key but Esc and its own, which name its actions, a
    choice its arrows and Space, a button its Space)."""
    bound = [("ArrowLeft", "stepBack"), ("ArrowUp", "stepBack"), ("ArrowRight", "stepForward"),
             ("ArrowDown", "stepForward"), (" ", "playPause"), ("Home", "oldest"),
             ("End", "live"), ("Escape", "back"), ("f", "followAction"), ("r", "fit"),
             ("v", "whatRan"), ("[", "previousChange"), ("]", "nextChange"),
             ("1", "treeView"), ("2", "timelineView"), ("?", "keySheet"), ("/", "search"),
             ("n", "nextMatch")]
    table = [(f"{key!r} is {action}", {"key": key}, None, action) for key, action in bound]
    in_field = [("Enter", False, "commitNext"), ("Enter", True, "commitPrevious"),
                ("ArrowDown", False, "previewNext"), ("ArrowUp", False, "previewPrevious"),
                ("Escape", False, "back"), ("Shift+ArrowUp", True, None), ("/", False, None),
                ("n", False, None), ("r", False, None), ("ArrowLeft", False, None),
                ("?", True, None), ("1", False, None)]
    table += [(f"the search field: {'Shift+' if shift else ''}{key!r} is {action}",
               {"key": key.removeprefix("Shift+"), "shift": shift}, "search", action)
              for key, shift, action in in_field]
    table += [
        ("AltGr [ is the previous change", {"key": "[", "altGraph": True}, None, "previousChange"),
        ("Ctrl+Alt ] (AltGr on Windows) is the next change",
         {"key": "]", "ctrl": True, "alt": True}, None, "nextChange"),
        ("Ctrl+] is the browser's", {"key": "]", "ctrl": True}, None, None),
        ("caps lock R fits", {"key": "R"}, None, "fit"),
        ("\\ is merged into R", {"key": "\\"}, None, None),
        ("AltGr \\ too", {"key": "\\", "altGraph": True}, None, None),
        ("Ctrl+R reloads the page", {"key": "r", "ctrl": True}, None, None),
        ("Ctrl+F is search", {"key": "f", "ctrl": True}, None, "search"),
        ("Ctrl+F again in the field is the browser's", {"key": "f", "ctrl": True}, "search", None),
        ("a text field keeps Ctrl+F", {"key": "f", "ctrl": True}, "text", None),
        ("Shift+N is the previous match", {"key": "N", "shift": True}, None, "previousMatch"),
        ("Enter is unbound outside the search field", {"key": "Enter"}, None, None),
        ("a text field keeps Enter", {"key": "Enter"}, "text", None),
        ("Shift+← is the previous failure", {"key": "ArrowLeft", "shift": True}, None,
         "previousFailure"),
        ("Shift+→ is the next failure", {"key": "ArrowRight", "shift": True}, None, "nextFailure"),
        ("Shift+↑ is unbound", {"key": "ArrowUp", "shift": True}, None, None),
        ("a text field keeps Shift+←", {"key": "ArrowLeft", "shift": True}, "text", None),
        ("Shift+R is unbound", {"key": "R", "shift": True}, None, None),
        ("T is unbound (the theme is a setting)", {"key": "t"}, None, None),
        ("Shift ? is the key sheet", {"key": "?", "shift": True}, None, "keySheet"),
        ("Shift 2 on a layout that types 2 with it", {"key": "2", "shift": True}, None,
         "timelineView"),
        ("a choice lets 2 through", {"key": "2"}, "choice", "timelineView"),
        ("a text field keeps ?", {"key": "?", "shift": True}, "text", None),
        ("a focused button keeps Space", {"key": " "}, "button", None),
        ("a focused button lets ← through", {"key": "ArrowLeft"}, "button", "stepBack"),
        ("a focused button lets R through", {"key": "r"}, "button", "fit"),
        ("a focused button lets Esc through", {"key": "Escape"}, "button", "back"),
        ("a choice keeps its arrows", {"key": "ArrowDown"}, "choice", None),
        ("a choice keeps Space", {"key": " "}, "choice", None),
        ("a choice lets R through", {"key": "r"}, "choice", "fit"),
        ("a text field keeps R", {"key": "r"}, "text", None),
        ("a text field keeps ←", {"key": "ArrowLeft"}, "text", None),
        ("a text field keeps Esc", {"key": "Escape"}, "text", None),
    ]
    return [{"name": f"resolve: {what}", "call": "KleinKeys.resolve",
             "args": [_press(press), {"focus": focus}], "expect": want}
            for what, press, focus, want in table]


def _sheet_cases():
    """``sheet``: the ``?`` sheet, every key of the table and nothing else,
    under its group (docs/ui-rules.md §6), a row per label with the keys
    that share it as their chips (``keyName``)."""
    names = [("ArrowLeft", "←"), ("ArrowDown", "↓"), (" ", "Space"), ("Escape", "Esc"),
             ("Home", "Home"), ("f", "F"), ("?", "?"), ("[", "["), ("1", "1"),
             ("Shift+ArrowRight", "Shift+→"), ("Ctrl+f", "Ctrl+F"), ("Shift+Enter", "Shift+Enter")]
    rows = {
        "Time": [(["←", "→", "↑", "↓"], "Transition"), (["Shift+←", "Shift+→"], "Failure"),
                 (["[", "]"], "Change"),
                 (["Space"], "Play, pause"), (["Home"], "Oldest"), (["End"], "Live"),
                 (["Esc"], "Close, clear, live")],
        "Tree": [(["F"], "Follow"), (["R"], "Show all"), (["V"], "What ran"),
                 (["1"], "Tree"), (["2"], "Timeline"), (["?"], "Keys")],
        "Search": [(["/", "Ctrl+F"], "Search"), (["Enter"], "Next match"),
                   (["Shift+Enter"], "Previous match"), (["↑", "↓"], "Preview"),
                   (["N", "Shift+N"], "Next, previous")],
    }
    sheet = [{"group": group, "rows": [{"keys": keys, "label": label} for keys, label in table]}
             for group, table in rows.items()]
    return ([{"name": f"keyName: {press!r} is {name}", "call": "KleinKeys.keyName",
              "args": [press], "expect": name} for press, name in names]
            + [{"name": "sheet: every key once, by group and label", "call": "KleinKeys.sheet",
                "args": [], "expect": sheet}])


def key_vectors():
    """The key table: ``chord``, ``resolve`` and the ``?`` sheet, behaviour
    by behaviour."""
    return {"modules": {"KleinKeys": str(STATIC / "keys.js")},
            "cases": _chord_cases() + _resolve_cases() + _sheet_cases()}


# The nested mock's names, in tree order (MoveTo's type differs from its
# name), and two keys: what search.js ranks.
SEARCH_NODES = [
    (1, "fetch"), (2, "BatteryOk"), (3, "getItem"), (4, "FetchItem"), (5, "fetchSteps"),
    (6, "MoveTo"), (7, "pickUp"), (8, "GraspItem"), (9, "grasp"), (10, "OpenGripper"),
    (11, "grip"), (12, "CloseGripper"), (13, "regripTimeout"), (14, "Regrip"),
    (15, "retrySuction"), (16, "SuctionPick"), (17, "Sequence")]
SEARCH_KEYS = [{"board": "FetchMission", "key": "held"},
               {"board": "GraspItem", "key": "grip_force"}]


def _fuzzy_cases():
    """``fuzzy``: where a match lands (word starts, humps, after a separator,
    a run beating an earlier start), smart case, and what finds nothing."""
    found = [("cg", "CloseGripper", [0, 5]), ("fs", "fetchSteps", [0, 5]),
             ("grip", "OpenGripper", [4, 5, 6, 7]), ("suc", "retrySuction", [5, 6, 7]),
             ("ok", "BatteryOk", [7, 8]), ("Grip", "OpenGripper", [4, 5, 6, 7]),
             ("grip", "GRIP", [0, 1, 2, 3]), ("ri", "Regrip", [3, 4]), ("o", "door_open", [5])]
    cases = []
    for i, (q, text, pos) in enumerate(found):
        cases += [{"name": f"fuzzy {q!r} in {text!r}", "call": "KleinSearch.fuzzy",
                   "args": [q, text], "save": f"f{i}"},
                  {"name": f"fuzzy {q!r} in {text!r}: positions", "get": f"$f{i}.pos",
                   "expect": pos}]
    misses = [("Grip", "grip", "an upper case letter matches case"),
              ("zzz", "fetch", "no subsequence"), ("suc", "Sequence", "below the cut-off"),
              ("gripper", "grip", "longer than the text"), ("", "grip", "an empty query")]
    cases += [{"name": f"fuzzy {q!r} in {text!r}: {why}", "call": "KleinSearch.fuzzy",
               "args": [q, text], "expect": None} for q, text, why in misses]
    return cases + [{"name": "fuzzy: equal text scores 2 a character", "call": "KleinSearch.fuzzy",
                     "args": ["grip", "grip"], "expect": {"score": 8, "pos": [0, 1, 2, 3]}}]


def _ranked_cases(name, query, uids, keys=()):
    """``searchAll`` for one query: its total, then each node's and key's
    place in the ranking."""
    nodes = [{"uid": uid, "name": n, "type": "Inverter" if uid == 6 else n} for uid, n in SEARCH_NODES]
    state = {"11": {"status": "FAILURE"}, "13": {"status": "FAILURE"},
             "14": {"status": "IDLE", "from": "FAILURE"}, "9": {"status": "RUNNING"}}
    out = [{"name": f"searchAll {name}", "call": "KleinSearch.searchAll",
            "args": [nodes, SEARCH_KEYS, query, state], "save": name},
           {"name": f"searchAll {name}: total", "get": f"${name}.total",
            "expect": len(uids) + len(keys)}]
    out += [{"name": f"searchAll {name}: node {i}", "get": f"${name}.nodes.{i}.uid", "expect": uid}
            for i, uid in enumerate(uids)]
    return out + [{"name": f"searchAll {name}: key {i}", "get": f"${name}.keys.{i}.key", "expect": key}
                  for i, key in enumerate(keys)]


def search_vectors():
    """``search.js`` by hand: ``fuzzy`` (above); ``parse``; ``searchAll``
    ranks nodes by score (ties in tree order) then keys, ``is:<status>``
    keeps the nodes with that status at the cursor (a "was X" too) and no
    key, a type matches when the name doesn't; ``nameFilter`` keeps a node
    whose name or subtree name matches, and filters nothing without a term;
    ``KleinRecording.searchNodes`` lists what a tree gives it; findlist.js's
    ``stepShown`` moves ↑ / ↓ only through the rows the list shows."""
    cases = _fuzzy_cases()
    cases.append({"name": "parse: one prefix, any case, and the terms", "call": "KleinSearch.parse",
                  "args": [" is:Fail  open grip "],
                  "expect": {"terms": ["open", "grip"], "status": "FAIL"}})
    for name, query, uids, keys in [
            ("grip", "grip", [11, 10, 12, 14, 13], ["grip_force"]),
            ("g: word starts first", "g", [11, 9, 3, 8, 10, 12], ["grip_force"]),
            ("two terms", "open grip", [10], []), ("is:failure", "is:failure", [11, 13, 14], []),
            ("is:FAIL with a term", "is:FAIL grip", [11, 14, 13], []), ("is:run", "IS:run", [9], []),
            ("by type", "inverter", [6], []), ("nothing", "zzz", [], []), ("empty", "  ", [], [])]:
        cases += _ranked_cases(name, query, uids, keys)
    cases += [{"name": "searchAll: two terms underline both", "get": "$two terms.nodes.0.pos",
               "expect": [0, 1, 2, 3, 4, 5, 6, 7]},
              {"name": "searchAll: a type match underlines nothing", "get": "$by type.nodes.0.pos",
               "expect": []}]
    for query, name, subtree, want in [("door", "OpenDoor", "Main", True),
                                       ("door", "Unlock", "DoorClosed", True),
                                       ("Door", "opendoor", "Main", False),
                                       ("pick lock", "PickLock", "Unlock", True),
                                       ("zzz", "PickLock", "Unlock", False)]:
        cases += [{"name": f"nameFilter {query!r}", "call": "KleinSearch.nameFilter",
                   "args": [query], "save": f"filter {query}"},
                  {"name": f"nameFilter {query!r} on {name}/{subtree}", "call": f"$filter {query}",
                   "args": [name, subtree], "expect": want}]
    cases += [{"name": f"nameFilter {q!r} filters nothing", "call": "KleinSearch.nameFilter",
               "args": [q], "expect": None} for q in ("", "is:failure")]
    # What it searches of a tree: its nodes with a uid, in tree order, each
    # with the subtree it is in (a SubTree node opens its own).
    leaf = lambda uid, name, kind: {"id": f"n{uid}", "uid": uid, "name": name,        # noqa: E731
                                    "type": kind, "category": "Action", "children": []}
    grab = {**leaf(2, "Grab", "SubTree"), "category": "SubTree", "is_subtree_root": True,
            "children": [leaf(3, "Close", "CloseGripper")]}
    tree = {"id": "n1", "uid": 1, "name": "Main", "root_tree_id": "Fetch", "type": "Sequence",
            "category": "Control", "children": [grab, {**leaf(4, "x", "Nameless"), "uid": None},
                                                leaf(5, "Go", "MoveTo")]}
    row = lambda uid, name, kind, cat, sub: {"uid": uid, "name": name, "type": kind,  # noqa: E731
                                             "category": cat, "subtree": sub}
    cases.append({"name": "searchNodes: tree order, uids only, each in its subtree",
                  "call": "KleinRecording.searchNodes", "args": [tree],
                  "expect": [row(1, "Main", "Sequence", "Control", "Fetch"),
                             row(2, "Grab", "SubTree", "SubTree", "Grab"),
                             row(3, "Close", "CloseGripper", "Action", "Grab"),
                             row(5, "Go", "MoveTo", "Action", "Fetch")]})
    cases += [{"name": f"marked {text!r} at {pos}", "call": "KleinFindList.marked", "args": [text, pos],
               "expect": want} for text, pos, want in [
                   ("OpenDoor", [4, 5, 6, 7], "Open<mark>Door</mark>"),
                   ("a<b", [0, 2], "<mark>a</mark>&lt;<mark>b</mark>"), ("grip", [], "grip")]]
    # ↑ / ↓ in the list: only through the rows it shows, 50 a group.
    few, many = _results(3, 2), _results(60, 55)        # shown: 0-49, then 60-109
    for what, results, active, step, opening, want in [
            ("down from the last wraps", few, 4, 1, False, 0), ("up from the first wraps", few, 0, -1, False, 4),
            ("opening keeps the active row", few, 2, 1, True, 2),
            ("down past the nodes shown, to the keys", many, 49, 1, False, 60),
            ("up from the first key shown", many, 60, -1, False, 49),
            ("down from the last shown wraps", many, 109, 1, False, 0),
            ("up from the first wraps to the last shown", many, 0, -1, False, 109),
            ("opening on a row not shown takes the next shown", many, 55, -1, True, 60),
            ("down from a row not shown", many, 55, 1, False, 60),
            ("up from a row not shown", many, 55, -1, False, 49),
            ("nothing to step to", _results(0, 0), 0, 1, False, 0)]:
        cases.append({"name": f"stepShown: {what}", "call": "KleinFindList.stepShown",
                      "args": [results, active, step, opening], "expect": want})
    return {"modules": {"KleinSearch": str(STATIC / "search.js"),
                        "KleinRecording": str(STATIC / "recording.js"),
                        "KleinFindList": str(STATIC / "findlist.js")}, "cases": cases}


def _results(nodes, keys):
    """searchAll's {nodes, keys} with this many of each (only the counts count)."""
    return {"nodes": [{"uid": i} for i in range(nodes)], "keys": [{"key": f"k{i}"} for i in range(keys)]}


# The dashboard's words for times, lengths and counts (format.js), by hand
# from docs/ui-rules.md §7 and §9.5. µs in, as the recording keeps time.
S = 1_000_000
FORMAT_TABLE = {
    # §7.1: elapsed from the session's start, to a tenth; from 1 h (after
    # rounding) the tenth goes. Never negative.
    "elapsed": [(0, "0:00.0"), (-5 * S, "0:00.0"), (49_999, "0:00.0"), (50_000, "0:00.1"),
                (9_600_000, "0:09.6"), (141_500_000, "2:21.5"), (3_599_940_000, "59:59.9"),
                (3_599_960_000, "1:00:00"), (3600 * S, "1:00:00"), (3_741_400_000, "1:02:21"),
                (36_000 * S, "10:00:00")],
    # §7.7: 340 ms below 1 s, 9.6 s below 1 min, then 2:03 (after rounding).
    "dur": [(0, "0 ms"), (340_000, "340 ms"), (999_400, "999 ms"), (999_600, "1.0 s"),
            (9_600_000, "9.6 s"), (59_960_000, "1:00"), (123 * S, "2:03"),
            (3723 * S, "1:02:03")],
    # The full length, for a tooltip.
    "hms": [(0, "0:00"), (147 * S, "2:27"), (3600 * S, "1:00:00"), (43_200 * S, "12:00:00")],
    # §7.4: offline, the time since last seen, whole seconds.
    "since": [(0, "0 s"), (12_700_000, "12 s"), (59_999_999, "59 s"), (60 * S, "1:00"),
              (3723 * S, "1:02:03")],
    # §7.6: a strip's tick from the session's start, as many decimals as its step needs.
    "elapsedTick": [((0, 5 * S), "0:00"), ((-5 * S, 5 * S), "0:00"), ((5 * S, 5 * S), "0:05"),
                    ((65 * S, 5 * S), "1:05"), ((90 * S, 30 * S), "1:30"),
                    ((12_500_000, 500_000), "0:12.5"), ((61_500_000, 500_000), "1:01.5"),
                    ((40, 20), "0:00.00004"), ((3600 * S, 600 * S), "1:00:00"),
                    ((3_630_500_000, 500_000), "1:00:30.5")],
    # §7.5: the Log's time from the session's start, to the ms.
    "logElapsed": [(0, "0:00.000"), (-9_603_000, "0:00.000"), (499, "0:00.000"), (500, "0:00.001"),
                   (9_603_000, "0:09.603"), (140_603_000, "2:20.603"), (140_603_499, "2:20.603"),
                   (140_603_500, "2:20.604"), (59_999_600, "1:00.000"),
                   (3_741_603_000, "1:02:21.603")],
    # §9.5: no thousands separator below 10 000, then 12.3k.
    "formatCount": [(0, "0"), (999, "999"), (4800, "4800"), (9999, "9999"),
                    (10_000, "10.0k"), (12_345, "12.3k"), (999_949, "999.9k"),
                    (999_950, "1.0M"), (3_500_000, "3.5M")],
    # Markup-safe text: the four characters HTML and its attributes care about.
    "escapeHtml": [('a<b> & "c"', "a&lt;b&gt; &amp; &quot;c&quot;"), ("plain 'x'", "plain 'x'"), (12, "12")],
}


def format_vectors():
    """``format.js``: each word by hand; the wall clock in the local zone,
    and the Log's time as the harness model words it too."""
    cases = [{"name": f"{fn}{arg if isinstance(arg, tuple) else (arg,)}", "call": f"KleinFormat.{fn}",
              "args": list(arg) if isinstance(arg, tuple) else [arg], "expect": want}
             for fn, table in FORMAT_TABLE.items() for arg, want in table]
    for t in (T0, T0 + 201_030, T0 + 150_000, T0 + 86_399 * S + 999_999):   # rounded, across midnight
        cases.append({"name": f"abs({t})", "call": "KleinFormat.abs", "args": [t], "expect": fmt_abs(t)})
        cases.append({"name": f"wall({t})", "call": "KleinFormat.wall", "args": [t], "expect": fmt_wall(t)})
    for us in (1_500, 2_500, 61_000_499, 7_000_500, 3_600_000_001, 3_599_950_000, -1):
        cases.append({"name": f"logElapsed({us}) as the harness words it", "call": "KleinFormat.logElapsed",
                      "args": [us], "expect": fmt_log(us)})
        cases.append({"name": f"elapsed({us}) as the harness words it", "call": "KleinFormat.elapsed",
                      "args": [us], "expect": fmt_elapsed(us)})
    # A value too long to show: its first 2000 characters, then its length as
    # a count (no thousands separator below 10 000, then 12.3k).
    for n, words in ((2000, None), (2001, "2001"), (5432, "5432"), (12_345, "12.3k")):
        text = "x" * n
        cases.append({"name": f"exactText of {n} characters", "call": "KleinRenderers.exactText",
                      "args": [text], "expect": text if words is None
                      else f"{text[:2000]}\u2026 ({words} chars total)"})
    return {"modules": {"KleinFormat": str(STATIC / "format.js"),
                        "KleinRenderers": str(STATIC / "renderers.js")}, "cases": cases}


def _strip_tip(rec, model, s, t, stretch, reach):
    """``stripTip`` by hand from docs/architecture.md, "The bar and strips":
    on a tree run's tab (after the first) the reload; else the stretch round
    t, on a grid from r0, and what happened in it; times elapsed from the
    session's start, then the wall clock."""
    for run in model.runs()[1:]:
        seg = next(x for x in rec.segments if x.id == run[0])
        if abs(seg.t_begin - t) <= reach:
            tree = seg.layout.tree
            return (f"Tree reloaded · {tree.get('root_tree_id') or tree['name']}"
                    f" · {fmt_elapsed(seg.t_begin - rec.t_origin)} · {fmt_wall(seg.t_begin)}")
    a = s["r0"] + math.floor((t - s["r0"]) / stretch) * stretch
    b = a + stretch
    if a >= s["head"] and s["end"] > s["head"]:
        facts = "Offline"
    elif b <= s["tMin"] or a >= s["head"] or any(g0 <= a and g1 >= b for g0, g1, _k in rec.gaps):
        facts = "Not recorded"
    else:
        facts = transitions(model.count_in(a, b))
        inside = [(seg, uid) for seg, _q, ts, uid in model.failures() if a < ts <= b]
        if inside:
            names = list(dict.fromkeys(model.names[seg][uid][0] for seg, uid in inside))
            facts += (f" · {len(inside)} failure{'' if len(inside) == 1 else 's'}: "
                      + ", ".join(names[:3]) + (", …" if len(names) > 3 else ""))
    return f"{fmt_range(a, b, rec.t_origin)} · {facts}"


def words_vectors():
    """``words.js`` on ``build_named`` (evicted, a restart, a swap, an
    outage gap, failures) and on the ``visited`` recording (nothing
    dropped): the kept span, the dropped-history line, the eviction banner
    and the strips' tooltip, online and offline, at every tree run's tab,
    just off it and over a sweep past both ends, and a Log row's change
    words for every pair of statuses; expected by hand from the
    harness Model."""
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        rec, frames = build_named()
        cases = store_cases("named", frames)
        kept = fmt_span(rec.head - rec.t_min)
        ref = {"$ref": "named_rec"}
        cases += [
            {"name": "named: keptSpan", "call": "KleinWords.keptSpan", "args": [ref], "expect": kept},
            {"name": "named: droppedNote", "call": "KleinWords.droppedNote", "args": [ref],
             "expect": f"Transitions older than the kept {kept} were dropped"},
            {"name": "nothing: droppedNote", "call": "KleinWords.droppedNote", "args": [None],
             "expect": None},
            {"name": "named: evictedNote", "call": "KleinWords.evictedNote", "args": [ref],
             "expect": f"Older than the kept {kept}: moved to the oldest kept transition"}]
        model = Model(dump(rec), _layouts(rec))
        fails = _failures(model)
        tabs = [next(x for x in rec.segments if x.id == run[0]).t_begin for run in model.runs()[1:]]
        reach = 50
        for offline in (0, 3_000):
            s = {"r0": rec.t_min, "tMin": rec.t_min, "head": rec.head, "end": rec.head + offline}
            for stretch in (200, 1_500):
                lo, hi = rec.t_min - 2 * stretch, s["end"] + 2 * stretch
                sweep = [lo + (hi - lo) * i // 40 for i in range(41)]
                for t in sorted({*tabs, *(x + reach + 1 for x in tabs), *sweep}):
                    want = _strip_tip(rec, model, s, t, stretch, reach)
                    cases.append({"name": f"named: stripTip at {t - T0} (offline {offline}, {stretch})",
                                  "call": "KleinWords.stripTip",
                                  "args": [ref, s, t, {"fails": fails, "stretch": stretch,
                                                       "reach": reach}],
                                  "expect": want})
        # One stretch exactly the outage gap, and one over everything kept.
        (g0, g1, _kind), = rec.gaps
        whole = rec.head - rec.t_min + 1
        for r0, stretch in ((g0, g1 - g0), (rec.t_min - 1, whole)):
            s = {"r0": r0, "tMin": rec.t_min, "head": rec.head, "end": rec.head}
            cases.append({"name": f"named: stripTip over {r0 - T0}+{stretch}", "call": "KleinWords.stripTip",
                          "args": [ref, s, r0 + 1, {"fails": fails, "stretch": stretch, "reach": reach}],
                          "expect": _strip_tip(rec, model, s, r0 + 1, stretch, reach)})
        assert cases[-2]["expect"].endswith("Not recorded") and ", …" in cases[-1]["expect"]
        tips = [c["expect"] for c in cases if "stripTip" in c["name"]]
        for kind in ("Tree reloaded", "· Offline", "· Not recorded", "failure", "transitions"):
            assert any(kind in tip for tip in tips), kind
        statuses = ("IDLE", "RUNNING", "SUCCESS", "FAILURE", "SKIPPED")
        cases += [{"name": f"changeWords {a} {b}", "call": "KleinWords.changeWords", "args": [a, b],
                   "expect": change_words(a, b)} for a in statuses for b in statuses if a != b]
        cases += store_cases("whole", _visited_recording()[1])
        cases.append({"name": "whole: droppedNote", "call": "KleinWords.droppedNote",
                      "args": [{"$ref": "whole_rec"}], "expect": None})
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinWords": str(STATIC / "words.js")}, "cases": cases}


def _marks_age_out_cases():
    """``marksAgeOut``: a tick repaints the panel only while its last paint
    left a mark that can age out, at most once per sample of time shown."""
    t = 10 * SEC
    marked = {"t": t, "marked": True}
    table = [
        ("a mark, a sample later: repaint", marked, t + 500_000, True),
        ("a mark, under a sample later: wait", marked, t + 499_999, False),
        ("a mark, the time shown still (paused): never", marked, t, False),
        ("no mark: an idle panel never repaints", {**marked, "marked": False}, t + 5 * SEC, False),
        ("no paint yet", None, t, False),
    ]
    return [{"name": f"marksAgeOut: {what}", "call": "KleinView.marksAgeOut",
             "args": [painted, at], "expect": want} for what, painted, at, want in table]


# The status frames' samples without a recording: BB_SAMPLES (a change, a
# removal, a key streaming at 2 Hz), then a new board and a gap of 2.5 s.
BB_FRAMES = BB_SAMPLES + [
    (6.5, {"Main": {"phase": "c", "n": 5, "k": 2, "late": "new"}, "Sub": {"goal": {"x": 1}},
           "Late": {"x": 1}}),
    (7.0, {"Main": {"phase": "c", "n": 5, "k": 2, "late": "new"}, "Sub": {"goal": {"x": 1}},
           "Late": {"x": 2}}),
    (9.5, {"Main": {"phase": "d", "n": 5, "k": 2, "late": "new"}, "Sub": {"goal": {"x": 1}},
           "Late": {"x": 2}}),
]


def _model(track, seg=0):
    """A Model of one Python track, as its /debug/state blackboard entry."""
    return Model({"segments": [], "records": [], "blackboard": [
        {"seg": seg, "t_start": track.t_start, "boards": dict(track.boards),
         "changes": [list(c) for c in track.changes()]}]})


def bb_frame_vectors():
    """BB_FRAMES fed whole into a track by ``addBoards`` and evicted to the
    last BB_RECENT, as the dashboard does without a recording; after each,
    every key's ``bbChange`` and the boards at the newest sample, expected
    from the harness Model of the same samples in a Python track."""
    cases = [{"name": "frames: a track", "call": "KleinRecording.createTrack", "save": "frames"}]
    track = BlackboardTrack()
    for i, (dt, boards) in enumerate(BB_FRAMES):
        t = T0 + int(dt * SEC)
        track.add(t, boards)
        track.evict_before(t - BB_RECENT)
        model = _model(track)
        at = f"at {(t - T0) / SEC:+}"
        cases.append({"name": f"frames {i}: addBoards", "call": "$frames.addBoards",
                      "args": [t, boards], "save": f"frames_{i}"})
        cases.append({"name": f"frames {i}: evictBefore", "call": "$frames.evictBefore",
                      "args": [t - BB_RECENT], "save": f"frames_{i}_evict"})
        cases.append({"name": f"frames: boards {at}", "call": "$frames.at", "args": [t],
                      "expect": model.bb_at(0, t)})
        for board, key in BB_KEYS + [("Late", "x")]:
            t_change, recent = model.bb_change(0, board, key, t)
            cases.append({"name": f"frames: bbChange {board}/{key} {at}",
                          "call": "KleinRecording.bbChange",
                          "args": [{"$ref": "frames"}, board, key, t],
                          "expect": {"tChange": t_change, "recent": recent}})
    return cases


def bb_change_vectors():
    """Whole and after an eviction that cuts between Main/k's removal and
    its return and keeps Sub/goal's set value as the base (not a change);
    each row's marks (``KleinView.rowMarks``) at every time, against the
    Model, and behaviour by behaviour; and when a tick repaints them
    (``KleinView.marksAgeOut``)."""
    cases = (_bb_change_cases("bb") + _bb_change_cases("bb_evicted", evict_before=5.2)
             + bb_frame_vectors() + _row_mark_cases() + _marks_age_out_cases())
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinCursor": str(STATIC / "cursor.js"),
                        "KleinView": str(STATIC / "view.js")}, "cases": cases}


# --------------------------------------------------------------------------- #
# Tree runs and counts, expected from the harness Model
# --------------------------------------------------------------------------- #
def dump(rec):
    """What ``GET /debug/state`` dumps of rec's segments, records, head and
    blackboards: all the Model needs for tree runs, counts and the head's
    time."""
    return {"segments": [{"id": s.id, "t_begin": s.t_begin, "start_seq": s.start_seq,
                          "head_seq": s.head_seq, "start_state": list(s.state_at_seq(s.start_seq)),
                          "layout_id": s.layout.generation} for s in rec.segments],
            "records": [[ts, uid, status] for s in rec.segments
                        for _seq, ts, uid, status in s.iter_records(s.start_seq, s.head_seq)],
            "head": rec.head,
            "t_origin": rec.t_origin,
            "blackboard": [{"seg": s.id, "t_start": s.blackboard.t_start,
                            "boards": dict(s.blackboard.boards),
                            "changes": [list(c) for c in s.blackboard.changes()]}
                           for s in rec.segments]}


def _tree_run_cases(name, rec):
    return [{"name": f"{name}: treeRuns", "call": "KleinRecording.treeRuns",
             "args": [{"$ref": f"{name}_rec"}], "expect": Model(dump(rec)).runs()}]


def _visited_recording():
    """``(recording, frames)``: a tree run twice around a swap, kept whole
    (``_visited_scenario``)."""
    a, b = _layout(1, [1, 2, 3, 4, 5, 6]), _layout(2, [1, 2, 6])
    rec = Recording(keep_us=10**9)
    frames = []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("x")
    t = T0
    for tree, baseline, records in ((a, [0, 0, 12, 10, 0, 0, 0], [(1, 1), (1, 0), (4, 4), (5, 0)]),
                                    (b, [0] * 7, [(6, 1)]),
                                    (a, [0] * 7, [(6, 3)])):
        rec.begin_segment(tree, t, bytearray(baseline))
        rec.append([(t + i, uid, status) for i, (uid, status) in enumerate(records)])
        t += 100
        rec.advance_head(t)
    return rec, frames


def _visited_scenario():
    """Failures and ``ranIn`` where they tell nodes apart: a tree run twice
    around a swap. In its first segment uid 2 starts "was SUCCESS" (it
    ran), uid 3 starts at the 10 + IDLE a publisher writes for an IDLE on
    an idle node (it never ran), uid 1 runs and idles, uid 4 is SKIPPED,
    uid 5 only gets an IDLE; the other tree runs uid 6; and the tree's
    second segment runs uid 6, which its first never did."""
    rec, frames = _visited_recording()
    cases = store_cases("visited", frames)
    cases += [{"name": f"visited_s{s.id}: get", "call": "$visited_rec.segment", "args": [s.id],
               "save": f"visited_s{s.id}"} for s in rec.segments]
    # A leaf failing (uid 6 in the last segment) while the root doesn't is
    # no failure; in the first segment "was SUCCESS" is not running, a
    # SKIPPED record is.
    cases = cases + _failure_and_ran_cases("visited", rec)
    assert next(c for c in cases if c["name"] == "visited: failures")["expect"] == []
    return cases


def _node_change_cases():
    """``nodeChange(seg, uid, seq, dir)`` (and ``nodeChanges``, both ways, and
    ``KleinCursor.changeSteps``, the clocks they give [ and ]) on ``build_named`` (eviction, a
    restart, a swap, duplicate timestamps), from every cursor seq of every
    segment, for every uid, both ways: the cursor seq just past the next
    (dir 1) or previous (dir -1) record that changed uid's state, or null.
    Expected from the harness Model (``changes``, its replay of the dump),
    and those changes' times checked against ``Model.intervals``."""
    rec, frames = build_named()
    model = Model(dump(rec))
    cases = store_cases("named", frames)
    for s in rec.segments:
        seg, records = model.segments[s.id]
        changes = {uid: model.changes(s.id, uid) for uid in s.layout.uids}
        ref = f"named_s{s.id}"
        cases.append({"name": f"{ref}: get", "call": "$named_rec.segment", "args": [s.id],
                      "save": ref})
        first = min(ts for ts, _u, _s in records) - 1
        for uid, seqs in changes.items():
            starts = [t0 for t0, _t1, _v in model.intervals(s.id, uid, first, rec.head)[1:]]
            assert [model.record(s.id, q - 1)[0] for q in seqs] == starts, (s.id, uid)
            for seq in range(seg["start_seq"], seg["head_seq"] + 1):
                nxt = next((q for q in seqs if q > seq), None)
                prev = next((q for q in reversed(seqs) if q < seq), None)
                for direction, want in ((1, nxt), (-1, prev)):
                    cases.append({"name": f"{ref}: nodeChange uid {uid} from {seq} dir {direction}",
                                  "call": "KleinRecording.nodeChange",
                                  "args": [{"$ref": ref}, uid, seq, direction], "expect": want})
                # Both at once, asked twice (the second answer kept).
                cases += [{"name": f"{ref}: nodeChanges uid {uid} from {seq} ({ask})",
                           "call": "KleinRecording.nodeChanges", "args": [{"$ref": ref}, uid, seq],
                           "expect": [prev, nxt]} for ask in ("asked", "again")]
                # [ and ] on the selected node: the cursor paused just past each.
                cases.append({"name": f"{ref}: changeSteps node {uid} from {seq}",
                              "call": "KleinCursor.changeSteps",
                              "args": [{"$ref": "named_rec"}, {"kind": "node", "uid": uid},
                                       {"seg": s.id, "seq": seq, "t": 0, "live": False}],
                              "expect": [None if q is None else {"mode": "paused", "seg": s.id, "seq": q}
                                         for q in (prev, nxt)]})
    some = {"seg": rec.segments[0].id, "seq": rec.segments[0].start_seq, "t": 0, "live": False}
    cases += [{"name": f"changeSteps with {what}", "call": "KleinCursor.changeSteps",
               "args": [{"$ref": "named_rec"}, sel, pos], "expect": [None, None]}
              for what, sel, pos in (("no selection", None, some),
                                     ("no position", {"kind": "node", "uid": 1}, None))]
    return cases


def _layouts(rec):
    """Each segment's layout tree, as ``Model(dump, layouts)`` takes them."""
    return {str(s.id): s.layout.tree for s in rec.segments}


def _failures(model):
    """``Model.failures`` as ``KleinRecording.failures`` returns them."""
    return [{"segId": seg, "seq": seq, "t": t, "uid": uid} for seg, seq, t, uid in model.failures()]


def _failure_and_ran_cases(name, rec):
    """``failures`` and ``ranIn`` on the recording saved as ``name``,
    expected from the harness Model: the failures over every kept segment,
    and per segment what ran in windows before it, round its records, over
    all of it and of no length."""
    ref = {"$ref": f"{name}_rec"}
    model = Model(dump(rec), _layouts(rec))
    cases = [{"name": f"{name}: failures", "call": "KleinRecording.failures", "args": [ref],
              "expect": _failures(model)}]
    for s in rec.segments:
        end = s.t_end if s.t_end is not None else rec.head
        times = [r[1] for r in s.iter_records(s.start_seq, s.head_seq)]
        mid = times[len(times) // 2]
        windows = [(s.t_begin - 1000, s.t_begin - 1), (s.t_begin - 1000, s.t_begin),
                   (mid - 50, mid + 50), (mid, mid), (s.t_begin, end), (end - 40, end + 1000)]
        for t0, t1 in windows:
            cases.append({"name": f"{name}_s{s.id}: ranIn {t0 - T0}..{t1 - T0}",
                          "call": "KleinRecording.ranIn",
                          "args": [ref, {"$ref": f"{name}_s{s.id}"}, t0, t1],
                          "expect": sorted(model.ran_in(s.id, t0, t1))})
    # ranInTree: per tree drawn, over the segments of that tree that had
    # not ended before the window.
    for tree_id in dict.fromkeys(s.layout.tree["id"] for s in rec.segments):
        mine = [s for s in rec.segments if s.layout.tree["id"] == tree_id]
        for t0, t1 in ((rec.t_min, rec.head), (mine[0].t_begin, mine[0].t_begin + 100),
                       (mine[-1].t_end or rec.head, rec.head + 1000)):
            want = set().union(*(model.ran_in(s.id, t0, t1) for s in mine
                                 if s.t_end is None or s.t_end >= t0))
            cases.append({"name": f"{name}: ranInTree {tree_id} {t0 - T0}..{t1 - T0}",
                          "call": "KleinRecording.ranInTree", "args": [ref, tree_id, t0, t1],
                          "expect": sorted(want)})
    return cases


# A tree to fail in: a Sequence over a Parallel of two leaves and an
# Inverter over a third.
FAIL_TREE = _node(1, "Sequence", [_node(2, "Parallel", [_node(3, "a"), _node(4, "b")]),
                                  _node(5, "Inverter", [_node(6, "c")])])
# And one of decorators: a Fallback over a Sequence of two leaves, a leaf,
# and a Retry over a Repeat over an Inverter over a leaf.
DECOR_TREE = _node(1, "Fallback", [
    _node(2, "Sequence", [_node(3, "a"), _node(4, "b")]), _node(5, "d"),
    _node(6, "Retry", [_node(7, "Repeat", [_node(8, "Inverter", [_node(9, "c")])])])])
R_, S_, F_, I_ = 1, 2, 3, 0                             # RUNNING, SUCCESS, FAILURE, IDLE
GAP_STEP = (100, [(4, R_), (4, S_)])


def _failure_scenario():
    """``failures`` asked as the recording grows and is evicted, each
    answer by hand and from the harness Model: the pin walks down from the
    root to the child whose FAILURE came last in the node's own run, and
    stops at a node none of whose children failed. Run 1: both of the
    Parallel's leaves fail, b last: b. Run 2: a fails, b succeeds: a. Run
    3: no leaf fails, the Inverter does: the Inverter. Run 4: a fails but
    the Parallel succeeds, then the Inverter over a success fails: the
    Inverter, not the last leaf to fail. Run 5: a fails, then its records
    are evicted before the Parallel and the root fail: of what is kept,
    the Parallel. A leaf failing while the root doesn't is no failure.
    On DECOR_TREE: every child of the Fallback fails, the Retry last; in
    its second try the Inverter fails over c's success, though c failed
    in the round before (the Inverter succeeding over it, so the Repeat
    went round again): the Inverter."""
    idle = [(u, I_) for u in (1, 2, 3, 4, 5, 6)]
    filler = [(4, R_), (4, S_)] * 6
    steps = [
        [(1, R_), (2, R_), (3, R_), (4, R_), (3, F_), (4, F_), (2, F_), (1, F_), *idle,
         (1, R_), (2, R_), (3, F_), (4, S_), (2, F_), (1, F_), *idle],
        [(1, R_), (2, R_), (3, S_), (4, S_), (2, S_), (5, R_), (6, S_),
         (5, F_), (1, F_), *idle, (1, R_), (2, R_), (3, F_), (4, S_), (2, S_), (5, R_), (6, S_),
         (5, F_), (1, F_), *idle, (1, R_), (2, R_), (3, F_), *filler],
        [*filler, (2, F_), (1, F_)],                    # the end of run 5
        GAP_STEP,                                       # time passes: its start goes
    ]
    cases = _failure_cases("fail", FAIL_TREE, steps, [[4, 3], [4, 3, 5, 5], [4, 3, 5, 5, 3], [2]], 100)
    decor = [(1, R_), (2, R_), (3, S_), (4, F_), (2, F_), (5, R_), (5, F_), (6, R_),
             (7, R_), (8, R_), (9, S_), (8, F_), (7, F_),                            # the Retry's first try
             (7, R_), (8, R_), (9, F_), (8, S_), (8, R_), (9, S_), (8, F_), (7, F_),  # and its second
             (6, F_), (1, F_)]
    return cases + _failure_cases("decor", DECOR_TREE, [decor], [[8]], 10_000)


def _barista_failure_cases():
    """``failures`` on one lap of the mock's barista, recorded as the mock
    records it: its root fails when the cup regrasp's last try fails too,
    pinned on that GraspCup (uid 28, not the first try's 24), and on
    ShotTimeOk (uid 43)."""
    tree = mock_robot.BARISTA
    lay = parse_layout(tree.xml, 1)
    clock = [0.0]
    recorder = mock_robot.TransitionRecorder(clock=lambda: clock[0], wall_clock=lambda: T0 / 1e6)
    recorder.start()
    before = {}
    for dur, status, _bb in tree.timeline:
        recorder.record(before, status, tree.uids)
        before = status
        clock[0] += dur * 0.01
    records = [(T0 + t, uid, status) for t, uid, status in decode_transitions(recorder.drain())]
    rec, frames = Recording(), []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("barista")
    rec.begin_segment(lay, T0, bytearray(lay.size))
    rec.append(records)
    rec.advance_head(records[-1][0])
    want = _failures(Model(dump(rec), _layouts(rec)))
    assert {f["uid"] for f in want} == {28, 43}, want
    return store_cases("barista", frames) + [{"name": "barista: failures", "call": "KleinRecording.failures",
                                              "args": [{"$ref": "barista_rec"}], "expect": want}]


def _failure_cases(name, tree, steps, hand, keep_us):
    """``failures`` on a recording of ``tree`` after each step of records
    (GAP_STEP: time passes, then a few records),
    as ``hand`` lists their pins and as the harness Model has them."""
    uids = sorted(children(tree))
    lay = layout(tree=tree, uids=uids)
    rec, frames, ref = Recording(keep_us=keep_us), [], {"$ref": f"{name}_rec"}
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe(name)
    rec.begin_segment(lay, T0, bytearray(lay.size))
    t = T0
    cases = store_cases(name, frames)
    for i, records in enumerate(steps):
        del frames[:]
        if records is GAP_STEP:
            t, records = t + GAP_STEP[0], GAP_STEP[1]
        rec.append([(t + j + 1, uid, status) for j, (uid, status) in enumerate(records)])
        t += len(records)
        rec.advance_head(t)
        rec.evict(t)
        model = Model(dump(rec), _layouts(rec))
        want = _failures(model)
        assert [f["uid"] for f in want] == hand[i], (name, i, want)
        cases += [{"name": f"{name}: ingest {i}.{j}", "call": f"${name}.ingest", "args": [_arg(f)],
                   "expect": True} for j, f in enumerate(frames)]
        cases.append({"name": f"{name}: failures after step {i}", "call": "KleinRecording.failures",
                      "args": [ref], "expect": want})
    return cases


def _count_cases(name, rec):
    """``countIn`` between neighbouring edges at every 7th record time, a µs
    either side, each segment's begin and past both ends, and over wider
    spans across segments, the gap and the evicted start; ``busiestColumn``
    at a few column lengths."""
    ref = {"$ref": f"{name}_rec"}
    model = Model(dump(rec))
    times = sorted({r[0] for _s, records in model.segments.values() for r in records})
    edges = sorted({t + e for t in times[::7] for e in (-1, 0, 1)}
                   | {s.t_begin for s in rec.segments} | {rec.t_min - 1, rec.head + 1})
    cases = [{"name": f"{name}: countIn {len(e)} edges from {e[0] - T0}", "call": "KleinRecording.countIn",
              "args": [ref, e], "expect": [model.count_in(a, b) for a, b in zip(e, e[1:])]}
             for e in (edges, edges[::9], [edges[0], edges[-1]], edges[5:6])]
    cases += [{"name": f"{name}: busiestColumn {d}", "call": "KleinRecording.busiestColumn",
               "args": [ref, d], "expect": model.busiest_column(d)} for d in (1, 7, 40, 1000)]
    return cases


def _growing_cases(d=50):
    """``busiestColumn`` (at one column length, as the overview asks it) and
    two windows, asked again as the recording grows: a drain adding to the
    column the last one ended in, then a new segment after a gap. Live, a
    200 µs window follows the head; made 30 s (longer than the recording)
    and paused, it holds still where the pause left it, pans right up to the
    head and left down to that pause point, and follows the head again live.
    Paused from the start, a 30 s one holds still through a scrub, its
    release and the head moving on."""
    rec, frames, ref = Recording(), [], {"$ref": "grow_rec"}
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("grow")
    a, b = _layout(1, [1, 2, 3]), _layout(2, [1, 2, 3, 4])
    rec.begin_segment(a, T0, bytearray(a.size))
    steps = [lambda: rec.append([(T0 + 10, 1, 1), (T0 + 10, 2, 1), (T0 + 20, 2, 2)]),
             lambda: rec.append([(T0 + 20, 3, 1), (T0 + 30, 1, 2), (T0 + 200, 1, 1)]),
             lambda: (rec.end_segment(T0 + 300), rec.add_gap(T0 + 300, T0 + 400, "outage"),
                      rec.begin_segment(b, T0 + 400, bytearray(b.size)),
                      rec.append([(T0 + 401, 4, 1), (T0 + 420, 4, 2), (T0 + 449, 1, 1)]))]
    # After each step, given the cursor live and paused at T0 + 10: the
    # windows' calls, [(window, call, args, the window expected)]. The heads
    # are T0 + 20, + 200 and + 449.
    wide = lambda t: _window(t, 30_000_000, True)      # 30 s: longer than the recording
    windows = [
        lambda live, paused: [("following", "sync", [ref, live], wide(T0 + 20)),
                              ("following", "set", [T0 + 20, 200], _window(T0 + 20, 200, True)),
                              ("held", "sync", [ref, paused], wide(T0 + 20)),
                              ("held", "hold", [True], wide(T0 + 20))],
        lambda live, paused: [("following", "sync", [ref, live], _window(T0 + 200, 200, True)),
                              ("following", "set", [T0 + 200, 30_000_000], wide(T0 + 200)),
                              ("held", "sync", [ref, paused], wide(T0 + 20)),
                              ("held", "hold", [False], wide(T0 + 20))],
        lambda live, paused: [("following", "sync", [ref, paused], wide(T0 + 200)),
                              ("following", "set", [T0 + 300],
                               _window(T0 + 300, 30_000_000, False)),
                              ("following", "set", [T0 + 10_000],
                               _window(T0 + 449, 30_000_000, False)),
                              ("following", "set", [T0],
                               _window(T0 + 200, 30_000_000, False)),
                              ("following", "sync", [ref, live], wide(T0 + 449)),
                              ("held", "sync", [ref, paused], wide(T0 + 20))]]
    cases = store_cases("grow", frames)
    cases += [{"name": f"grow: a {w} window", "call": "KleinWindow.create", "save": f"grow_{w}"}
              for w in ("following", "held")]
    for i, step in enumerate(steps):
        del frames[:]
        step()
        rec.advance_head(rec.segments[-1].last_ts)
        cases += [{"name": f"grow: ingest {i}.{j}", "call": "$grow.ingest", "args": [_arg(f)],
                   "expect": True} for j, f in enumerate(frames)]
        cases.append({"name": f"grow: busiestColumn {d} after step {i}",
                      "call": "KleinRecording.busiestColumn", "args": [ref, d],
                      "expect": Model(dump(rec)).busiest_column(d)})
        for w, call, args, expect in windows[i](_head_pos(rec), _paused_at(rec, T0 + 10)):
            cases += _window_call(f"grow_{w}", f"grow: the {w} window after step {i}",
                                  call, args, expect)
    return cases


# --------------------------------------------------------------------------- #
# What one render shows (view.js)
# --------------------------------------------------------------------------- #
# The latest frames, for when the recording isn't the source: a tree of their
# own, a status, the boards (None before the first blackboard frame) and
# their track, fed one sample at the gateway's own clock (FRAMES_T).
FRAMES_TREE = {"id": "9:1", "uid": 1, "name": "FromFrames", "children": []}
FRAMES_STATUS = {"1": {"status": "RUNNING", "from": "IDLE"}}
FRAMES_BOARDS = {"Main": {"x": 1}}
FRAMES_T = 42_000_000
# What the blackboard panel says when it lists no board.
NONE_TEXT = "No blackboards"
EARLY_TEXT = "No blackboard sample yet"
DROPPED_TEXT = "Blackboard history dropped"
FILE_TEXT = "No blackboard in this file"
WAITING_TEXT = "No values"


def _frames(boards=FRAMES_BOARDS):
    return {"tree": FRAMES_TREE, "status": FRAMES_STATUS, "boards": boards,
            "track": {"$ref": "frames_track"}}


def _status(segment, seq):
    return {str(uid): v for uid, v in decode_state(segment.state_at_seq(seq),
                                                   segment.layout.uids).items()}


def _of_recording(rec, clock, now):
    """What a frame shows of ``rec`` at ``clock``: the position (cursor_pos),
    its segment, tree and state, the failures (the harness Model's) and the
    one the cursor is on."""
    pos = cursor_pos(clock, now, rec)
    segment = next(s for s in rec.segments if s.id == pos["seg"])
    fails = _failures(Model(dump(rec), _layouts(rec)))
    at = next((i for i, f in enumerate(fails) if not pos["live"]
               and (f["segId"], f["seq"]) == (pos["seg"], pos["seq"])), -1)
    return {"pos": pos, "source": "recording", "seg.id": segment.id,
            "tree.id": segment.layout.tree["id"], "status": _status(segment, pos["seq"]),
            "fails": fails, "failAt": at}


# What a frame of the latest frames shows (the cursor aside).
OF_FRAMES = {"source": "frames", "seg": None, "tree": FRAMES_TREE, "status": FRAMES_STATUS,
             "t": FRAMES_T, "clockMode": "live", "mode": "live", "viewingPast": False,
             "noBoards": False, "fails": [], "failAt": -1}


def _frame_cases(name, rec, clock, expect, panels=(), now=0, support="on", frames=None,
                 online=True):
    """``KleinView.frame`` saved as ``name`` and each path of ``expect`` read
    from it; then ``KleinView.panel`` at it for each ``(wasLive, want)`` in
    ``panels``, ``want`` None (the panel left as it is) or paths to read.
    ``online``: whether the robot (and klein) are reachable."""
    frames = frames or _frames()
    args = {"rec": rec, "clock": clock, "nowMs": now, "frames": frames, "support": support,
            "online": online}
    cases = [{"name": f"{name}: frame", "call": "KleinView.frame", "args": [args], "save": name}]
    cases += [{"name": f"{name}: {path}", "get": f"${name}.{path}", "expect": value}
              for path, value in expect.items()]
    for was_live, want in panels:
        p = f"{name}_panel_{'live' if was_live else 'past'}"
        call = {"name": p, "call": "KleinView.panel", "args": [{"$ref": name}, frames, was_live]}
        if want is None:
            cases.append({**call, "expect": None})
            continue
        cases.append({**call, "save": p})
        cases += [{"name": f"{p}: {path}", "get": f"${p}.{path}", "expect": value}
                  for path, value in want.items()]
    return cases


def _frame_scenario():
    """A robot's recording streamed into a store a step at a time (before
    and after its backfill, a first segment, the first chunk and blackboard
    evicted, the robot gone, a tree swap), with a frame after each step;
    then an opened file without a sidecar."""
    rec, sent = Recording(keep_us=2_000), []
    Streamer(rec, lambda clients, f: sent.append(f)).subscribe("view")
    ref, at = {"$ref": "view_rec"}, lambda t: T0 + t
    cases = [{"name": "view: a store", "call": "KleinRecording.createStore", "save": "view"},
             {"name": "frames: a track", "call": "KleinRecording.createTrack",
              "save": "frames_track"},
             {"name": "frames: a sample", "call": "$frames_track.addBoards",
              "args": [FRAMES_T, FRAMES_BOARDS], "save": "frames_track_"}]

    def feed(step, count=None):
        out = [{"name": f"view: ingest {step}.{i}", "call": "$view.ingest", "args": [_arg(f)],
                "expect": True} for i, f in enumerate(sent[:count])]
        del sent[:count]
        return out + [{"name": f"view: the recording after {step}", "get": "$view.recording",
                       "save": "view_rec"}]

    live, still = {"mode": "live"}, {"evicted": False, "playing": False}
    # Without a recording, and before its backfill is done: the frames.
    cases += _frame_cases("no recording", None, live, {
        **OF_FRAMES, **still, "clock": live, "pos": None}, panels=[
        (True, {"boards": FRAMES_BOARDS, "opts.t": FRAMES_T, "opts.mode": "live",
                "opts.track.tLast": FRAMES_T, "opts.empty": NONE_TEXT})])
    cases += _frame_cases("no recording, offline", None, live, {
        "source": "frames", "clockMode": "live", "mode": "offline"}, online=False)
    cases += _frame_cases("no blackboard frame yet", None, live, {"source": "frames"},
                          frames=_frames(boards=None), panels=[
        (True, None), (False, {"boards": {}, "opts.empty": WAITING_TEXT, "opts.mode": "live"})])
    cases += feed("rec", 1)
    cases += _frame_cases("before the backfill", ref, live, {**OF_FRAMES, "pos": None})
    cases += feed("backfill")
    cases += _frame_cases("nothing recorded yet", ref, live, {**OF_FRAMES, "pos": None})

    # A first segment: transitions to +500 µs, blackboard samples at +250,
    # +450 and, after the head, +600.
    a = _layout(1, [1, 2, 3])
    rec.begin_segment(a, T0, bytearray(a.size))
    rec.append([(at(100), 1, 1), (at(100), 2, 1), (at(200), 2, 2), (at(300), 3, 1),
                (at(400), 3, 3), (at(500), 1, 2)])
    rec.add_blackboard(at(250), {"Main": {"n": 1}})
    rec.add_blackboard(at(450), {"Main": {"n": 2}})
    rec.advance_head(at(500))
    rec.add_blackboard(at(600), {"Main": {"n": 3}})
    cases += feed("a segment")
    seg = rec.segments[0]
    cases += _frame_cases("live", ref, live, {
        **_of_recording(rec, live, 0), **still, "clock": live, "t": at(600), "clockMode": "live",
        "mode": "live", "viewingPast": False, "noBoards": False}, panels=[
        (True, {"boards": {"Main": {"n": 3}}, "opts.t": at(600), "opts.mode": "live",
                "opts.track.tLast": at(600), "opts.empty": NONE_TEXT})])
    cases += _frame_cases("live, a robot that can't record", ref, live,
                          {"source": "recording"}, support="unsupported")
    paused = {"mode": "paused", "seg": 0, "seq": 5}
    cases += _frame_cases("paused in the past", ref, paused, {
        **_of_recording(rec, paused, 0), **still, "clock": paused, "t": at(400),
        "clockMode": "paused", "mode": "past", "viewingPast": True, "noBoards": False}, panels=[
        (True, {"boards": seg.blackboard.at(at(400)), "opts.t": at(400),
                "opts.mode": "paused", "opts.empty": NONE_TEXT})])
    early = {"mode": "paused", "seg": 0, "seq": 3}
    cases += _frame_cases("paused before the first sample", ref, early, {
        "t": at(200), "viewingPast": True}, panels=[
        (True, {"boards": {}, "opts.t": at(200), "opts.empty": EARLY_TEXT})])
    playing = {"mode": "playing", "seg": 0, "seq": 3, "startMs": 1000}
    cases += _frame_cases("playing", ref, playing, {
        **_of_recording(rec, playing, 1000.125), "clock": playing, "evicted": False,
        "playing": True, "t": at(325), "clockMode": "playing", "mode": "past",
        "viewingPast": True}, now=1000.125,
        panels=[(False, {"boards": seg.blackboard.at(at(325)), "opts.mode": "playing"})])
    cases += _frame_cases("playing reaches the head", ref, playing, {
        **_of_recording(rec, live, 0), **still, "clock": live, "t": at(600), "clockMode": "live",
        "mode": "live", "viewingPast": False}, now=1000.5)

    # Eviction: 16 more transitions to +3700 µs and a sample at +3000, then
    # everything before +1700 µs dropped: the first chunk (to seq 8) and the
    # blackboard before it.
    rec.append([(at(700 + 200 * i), 1 + i % 3, 1 + i % 2) for i in range(16)])
    rec.add_blackboard(at(3000), {"Main": {"n": 4}})
    rec.advance_head(at(3700))
    rec.evict(at(3700))
    assert seg.start_seq == 8 and seg.blackboard.t_start == at(1700)
    cases += feed("an eviction")
    clamped = {"mode": "paused", "seg": 0, "seq": 9}     # just after the oldest kept record
    assert evicted(early, 0, rec) and not evicted(clamped, 0, rec)
    cases += _frame_cases("a pause whose moment was evicted", ref, early, {
        **_of_recording(rec, clamped, 0), "clock": clamped, "evicted": True,
        "playing": False, "t": at(1100), "clockMode": "paused", "mode": "past",
        "viewingPast": True}, panels=[
        (True, {"boards": {}, "opts.empty": DROPPED_TEXT})])
    cases += _frame_cases("then it stays", ref, clamped, {"clock": clamped, "evicted": False})

    # The robot gone: the segment ended. Live, its head stays the source
    # until klein says the robot is back but can't record.
    rec.end_segment(at(3800))
    cases += feed("the robot gone")
    kept = {"mode": "paused", "seg": 0, "seq": 20}
    head = {**_of_recording(rec, live, 0), "t": at(3700), "viewingPast": False}
    cases += _frame_cases("ended, live", ref, live, head)
    cases += _frame_cases("ended, live, the robot gone", ref, live, {**head, "mode": "offline"},
                          online=False)
    cases += _frame_cases("ended, paused, the robot gone", ref, kept, {
        "viewingPast": True, "mode": "past"}, online=False)
    cases += _frame_cases("ended, live, back unable to record", ref, live, {
        **OF_FRAMES, **still, "clock": live, "pos": head["pos"]}, support="unsupported",
        panels=[(True, {"boards": FRAMES_BOARDS, "opts.t": FRAMES_T,
                        "opts.track.tLast": FRAMES_T})])
    cases += _frame_cases("ended, paused, back unable to record", ref, kept, {
        **_of_recording(rec, kept, 0), "viewingPast": True}, support="unsupported", panels=[
        (True, {"boards": seg.blackboard.at(at(3300)), "opts.mode": "paused"})])

    # A tree swap: the new segment has no blackboard sample yet.
    b = _layout(2, [1, 2, 3, 4])
    rec.begin_segment(b, at(4000), bytearray(b.size))
    rec.append([(at(4100), 4, 1)])
    rec.advance_head(at(4100))
    cases += feed("a tree swap")
    cases += _frame_cases("a new tree, live", ref, live, {
        **_of_recording(rec, live, 0), "t": at(4100), "viewingPast": False}, panels=[
        (True, None), (False, {"boards": {}, "opts.empty": WAITING_TEXT, "opts.mode": "live"})])

    # An opened file without a .bb.jsonl sidecar, whose root fails at its end.
    opened, sent_file = Recording(), []
    c = _layout(3, [1, 2])
    opened.begin_segment(c, T0, bytearray(c.size))
    opened.append([(at(10), 1, 1), (at(20), 2, 1), (at(30), 2, 3), (at(30), 1, 3)])
    opened.advance_head(at(30))
    opened.end_segment(at(30))
    Streamer(opened, lambda clients, f: sent_file.append(f), source="file",
             name="alone.btlog").subscribe("file")
    cases += store_cases("opened", sent_file)
    file_ref, end = {"$ref": "opened_rec"}, {"mode": "paused", "seg": 0, "seq": 2}
    failed = {"mode": "paused", "seg": 0, "seq": 4}
    assert _of_recording(opened, failed, 0)["failAt"] == 0
    for name, clock, past in (("a file without a sidecar, at its end", live, False),
                              ("a file without a sidecar, paused", end, True),
                              ("a file without a sidecar, paused on its failure", failed, True)):
        cases += _frame_cases(name, file_ref, clock, {
            **_of_recording(opened, clock, 0), "viewingPast": past, "noBoards": True,
            "mode": "file"}, support="file", online=False, panels=[(True, {"boards": {}, "opts.empty": FILE_TEXT,
                                            "opts.mode": "paused" if past else "live"})])
    return cases


# The canvas (view.js): which edges the running path lights, how wide a card
# is for its name, and which cards a new tree opens folded. All by hand from
# docs/ui-rules.md (§3, "Node", "Fold toggle", "Edge") and docs/architecture.md,
# "Folds".
#
#   1 Sequence ─┬─ 2 Fallback ─┬─ 3
#               │              └─ 4
#               └─ 5 Parallel ─┬─ 6
#                              └─ 7 SubTree ── 8 SubTree ── 9
CANVAS_TREE = _node(1, "Sequence", [
    _node(2, "Fallback", [_node(3, "a"), _node(4, "b")]),
    _node(5, "Parallel", [_node(6, "c"),
                          _node(7, "Outer", [_node(8, "Inner", [_node(9, "d")], subtree=True)],
                                subtree=True)])])
RUN, OK = {"status": "RUNNING", "from": None}, {"status": "SUCCESS", "from": None}


def _running_path_cases():
    """``runningPath(tree, status, folded)``: the edges into every Running
    card shown (the root has none), and the stub of every fold that hides a
    Running node; a "was Running" lights nothing."""
    run = lambda *uids: {u: RUN for u in uids}        # noqa: E731
    table = [
        ("nothing runs", {}, [], [], []),
        ("only the root runs: it has no edge", run(1), [], [], []),
        ("one leaf", run(1, 2, 3), [], ["n2", "n3"], []),
        ("two branches of a Parallel", run(1, 5, 6, 7, 8, 9), [],
         ["n5", "n6", "n7", "n8", "n9"], []),
        ("a Running node in a fold lights its stub", run(1, 5, 7, 8, 9), ["n7"],
         ["n5", "n7"], ["n7"]),
        ("a fold in a fold: the outer one shows", run(1, 5, 7, 8, 9), ["n8", "n5"],
         ["n5"], ["n5"]),
        ("a fold hiding only finished nodes stays dark", {**run(1, 5), 6: OK}, ["n5"],
         ["n5"], []),
        ("was Running is not lit", {**run(1, 2), 3: {"status": "IDLE", "from": "RUNNING"}},
         [], ["n2"], []),
        ("a fold hiding a was Running: its edge in lit, its stub dark",
         {**run(1, 2), 3: {"status": "IDLE", "from": "RUNNING"}}, ["n2"], ["n2"], []),
    ]
    return [{"name": f"runningPath: {what}", "call": "KleinView.runningPath",
             "args": [CANVAS_TREE, status, folded], "expect": {"edges": edges, "stubs": stubs}}
            for what, status, folded, edges, stubs in table]


def _card_geometry_cases():
    """``cardGeometry``: a card is its cap, glyph and name wide (48 px before
    the name, 10 after), at most 220; a longer name ends in "…" where it
    fits. Measured here at 10 px a character (tests/js/measure.js)."""
    table = [
        ("a short name", "fetch", {"width": 108, "label": "fetch", "truncated": False}),
        ("sixteen characters just fit", "x" * 16,
         {"width": 218, "label": "x" * 16, "truncated": False}),
        ("seventeen end in an ellipsis", "y" * 17,
         {"width": 218, "label": "y" * 15 + "…", "truncated": True}),
        ("a long name keeps what fits", "RetryUntilSuccessfulPickLock",
         {"width": 218, "label": "RetryUntilSucce…", "truncated": True}),
        ("a fraction rounds up", "ab", {"width": 79, "label": "ab", "truncated": False}, 10.25),
    ]
    return [{"name": f"cardGeometry: {what}", "call": "Measure.cardGeometry",
             "args": [name, advance[0] if advance else 10], "expect": want}
            for what, name, want, *advance in table]


def _default_fold_cases():
    """``defaultFolds(tree, fit, orientation)``: a tree whose fit keeps names
    readable (11 px of 14: fit ≥ 11/14) opens unfolded; otherwise its SubTree
    cards fold, nested ones too, or in the horizontal layout only the
    innermost (no SubTree below it)."""
    side = _node(10, "Side", [_node(11, "e")], subtree=True)
    tree = {**CANVAS_TREE, "children": [*CANVAS_TREE["children"], side]}
    table = [
        ("fits at 1:1", 1, "vertical", []),
        ("readable exactly at 11/14", 11 / 14, "vertical", []),
        ("too small: every SubTree folds", 0.78, "vertical", ["n7", "n8", "n10"]),
        ("horizontal: only the innermost", 0.5, "horizontal", ["n8", "n10"]),
    ]
    return [{"name": f"defaultFolds: {what}", "call": "KleinView.defaultFolds",
             "args": [tree, fit, orientation], "expect": want}
            for what, fit, orientation, want in table]


def _fold_pill_cases():
    """What a fold's pill says (``foldCount``, docs/ui-rules.md §9.5: no
    separator below 10 000, then 12.3k) and the horizontal layout's columns
    (``columnLefts``): 48 px apart, wider only where a folded card's pill
    (8 px of stub, the pill, 4 px clear) would reach the next column."""
    counts = [(6, "+6"), (999, "+999"), (9999, "+9999"), (10_000, "+10.0k"),
              (12_345, "+12.3k"), (123_456, "+123.5k"), (999_950, "+1.0M")]
    card = lambda depth, width, pill=0: {"depth": depth, "width": width, "pill": pill}  # noqa: E731
    table = [
        ("one column", [card(0, 100)], [0]),
        ("each column as wide as its widest card, 48 apart",
         [card(0, 100), card(1, 80), card(1, 120), card(2, 60)], [0, 148, 316]),
        ("a pill that fits leaves the gap", [card(0, 100, 36), card(1, 80)], [0, 148]),
        ("a +999 pill on the widest card widens its gap", [card(0, 100, 41), card(1, 80)],
         [0, 153]),
        ("a pill beside a narrower card fits in the column's own room",
         [card(1, 60, 60), card(1, 100), card(0, 90), card(2, 50)], [0, 138, 286]),
        ("the widest reach sets the gap, the next columns move with it",
         [card(0, 70), card(1, 100, 41), card(1, 90, 60), card(2, 50), card(3, 40)],
         [0, 118, 280, 378]),
    ]
    return [{"name": f"foldCount: {n}", "call": "KleinView.foldCount", "args": [n],
             "expect": want} for n, want in counts] + [
            {"name": f"columnLefts: {what}", "call": "KleinView.columnLefts", "args": [cards],
             "expect": want} for what, cards, want in table]


def _timeline_row_cases():
    """The Timeline rows' rules, by hand: a folded row's ring (``foldWorst``,
    docs/ui-rules.md §3 "Fold toggle": Failure, Running, Success, Skipped,
    else Idle; "was X" is Idle) and a key lane's levels (``keyLevels``:
    numbers from 0 to 1, flat for anything else)."""
    st = lambda status, frm=None: {"status": status, "from": frm}    # noqa: E731
    status = {"1": st("SUCCESS"), "2": st("RUNNING"), "3": st("FAILURE"), "4": st("IDLE", "FAILURE"),
              "5": st("SKIPPED"), "6": st("IDLE")}
    worst = [([1, 2, 3], "FAILURE"), ([1, 2], "RUNNING"), ([5, 1], "SUCCESS"), ([5], "SKIPPED"),
             ([4, 6], "IDLE"), ([], "IDLE"), ([9], "IDLE")]
    levels = [([0, 5, 10], [0, 0.5, 1]), ([3, None, 3], [0.5, None, 0.5]), ([None], None),
              ([1, "a"], None), ([True, False], None), ([2.5, -2.5], [1, 0]), ([], None)]
    return ([{"name": f"foldWorst {uids}", "call": "KleinView.foldWorst", "args": [uids, status],
              "expect": want} for uids, want in worst]
            + [{"name": f"keyLevels {values}", "call": "KleinView.keyLevels", "args": [values],
                "expect": want} for values, want in levels])


def _folds_to_ran_cases():
    """``foldsToRan(tree, ran)`` (V): the containers to fold so that the
    nodes that ran and their ancestors are open and every other container
    is folded, nested ones too."""
    table = [
        ("nothing ran: every container folds", [], ["n1", "n2", "n5", "n7", "n8"]),
        ("a leaf deep in two subtrees opens its ancestors", [9], ["n2"]),
        ("only the root ran", [1], ["n2", "n5", "n7", "n8"]),
        ("a container that ran stays open, its children folded", [1, 5], ["n2", "n7", "n8"]),
        ("a leaf of the Fallback", [1, 2, 3], ["n5", "n7", "n8"]),
        ("a uid not in the tree changes nothing", [99], ["n1", "n2", "n5", "n7", "n8"]),
    ]
    return [{"name": f"foldsToRan: {what}", "call": "KleinView.foldsToRan",
             "args": [CANVAS_TREE, ran], "expect": want} for what, ran, want in table]


def _matches_below_cases():
    """``matchesBelow(tree, uids)`` (a search on the canvas): every node with
    a match strictly below it, however deep; a match on a node itself
    doesn't count for it."""
    table = [
        ("no match", [], []),
        ("a leaf: its parent and the root", [3], ["n1", "n2"]),
        ("deep in two subtrees: every ancestor", [9], ["n1", "n5", "n7", "n8"]),
        ("the root itself: nothing above it", [1], []),
        ("a container and a leaf below it", [7, 9], ["n1", "n5", "n7", "n8"]),
        ("a uid not in the tree", [99], []),
    ]
    return [{"name": f"matchesBelow: {what}", "call": "KleinView.matchesBelow",
             "args": [CANVAS_TREE, uids], "expect": want} for what, uids, want in table]


def _fold_summary_cases():
    """``foldSummary(node, status)``: a folded card's ring, whether a Running
    node is inside, and its tooltip (how many it hides, the running
    frontier, the failed ones by name in tree order, four at most each)."""
    fail = {"status": "FAILURE", "from": None}
    run = lambda *uids: {u: RUN for u in uids}        # noqa: E731
    parallel, fallback, root = CANVAS_TREE["children"][1], CANVAS_TREE["children"][0], CANVAS_TREE
    table = [
        ("nothing shown yet", parallel, {}, "IDLE", False, "+4 hidden"),
        ("the running frontier, deep in two subtrees", parallel, run(5, 7, 8, 9), "RUNNING", True,
         "+4 hidden · running: d"),
        ("two failed", fallback, {3: fail, 4: fail}, "FAILURE", False, "+2 hidden · failed: a, b"),
        ("more than four failed", root, {u: fail for u in (2, 3, 4, 6, 9)}, "FAILURE", False,
         "+8 hidden · failed: Fallback, a, b, c +1 more"),
        ("was Failure counts as Idle", fallback, {3: {"status": "IDLE", "from": "FAILURE"}}, "IDLE",
         False, "+2 hidden"),
    ]
    return [{"name": f"foldSummary: {what}", "call": "KleinView.foldSummary", "args": [node, status],
             "expect": {"worst": worst, "running": running, "title": title}}
            for what, node, status, worst, running, title in table]


def _failure_step_cases():
    """``failureAt(fails, pos)``, the failure the cursor is on (the strips'
    current pin), and ``failureStep(fails, pos, dir)``, the one Shift+← (-1) or
    Shift+→ (1) goes to: in (segment, seq) order; live, every failure lies
    before the cursor."""
    fails = [{"segId": 0, "seq": 5, "t": 50, "uid": 3}, {"segId": 0, "seq": 9, "t": 90, "uid": 4},
             {"segId": 2, "seq": 3, "t": 300, "uid": 3}]
    live, at = {"seg": 2, "seq": 3, "live": True}, lambda seg, seq: {"seg": seg, "seq": seq,
                                                                    "live": False}
    table = [
        ("live, at the newest failure's record: on none, all before", fails, live, -1, 2, None),
        ("on a failure", fails, at(0, 5), 0, None, 1),
        ("between two", fails, at(0, 7), -1, 0, 1),
        ("in a segment without any", fails, at(1, 100), -1, 1, 2),
        ("after the last", fails, at(2, 10), -1, 2, None),
        ("no failures", [], at(0, 5), -1, None, None),
    ]
    out = []
    for what, fs, pos, here, prev, nxt in table:
        out.append({"name": f"failureAt: {what}", "call": "KleinView.failureAt", "args": [fs, pos],
                    "expect": here})
        for d, want in ((-1, prev), (1, nxt)):
            out.append({"name": f"failureStep {d}: {what}", "call": "KleinView.failureStep",
                        "args": [fs, pos, d], "expect": None if want is None else fs[want]})
    return out


def _shortfall_cases():
    """``shortfall(a, b, lo, hi)``: the least move that puts the span [a, b]
    in [lo, hi] (docs/ui-rules.md §5: the camera moves only if the card is
    off-screen, only as far as that takes), or centres a span too big."""
    table = [
        ("inside: no move", (20, 40, 0, 100), 0),
        ("touching both edges: no move", (0, 100, 0, 100), 0),
        ("past the low edge: moved up to it", (-30, -10, 0, 100), 30),
        ("past the high edge: moved back to it", (90, 120, 0, 100), -20),
        ("partly past the low edge", (-5, 15, 0, 100), 5),
        ("too big: centred", (-50, 150, 0, 60), -20),
        ("too big by a pixel: centred", (10, 111, 0, 100), -10.5),
    ]
    return [{"name": f"shortfall: {what}", "call": "KleinView.shortfall", "args": list(args),
             "expect": want} for what, args, want in table]


def canvas_vectors():
    """The canvas's rules (``runningPath``, ``cardGeometry``,
    ``defaultFolds``, ``foldCount``, ``columnLefts``, the camera's
    ``shortfall``, the search's ``matchesBelow``, a fold's ``foldSummary``, the cursor flag's ``flagPlace``),
    the Timeline rows' (``foldWorst``, ``keyLevels``) and the Timeline view's splitters
    (``splitSize``), each as a hand-written table."""
    return {"modules": {"KleinView": str(STATIC / "view.js"),
                        "Measure": str(Path(__file__).parent / "js" / "measure.js")},
            "cases": _running_path_cases() + _card_geometry_cases() + _default_fold_cases()
            + _fold_pill_cases() + _shortfall_cases() + _folds_to_ran_cases()
            + _matches_below_cases() + _fold_summary_cases() + _failure_step_cases()
            + _timeline_row_cases() + _flag_cases() + _split_cases()}


def _split_cases():
    """``splitSize``: the Log at least 320 px wide, leaving the map pane 460
    (the inspector's 300 and 160 of map); the top at least 120 px high,
    leaving the Timeline 160; the minimum wins where both can't hold."""
    table = [("side: as asked", ("side", 600.4, 1240), 600), ("side: below its minimum", ("side", 100, 1240), 320),
             ("side: past the map pane's minimum", ("side", 1000, 1240), 780),
             ("side: half of 1240", ("side", 620, 1240), 620),
             ("side: too narrow for both: the Log's minimum", ("side", 500, 700), 320),
             ("top: as asked", ("top", 272, 679), 272), ("top: below its minimum", ("top", 10, 679), 120),
             ("top: past the Timeline's minimum", ("top", 600, 679), 519),
             ("top: too short for both: the top's minimum", ("top", 200, 250), 120)]
    return [{"name": f"splitSize: {what}", "call": "KleinView.splitSize", "args": list(args), "expect": want}
            for what, args, want in table]


def _flag_cases():
    """``flagPlace``: the cursor flag (60 px wide on a 500 px row) from
    ``flag_place`` (tests/harness/model.py): right of the cursor, flipped
    near the right end, never past either end."""
    table = [("mid-row: right of the cursor", 200), ("at the left end", 0),
             ("1 px in", 1), ("just fits", 441), ("one more px: flipped", 442),
             ("at the right end: flipped", 500), ("past it: held inside", 520)]
    cases = [{"name": f"flagPlace: {what}", "call": "KleinView.flagPlace", "args": [x, 60, 500],
              "expect": dict(zip(("left", "side"), flag_place(x, 60, 500)))} for what, x in table]
    cases.append({"name": "flagPlace: wider than its row: at the left end", "call": "KleinView.flagPlace",
                  "args": [10, 60, 40], "expect": dict(zip(("left", "side"), flag_place(10, 60, 40)))})
    return cases


# The selection (selection.js), the inspector's ports (view.js) and facts
# (facts.js), by hand from docs/ui-rules.md §4 ("Double-click") and §5, and
# §3's inspector.
def _selection_cases():
    """The one selection: a click selects and remembers what it replaced, so
    the double-click it starts can put that back; any other selecting
    forgets it; clearing says whether there was anything to clear; a
    selection deferred to the next tree is taken once."""
    node = lambda uid: {"kind": "node", "uid": uid}          # noqa: E731
    key = {"kind": "key", "board": "MainTree", "key": "goal"}
    steps = [
        ("nothing at first", "get", [], None),
        ("nothing to clear", "clear", [], False),
        ("a click selects", "click", [node(4)], True),
        ("selected", "get", [], node(4)),
        ("a click on another", "click", [node(7)], True),
        ("its double-click puts the first back", "restore", [], True),
        ("the first is selected again", "get", [], node(4)),
        ("a second restore has nothing to put back", "restore", [], False),
        ("a click on the selected card changes nothing", "click", [node(4)], False),
        ("its double-click keeps it", "restore", [], False),
        ("still selected", "get", [], node(4)),
        ("a click from nothing", "clear", [], True),
        ("a click from nothing selects", "click", [node(9)], True),
        ("its double-click restores nothing selected", "restore", [], True),
        ("nothing selected", "get", [], None),
        ("a key", "select", [key], True),
        ("the same key again", "select", [dict(key)], False),
        ("a click after a key", "click", [node(4)], True),
        ("selecting otherwise forgets the click", "select", [node(5)], True),
        ("so a restore has nothing to put back", "restore", [], False),
        ("clear", "clear", [], True),
        ("cleared", "get", [], None),
        ("nothing deferred", "takeDeferred", [], None),
        ("a node for the next tree", "defer", [node(6)], "returns nothing"),
        ("is not selected yet", "get", [], None),
        ("taken once", "takeDeferred", [], node(6)),
        ("then forgotten", "takeDeferred", [], None),
    ]
    cases = [{"name": "selection: a store", "call": "KleinSelection.create", "save": "sel"}]
    cases += [{"name": f"selection: {what}", "call": f"$sel.{method}", "args": args,
               **({"save": "nothing"} if want == "returns nothing" else {"expect": want})}
              for what, method, args, want in steps]
    same = [("one node", node(3), node(3), True), ("two nodes", node(3), node(4), False),
            ("a node and a key", node(3), key, False), ("one key", key, dict(key), True),
            ("nothing and nothing", None, None, True), ("nothing and a node", None, node(3), False)]
    return cases + [{"name": f"selection: same, {what}", "call": "KleinSelection.same",
                     "args": [a, b], "expect": want} for what, a, b, want in same]


def _port_value_cases():
    """``portValues(node, boards)``: each port as written, the entry a
    ``{key}`` pointer (or ``{=}``) reaches by the node's binding for that
    port (so a key remapped to another board reads that board), and its
    value in ``boards`` when set. A literal, or a script naming keys, reaches
    no one entry."""
    def port(name, text, ref=None, value=None, has=False):
        return {"port": name, "text": text, "ref": ref, "has": has, "value": value}

    def bound(name, board, key, dir="in"):
        return {"port": name, "dir": dir, "board": board, "key": key, "at": [[0, 1]]}

    goal = {"board": "MainTree", "key": "goal"}
    item = {"board": "MainTree", "key": "target_item"}
    boards = {"MainTree": {"goal": {"x": 1}, "target_item": "mug", "pos": None},
              "FetchItem::4": {"other": 1}}
    table = [
        ("a literal", {"speed": "0.35"}, [], boards, [port("speed", "0.35")]),
        ("a pointer resolved", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")], boards,
         [port("goal", "{goal}", goal, {"x": 1}, True)]),
        ("spaces round a pointer", {"goal": " {goal} "}, [bound("goal", "MainTree", "goal")],
         boards, [port("goal", " {goal} ", goal, {"x": 1}, True)]),
        ("a key not set", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")],
         {"MainTree": {}}, [port("goal", "{goal}", goal)]),
        ("no blackboard at all", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")], None,
         [port("goal", "{goal}", goal)]),
        ("a key remapped to another board", {"object": "{item}"},
         [bound("object", "MainTree", "target_item")], boards,
         [port("object", "{item}", item, "mug", True)]),
        ("{=} names the port's own key, set to null", {"pos": "{=}"},
         [bound("pos", "MainTree", "pos", "out")], boards,
         [port("pos", "{=}", {"board": "MainTree", "key": "pos"}, None, True)]),
        ("a bare = names the port's own key too", {"pos": "="},
         [bound("pos", "MainTree", "pos", "out")], boards,
         [port("pos", "=", {"board": "MainTree", "key": "pos"}, None, True)]),
        ("a script reaches no one entry", {"_onSuccess": "held:=true"},
         [bound("_onSuccess", "MainTree", "held", "out")], boards,
         [port("_onSuccess", "held:=true")]),
        ("in the order written", {"goal": "{goal}", "speed": "0.35"},
         [bound("goal", "MainTree", "goal")], boards,
         [port("goal", "{goal}", goal, {"x": 1}, True), port("speed", "0.35")]),
        ("no ports", {}, [], boards, []),
    ]
    return [{"name": f"portValues: {what}", "call": "KleinView.portValues",
             "args": [{"ports": ports, "bindings": bindings}, b], "expect": want}
            for what, ports, bindings, b, want in table]


def _facts_cases():
    """The inspector's facts line by hand (docs/ui-rules.md §3, "Inspector"):
    ``nodeFacts(recent, ivs, t, origin)`` for each lead (running, since
    before the kept start, an outcome after a run or in one tick, idle after
    a run, a halt, a one-tick outcome, an outcome before the kept start,
    never run; a minute-long run; times from the session's start) and the
    ✓ / ✕ counts over the whole window, past t too (the first interval's
    status is no change; none without intervals);
    ``keyFacts(tChange, count, origin)``; and ``keyKind(values)``, the
    value strip's kind."""
    S = 1_000_000

    def ch(t0, status):
        return {"t0": t0, "status": status}

    start = lambda status: ch(None, status)            # noqa: E731
    leads = [
        ("running", [start(0), ch(S, 1)], 3.3 * S, 0, "Running 2.3 s"),
        ("running since before the kept start", [start(1)], 5 * S, 0, "Running"),
        ("running a minute and more", [start(0), ch(S, 1)], 126 * S, 0, "Running 2:05"),
        ("failure after its run", [start(0), ch(S, 1), ch(1.4 * S, 3)], 2 * S, 0,
         "Failure after 400 ms"),
        ("success in one tick", [start(0), ch(2 * S, 2)], 3 * S, 0, "Success"),
        ("an outcome whose run began before the kept start", [start(1), ch(2 * S, 2)], 3 * S, 0,
         "Success"),
        ("idle after a success", [ch(S, 1), ch(2.1 * S, 2), ch(3 * S, 12)], 10 * S, 0,
         "Last run 1.1 s \u00b7 at 0:02.1"),
        ("idle after a halt", [start(0), ch(S, 1), ch(1.5 * S, 11)], 4 * S, 0,
         "Last run 500 ms \u00b7 at 0:01.5"),
        ("idle after a one-tick success", [ch(S, 13), ch(2 * S, 2), ch(2.5 * S, 12)], 4 * S, 0,
         "Last run at 0:02.0"),
        ("idle after a skip in one tick", [start(0), ch(2 * S, 4), ch(2.5 * S, 14)], 4 * S, 0,
         "Last run at 0:02.0"),
        ("idle, the outcome before the kept start", [start(2), ch(3 * S, 12)], 4 * S, 0,
         "Was Success"),
        ("never run", [start(0)], 4 * S, 0, "Not run"),
        ("times from the session's start", [start(0), ch(T0 + 140 * S, 1), ch(T0 + 141 * S, 2),
                                           ch(T0 + 142 * S, 12)], T0 + 150 * S, T0,
         "Last run 1.0 s \u00b7 at 2:21.0"),
    ]
    cases = [{"name": f"nodeFacts: {what}", "call": "KleinFacts.nodeFacts",
              "args": [recent, [], t, origin], "expect": {"lead": want, "ok": 0, "bad": 0}}
             for what, recent, t, origin, want in leads]
    ivs = [{"t0": 0, "t1": S, "status": 2}, {"t0": S, "t1": 2 * S, "status": 2},
           {"t0": 2 * S, "t1": 3 * S, "status": 1}, {"t0": 3 * S, "t1": 4 * S, "status": 3},
           {"t0": 4 * S, "t1": 5 * S, "status": 13}, {"t0": 5 * S, "t1": 6 * S, "status": 2}]
    cases += [{"name": "nodeFacts: counts over the whole window, past t too", "call": "KleinFacts.nodeFacts",
               "args": [[start(13)], [ivs[:4], ivs[4:]], 4.5 * S, 0],
               "expect": {"lead": "Was Failure", "ok": 2, "bad": 1}},
              {"name": "nodeFacts: no counts without intervals", "call": "KleinFacts.nodeFacts",
               "args": [[start(0)], None, 4.5 * S, 0], "expect": {"lead": "Not run", "ok": None, "bad": None}}]
    keys = [("never changed", None, 0, 0, {"lead": "Unchanged", "count": ""}),
            ("changed, counted", 140 * S, 23, 0, {"lead": "Changed at 2:20.0", "count": "23 changes"}),
            ("one change, from the session's start", T0 + 5 * S, 1, T0,
             {"lead": "Changed at 0:05.0", "count": "1 change"}),
            ("many", 0, 12_345, 0, {"lead": "Changed at 0:00.0", "count": "12.3k changes"})]
    cases += [{"name": f"keyFacts: {what}", "call": "KleinFacts.keyFacts", "args": [t, n, origin],
               "expect": want} for what, t, n, origin, want in keys]
    kinds = [("numbers, one unset", [1, 2.5, None], "number"), ("strings", ["a", "b"], "enum"),
             ("booleans", [True, False], "enum"), ("numbers and a string", [1, "b"], "enum"),
             ("a struct", [{"x": 1}, None], "object"), ("an array", [[1, 2]], "object"),
             ("all unset", [None], "enum")]
    return cases + [{"name": f"keyKind: {what}", "call": "KleinFacts.keyKind", "args": [values],
                     "expect": want} for what, values, want in kinds]


def _node_activity_cases():
    """``nodeActivity(rec, pos, uid, t0, t1, maxRecords)``'s facts on
    ``build_named`` (eviction, a restart, a swap, duplicate timestamps), for
    every uid at every other cursor seq of every segment, with a window
    ending past the cursor: as the harness Model's ``node_facts``, the
    segments of one tree joined. Too many records in the window: no
    counts."""
    rec, frames = build_named()
    model = Model(dump(rec))
    cases = store_cases("facts", frames)
    for s in rec.segments:
        seg, _records = model.segments[s.id]
        for seq in range(seg["start_seq"], seg["head_seq"] + 1, 2):
            t = time_at_seq(s, seq) + 1
            t0, t1 = t - 3000, t + 500
            pos = {"seg": s.id, "seq": seq, "t": t, "live": False}
            for uid in s.layout.uids:
                name = f"facts s{s.id} seq {seq} uid {uid}"
                cases += [{"name": name, "call": "KleinFacts.nodeActivity",
                           "args": [{"$ref": "facts_rec"}, pos, uid, t0, t1, 100_000], "save": "act"},
                          {"name": f"{name}: facts", "get": "$act.facts",
                           "expect": model.node_facts(s.id, uid, seq, t, t0, t1)}]
    s = rec.segments[-1]
    pos = {"seg": s.id, "seq": s.head_seq, "t": rec.head, "live": False}
    cases += [{"name": "facts: too many records", "call": "KleinFacts.nodeActivity",
               "args": [{"$ref": "facts_rec"}, pos, s.layout.uids[0], rec.head - 3000, rec.head, 0],
               "save": "act"},
              {"name": "facts: too many records: no counts", "get": "$act.facts.ok", "expect": None}]
    return cases


def inspector_vectors():
    """The selection, the inspector's ports and facts, each a hand table;
    a node's facts on a recording, against the harness Model."""
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        activity = _node_activity_cases()
    return {"modules": {"KleinSelection": str(STATIC / "selection.js"),
                        "KleinRecording": str(STATIC / "recording.js"),
                        "KleinView": str(STATIC / "view.js"),
                        "KleinFacts": str(STATIC / "facts.js")},
            "cases": _selection_cases() + _port_value_cases() + _facts_cases() + activity}


def frame_vectors():
    """The view's frame and the blackboard panel's input (``KleinView.frame``
    and ``panel``), case by case: which source shows, the clock rewritten,
    the flags and the panel's words by hand from docs/architecture.md,
    "Rendering"; the position, state and boards from the Python model."""
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        cases = _frame_scenario()
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinView": str(STATIC / "view.js")},
            "cases": cases}


def vectors():
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        rec, live, late = build()
        cases = (_store_cases("live", live, rec) + _store_cases("late", late, rec)
                 + _cursor_cases("live", rec) + _cursor_cases("late", rec)
                 + _tree_run_cases("live", rec) + _tree_run_cases("late", rec)
                 + _visited_scenario() + _node_change_cases()
                 + _failure_and_ran_cases("named", build_named()[0]) + _failure_scenario()
                 + _barista_failure_cases()
                 + _count_cases("live", rec) + _count_cases("late", rec)
                 + _window_cases("live", rec) + _growing_cases() + _file_window_cases()
                 + _span_cases() + _strip_cases())
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinCursor": str(STATIC / "cursor.js"),
                        "KleinWindow": str(STATIC / "window.js")},
            "cases": cases}


def render():
    return json.dumps(vectors(), separators=(",", ":"), sort_keys=True) + "\n"


if __name__ == "__main__":
    import sys
    Path(sys.argv[1]).write_text(render())
    print(f"wrote {sys.argv[1]} ({len(vectors()['cases'])} cases)")
