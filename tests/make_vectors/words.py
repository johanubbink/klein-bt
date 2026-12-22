"""The dashboard's words (``format.js``, ``words.js``): times, lengths and
counts by hand from docs/ui-rules.md §7 and §9.5, the sentences about a
recording from the reference Model.
"""
import math
from unittest import mock

from klein import recording
from klein.recording import Recording
from klein.streaming import Streamer
from tests.make_vectors.reference import (Model, change_words, fmt_abs, fmt_elapsed, fmt_log, fmt_range, fmt_span,
                                 fmt_wall, transitions)
from tests.make_vectors.scenarios import (CHUNK_SIZE, STATIC, T0, _failures, _layout, _layouts, _visited_recording,
                                          build_named)
from tests.make_vectors.store import store_cases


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
    # §7.8: the window's length in the bar, to three figures in its unit.
    "formatWindow": [(200, "200 µs"), (500_000, "500 ms"), (1_234_567, "1.23 s"), (2 * S, "2 s"),
                     (45 * S, "45 s"), (90 * S, "1.5 min"), (3600 * S, "60 min")],
    # §9.5: no thousands separator below 10 000, then 12.3k.
    "formatCount": [(0, "0"), (999, "999"), (4800, "4800"), (9999, "9999"),
                    (10_000, "10.0k"), (12_345, "12.3k"), (999_949, "999.9k"),
                    (999_950, "1.0M"), (3_500_000, "3.5M")],
    # Markup-safe text: the four characters HTML and its attributes care about.
    "escapeHtml": [('a<b> & "c"', "a&lt;b&gt; &amp; &quot;c&quot;"), ("plain 'x'", "plain 'x'"), (12, "12")],
    # A name that may wrap: escaped, then a break after each _, / and ::.
    "wrappableHtml": [("door_open<1>", "door_<wbr>open&lt;1&gt;"), ("Fetch::4/Grasp::8", "Fetch::<wbr>4/<wbr>Grasp::<wbr>8"),
                      ("a:b", "a:b"), ("CloseGripper", "CloseGripper")],
}


