"""The store and the cursor (``recording.js``, ``cursor.js``): frames fed into a
``KleinRecording.createStore()``, and what the Python model answers.

Functions the Python model has (``state_at_seq``, ``seq_at_time``,
``iter_records``, ``BlackboardTrack.at``) give their own expectations; the
rest (``intervals``, ``time_at_seq``, the cursor) are written out here in
Python on their own, not read from the JS. ``store_cases`` feeds any frames
into a store.
"""
import base64
import json

from klein.recording import apply_transition, decode_state
from klein.streaming import head_frame
from tests.make_vectors.scenarios import T0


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
    rec.transitions_capped = True               # a head frame's sizes and caps, kept for the recorder
    cases.append({"name": f"{name}: a capped head", "call": f"${name}.ingest", "args": [_arg(head_frame(rec))],
                  "expect": True})
    rec.transitions_capped = False
    cases += [{"name": f"{name}: {field}", "get": f"${name}_rec.{field}", "expect": want}
              for field, want in (("bytes", list(rec.bytes_used())), ("capped", ["transitions"]))]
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


def _clock_cases():
    """The three clocks a cursor is made as; they take no recording."""
    return [
        {"name": "cursor: live", "call": "KleinCursor.live", "expect": {"mode": "live"}},
        {"name": "cursor: pause", "call": "KleinCursor.pause", "args": [1, 5],
         "expect": {"mode": "paused", "seg": 1, "seq": 5}},
        {"name": "cursor: play", "call": "KleinCursor.play", "args": [1, 5, 1234.5],
         "expect": {"mode": "playing", "seg": 1, "seq": 5, "startMs": 1234.5}},
    ]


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
    cases = []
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
