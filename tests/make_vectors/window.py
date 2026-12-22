"""The Timeline's window and the long strip's place (``window.js``): a table of
the window's moves, each step's window expected from its rules in "The
Timeline view".
"""
from klein.recording import Recording
from klein.streaming import Streamer
from tests.make_vectors.reference import long_strip, strip_window
from tests.make_vectors.scenarios import T0, _layout
from tests.make_vectors.store import _arg, _head_pos, store_cases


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


def _swap_window_cases():
    """Paused on a blackboard sample newer than the head (where live showed
    it), then a tree swap whose segment starts before that sample: the head's
    shown time steps back to the recording's head, but the window still ends
    at the paused moment, not a hair before it (its flag would hide), and
    stays there as the head moves on."""
    rec, frames = Recording(), []
    lay = _layout(1, [1, 2])
    rec.begin_segment(lay, T0, bytearray(lay.size))
    rec.append([(T0 + 10, 1, 1), (T0 + 900, 1, 2)])
    rec.advance_head(T0 + 1000)
    rec.add_blackboard(T0 + 1100, {"MainTree": {"n": 1}})
    Streamer(rec, lambda clients, f: frames.append(f), name="swap").subscribe("swap")
    cases = store_cases("swap", frames)
    ref, w, sample = {"$ref": "swap_rec"}, "swap_window", T0 + 1100
    paused = {"seg": 0, "seq": rec.segments[0].head_seq, "t": sample, "live": False, "mode": "paused"}
    cases.append({"name": f"{w}: a fresh one", "call": "KleinWindow.create", "save": w})
    cases += _window_call(w, f"{w}: live, it ends at the sample", "sync", [ref, _head_pos(rec)],
                          _window(sample, 30_000_000, True))
    cases += _window_call(w, f"{w}: 1 ms", "setSpan", [1000], _window(sample, 1000, True))
    cases += _window_call(w, f"{w}: paused there", "sync", [ref, paused], _window(sample, 1000, True))
    frames.clear()
    rec.begin_segment(_layout(2, [1, 2, 3]), T0 + 1050, bytearray(4))
    for when, head in (("a tree swap", None), ("the head moved on", T0 + 1400)):
        if head:
            rec.advance_head(head)
        cases += [{"name": f"swap: {when}: ingest frame {i}", "call": "$swap.ingest",
                   "args": [_arg(f)], "expect": True} for i, f in enumerate(frames)]
        frames.clear()
        cases += _window_call(w, f"{w}: after {when}, it still ends at the paused moment", "sync",
                              [ref, paused], _window(sample, 1000, True))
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
    ``long_strip`` / ``strip_window`` (``reference.py``). A recording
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