def format_vectors():
    """``format.js``: each word by hand; the wall clock in the local zone,
    and the Log's time as the reference words it too."""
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
    """``stripTip`` by hand:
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


def _dropped_whole():
    """``(recording, live frames, late frames)``: a restart, then eviction drops the
    first segment whole and nothing of the second; the late client joins
    after (its backfill)."""
    tree = _layout(1, [1, 2, 3])
    rec = Recording(keep_us=1_000)
    frames = {"live": [], "late": []}
    streamer = Streamer(rec, lambda clients, f: [frames[c].append(f) for c in clients])
    streamer.subscribe("live")
    rec.begin_segment(tree, T0, bytes(tree.size))
    rec.append([(T0 + 10, 2, 1), (T0 + 15, 2, 2)])
    rec.end_segment(T0 + 20)
    rec.begin_segment(tree, T0 + 20, bytes(tree.size))
    rec.append([(T0 + 30, 3, 1)])
    rec.evict(T0 + 1025)
    rec.advance_head(T0 + 1025)
    first, = rec.segments
    assert first.id == 1 and first.t_start == first.t_begin
    streamer.subscribe("late")
    return rec, frames["live"], frames["late"]


def _dropped_whole_cases():
    """A whole dropped segment is dropped history too, and the times still
    count from its begin, live and after a backfill."""
    cases = []
    rec, *streams = _dropped_whole()
    for name, frames in zip(("whole_live", "whole_late"), streams):
        ref = {"$ref": f"{name}_rec"}
        cases += [*store_cases(name, frames),
                  {"name": f"{name}: droppedNote", "call": "KleinWords.droppedNote", "args": [ref],
                   "expect": f"Transitions older than the kept {fmt_span(rec.head - rec.t_min)} were dropped"},
                  {"name": f"{name}: times from the dropped segment's begin", "get": f"${name}_rec.tOrigin",
                   "expect": T0}]
    return cases


def _seg(start_seq, head_seq, bb_start, layout="A"):
    return {"startSeq": start_seq, "headSeq": head_seq, "bb": {"tStart": bb_start}, "layoutId": layout}


def _mirror(**fields):
    return {"segments": [_seg(0, 4800, 1e6)], "head": 601e6, "tMin": 1e6, "bytes": [60000, 40000],
            "capped": [], **fields}


def _on(text, note=""):
    return {"state": "on", "text": text, "note": note}


# Why the recorder is off, as it and Save say (test_render checks the page says it).
OFF_TEXT = "Recording off (--record-buffer 0)"
UNSUPPORTED_TEXT = "Recording needs BehaviorTree.CPP ≥ 4.3.3"


def _off(text):
    return {"state": "off", "text": text, "note": ""}


# (what, mirror, support, online, recorderSummary's answer), by hand from
# docs/ui-rules.md §7.9: lengths, counts, sizes and caps; offline, off and
# an opened file.
_RECORDER = [
    ("ten minutes", _mirror(), "on", True, _on("Recording · 10:00 · 4800 transitions · 100 kB")),
    ("a slow tree keeps more", _mirror(tMin=601e6 - 14 * 60e6), "on", True,
     _on("Recording · 14:00 · 4800 transitions · 100 kB")),
    ("big, the blackboard capped: kept since the oldest run's start",
     _mirror(segments=[_seg(0, 1_000_000, 1e6), _seg(0, 2_500_000, 301e6)], bytes=[180e6, 64e6],
             capped=["blackboard"]), "on", True,
     _on("Recording · 10:00 · 3.5M transitions · 244 MB",
         "blackboard history: last 10 min (size limit)")),
    ("both capped", _mirror(capped=["transitions", "blackboard"], tMin=421e6,
                            segments=[_seg(10, 20, 541e6)]), "on", True,
     _on("Recording · 3:00 · 10 transitions · 100 kB",
         "transitions: last 3 min (size limit) · blackboard history: last 1 min (size limit)")),
    ("12 h, both capped", _mirror(segments=[_seg(0, 3_500_000, 43021e6)], head=43201e6,
                                  bytes=[180e6, 64e6], capped=["transitions", "blackboard"]), "on", True,
     _on("Recording · 12:00:00 · 3.5M transitions · 244 MB",
         "transitions: last 12 h (size limit) · blackboard history: last 3 min (size limit)")),
    ("over an hour", _mirror(head=3600e6 + 3.9e8, tMin=0), "on", True,
     _on("Recording · 1:06:30 · 4800 transitions · 100 kB")),
    ("no size", _mirror(bytes=None), "on", True, _on("Recording · 10:00 · 4800 transitions")),
    ("under 1 kB", _mirror(bytes=[300, 100]), "on", True,
     _on("Recording · 10:00 · 4800 transitions · <1 kB")),
    ("1 kB", _mirror(bytes=[400, 100]), "on", True, _on("Recording · 10:00 · 4800 transitions · 1 kB")),
    ("off", _mirror(), "off", True, _off(OFF_TEXT)),
    ("unsupported", _mirror(), "unsupported", True, _off(UNSUPPORTED_TEXT)),
    ("no mirror yet", None, None, True, _on("Recording · waiting for the robot")),
    ("nothing recorded", _mirror(segments=[], head=None, tMin=None), "on", True,
     _on("Recording · waiting for the robot")),
    ("offline", _mirror(), "on", False, {"state": "offline", "text": "Not recording · 10:00", "note": ""}),
    ("an opened file", _mirror(source="file", name="t11.btlog"), "file", False,
     {"state": "file", "text": "t11.btlog · 10:00 · 4800 transitions", "note": ""}),
]
# A restart or an outage resumes a tree run: A, A, B, A is 3 runs.
_RUNS = {"segments": [_seg(0, 5, None, x) for x in "AABA"], "head": 9e6, "tMin": 1e6,
         "bytes": [1, 1], "capped": []}
# (what, mirror, recorder state and text, saves, Save's tooltip)
_SAVE = [
    ("counts tree runs", _RUNS, "on", "", True, "Save recording · 0:08 · 3 tree runs · <1 kB"),
    ("one run, no size", _mirror(bytes=None), "on", "", True, "Save recording · 10:00 · 1 tree run"),
    ("nothing recorded", _mirror(segments=[], head=None), "on", "", True, "Nothing recorded yet"),
    ("no klein to ask", _RUNS, "on", "", False, "Save needs klein running"),
    ("off says why", _RUNS, "off", OFF_TEXT, True, OFF_TEXT),
    ("an opened file has no Save", _RUNS, "file", "t11.btlog", False, ""),
]


def _recorder_cases():
    return ([{"name": f"recorderSummary: {what}", "call": "KleinWords.recorderSummary",
              "args": [rec, support, online], "expect": want}
             for what, rec, support, online, want in _RECORDER]
            + [{"name": f"saveTitle: {what}", "call": "KleinWords.saveTitle",
                "args": [rec, state, text, saves], "expect": want}
               for what, rec, state, text, saves, want in _SAVE])


def words_vectors():
    """``words.js`` on ``build_named`` (evicted, a restart, a swap, an
    outage gap, failures) and on the ``visited`` recording (nothing
    dropped): the kept span, the dropped-history line, the eviction banner
    and the strips' tooltip, online and offline, at every tree run's tab,
    just off it and over a sweep past both ends, and a Log row's change
    words for every pair of statuses; expected by hand from the
    reference Model. Then the recorder's and Save's tooltips by hand."""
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
        model = Model(rec.debug_dump(), _layouts(rec))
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
    cases += _dropped_whole_cases() + _recorder_cases()
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinWords": str(STATIC / "words.js")}, "cases": cases}
