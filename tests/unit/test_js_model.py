"""The browser-side models, run under gjs against JSON vectors.

First the runner itself: that it *fails* — with a non-zero exit — on wrong
expectations (Maps, Sets and ArrayBuffers included), unknown functions and
cases with nothing to check. Then each DOM-free module against the vectors
``tests/make_vectors/`` builds from the Python model, the harness model or a
table by hand, one subtest per builder. Everything skips when gjs is missing.
"""
import unittest
from pathlib import Path

from tests.make_vectors import (blackboard, canvas, focus, frames, inspector, keys, replay, rows,
                                scenarios, search, stream, timeline, views, words)
from tests.harness.js import assert_vectors_pass, run_js_vectors

JS_DIR = Path(__file__).resolve().parents[1] / "js"


class JsRunnerSelfTest(unittest.TestCase):
    def test_known_bad_vectors_fail(self):
        code, out = run_js_vectors(JS_DIR / "selftest_bad_vectors.json")
        self.assertEqual(code, 1, out)
        self.assertIn("# 2/9 passed", out)
        self.assertIn('expected {"3":0}', out)          # wrong value
        self.assertIn("is not a function", out)          # unknown function
        self.assertIn('expected {}\n     got [[11,1]]', out)   # a Map is not {}
        self.assertIn('expected [4]\n     got [11]', out)       # a Set is its values
        self.assertIn('got {"$bytes":[1,2]}', out)      # an ArrayBuffer is its bytes
        self.assertIn('no "expect"', out)                 # a case that checks nothing
        self.assertIn('not the same object as "a"', out)  # equal, but not the object


def _replay_check(test, data):
    test.assertGreater(len(data["cases"]), 1000)


def _blackboard_check(test, data):
    got = {c["name"]: c["expect"] for c in data["cases"]
           if "bbChange" in c["name"] or "keyChange" in c["name"]}
    marks = [c["expect"] for c in data["cases"] if ": rowMarks " in c["name"]]
    # The sweeps hold marks, streaming keys and restarted fades.
    for field in ("marked", "streaming"):
        test.assertTrue(any(m[field] for m in marks), field)
    test.assertTrue(any(m["fade"] == "restart" for m in marks), "restart")
    # The first sample (not a change), the 3 s edge exactly and just
    # inside, and live t.
    test.assertEqual(got["bb: bbChange Main/phase at +0.0"]["tChange"], None)
    test.assertEqual(got["bb: bbChange Main/n at +4.5"]["recent"], 4)
    test.assertEqual(got["bb: bbChange Main/n at +4.499999"]["recent"], 5)
    test.assertEqual(got["bb: bbChange Main/phase at +6.0"],
                     {"tChange": scenarios.T0 + 6_000_000, "recent": 1})
    # [ and ] for a key: the first sample is no change to step to, a
    # change exactly at t is neither before nor after it, and a
    # removal is a change.
    T0, SEC = scenarios.T0, blackboard.SEC
    test.assertEqual(got["bb: keyChange Main/phase at +1.0 -1"], None)
    test.assertEqual(got["bb: keyChange Main/phase at +1.0 +1"], T0 + 6 * SEC)
    test.assertEqual(got["bb: keyChange Main/phase at +1.000001 -1"], T0 + SEC)
    test.assertEqual(got["bb: keyChange Main/k at +4.0 +1"], T0 + int(4.5 * SEC))
    # Status frames through addBoards: after a 2.5 s gap, one change.
    test.assertEqual(got["frames: bbChange Main/phase at +9.5"],
                     {"tChange": scenarios.T0 + 9_500_000, "recent": 1})


def _frames_check(test, data):
    got = {c["name"]: c["expect"] for c in data["cases"] if "expect" in c}
    # The cases cover each source and each word the panel has.
    test.assertEqual({got[k] for k in got if k.endswith(": source")}, {"recording", "frames"})
    test.assertEqual({got[k] for k in got if k.endswith(": opts.empty")},
                     {frames.NONE_TEXT, frames.EARLY_TEXT, frames.DROPPED_TEXT, frames.FILE_TEXT,
                      frames.WAITING_TEXT})


# (what the module does, its vectors, a check that the scenario holds what
# it should), one gjs run each.
TABLE = [
    ("the browser model answers as the Python model", replay.vectors, _replay_check),
    ("bbChange, key steps and row marks answer as the harness model",
     blackboard.bb_change_vectors, _blackboard_check),
    ("a press names the action the rules bind", keys.key_vectors, None),
    ("search ranks fuzzy matches and filters names", search.search_vectors, None),
    ("times, lengths and counts read as the rules write them", words.format_vectors, None),
    ("the kept history, the strips' and the recorder's tooltips", words.words_vectors, None),
    ("a stream file reads back as written, its frames fall due in time", stream.stream_vectors, None),
    ("the running path, card widths and first folds follow the rules", canvas.canvas_vectors, None),
    ("folds, V and reveal change the shape, undo restores it exactly", focus.focus_vectors, None),
    ("a saved view names nodes by path, shows the next tree as far as it can",
     views.views_vectors, None),
    ("a click selects, ports show their entries, facts their runs",
     inspector.inspector_vectors, None),
    ("a frame shows the source the rules pick", frames.frame_vectors, _frames_check),
    ("the Log's rows equal the Python records", rows.log_rows_vectors, None),
    ("the Timeline's helpers equal the Python references", timeline.timeline_vectors, None),
    ("run numbers count the evicted runs", timeline.run_number_vectors, None),
    ("the Timeline's lanes and strips, shapes by hand", timeline.lane_shape_vectors, None),
]


class ModelVectorsTest(unittest.TestCase):
    def test_each_dom_free_module_answers_as_its_reference(self):
        for what, build, check in TABLE:
            with self.subTest(what):
                data = build()
                if check:
                    check(self, data)
                assert_vectors_pass(self, data)


if __name__ == "__main__":
    unittest.main()
