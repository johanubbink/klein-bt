"""The blackboard's changes and each row's marks (``bbChange``, ``keyChange``,
``KleinView.rowMarks``), expected from the reference Model, not from klein.
"""
from klein.recording import BlackboardTrack, Recording
from klein.streaming import Streamer
from tests.make_vectors.reference import BB_RECENT, BB_STREAMING, Model
from tests.make_vectors.scenarios import STATIC, T0, _layout
from tests.make_vectors.store import store_cases


# --------------------------------------------------------------------------- #
# bbChange, expected from the reference Model (not from klein)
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
    reference Model of its blackboard (the /debug/state entry)."""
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
    from the reference Model of the same samples in a Python track."""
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
