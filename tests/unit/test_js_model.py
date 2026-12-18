"""The browser-side models, run under gjs against JSON vectors.

First the runner itself: that it *fails* — with a non-zero exit — on wrong
expectations (Maps, Sets and ArrayBuffers included), unknown functions and
cases with nothing to check. Then the dashboard's recording mirror (``recording.js``,
``cursor.js``) against the vectors ``tests/make_vectors/`` generates from the
Python model, and what one render shows (``view.js``). Everything skips when
gjs is missing.
"""
import unittest
from pathlib import Path

from tests.make_vectors import (blackboard, canvas, focus, frames, inspector, keys, replay,
                                scenarios, search, stream, views, words)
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


class ReplayVectorsTest(unittest.TestCase):
    def test_the_browser_model_answers_as_the_python_model(self):
        data = replay.vectors()
        self.assertGreater(len(data["cases"]), 1000)
        assert_vectors_pass(self, data)

    def test_bb_change_key_steps_and_row_marks_answer_as_the_harness_model(self):
        data = blackboard.bb_change_vectors()
        got = {c["name"]: c["expect"] for c in data["cases"]
               if "bbChange" in c["name"] or "keyChange" in c["name"]}
        marks = [c["expect"] for c in data["cases"] if ": rowMarks " in c["name"]]
        # The sweeps hold marks, streaming keys and restarted fades.
        for field in ("marked", "streaming"):
            self.assertTrue(any(m[field] for m in marks), field)
        self.assertTrue(any(m["fade"] == "restart" for m in marks), "restart")
        # The first sample (not a change), the 3 s edge exactly and just
        # inside, and live t.
        self.assertEqual(got["bb: bbChange Main/phase at +0.0"]["tChange"], None)
        self.assertEqual(got["bb: bbChange Main/n at +4.5"]["recent"], 4)
        self.assertEqual(got["bb: bbChange Main/n at +4.499999"]["recent"], 5)
        self.assertEqual(got["bb: bbChange Main/phase at +6.0"],
                         {"tChange": scenarios.T0 + 6_000_000, "recent": 1})
        # [ and ] for a key: the first sample is no change to step to, a
        # change exactly at t is neither before nor after it, and a
        # removal is a change.
        T0, SEC = scenarios.T0, blackboard.SEC
        self.assertEqual(got["bb: keyChange Main/phase at +1.0 -1"], None)
        self.assertEqual(got["bb: keyChange Main/phase at +1.0 +1"], T0 + 6 * SEC)
        self.assertEqual(got["bb: keyChange Main/phase at +1.000001 -1"], T0 + SEC)
        self.assertEqual(got["bb: keyChange Main/k at +4.0 +1"], T0 + int(4.5 * SEC))
        # Status frames through addBoards: after a 2.5 s gap, one change.
        self.assertEqual(got["frames: bbChange Main/phase at +9.5"],
                         {"tChange": scenarios.T0 + 9_500_000, "recent": 1})
        assert_vectors_pass(self, data)

    def test_a_press_names_the_action_the_rules_bind(self):
        assert_vectors_pass(self, keys.key_vectors())

    def test_search_ranks_fuzzy_matches_and_filters_names(self):
        assert_vectors_pass(self, search.search_vectors())

    def test_times_lengths_and_counts_read_as_the_rules_write_them(self):
        assert_vectors_pass(self, words.format_vectors())

    def test_the_kept_history_and_the_strips_tooltip_say_what_is_kept(self):
        assert_vectors_pass(self, words.words_vectors())

    def test_a_stream_file_reads_back_as_written_and_its_frames_fall_due_in_time(self):
        assert_vectors_pass(self, stream.stream_vectors())

    def test_the_running_path_card_widths_and_first_folds_follow_the_rules(self):
        assert_vectors_pass(self, canvas.canvas_vectors())

    def test_folds_v_and_reveal_change_the_shape_and_undo_restores_it_exactly(self):
        assert_vectors_pass(self, focus.focus_vectors())

    def test_a_saved_view_names_nodes_by_path_and_shows_the_next_tree_as_far_as_it_can(self):
        assert_vectors_pass(self, views.views_vectors())

    def test_a_click_selects_ports_show_their_entries_and_facts_their_runs(self):
        assert_vectors_pass(self, inspector.inspector_vectors())

    def test_a_frame_shows_the_source_the_rules_pick(self):
        data = frames.frame_vectors()
        got = {c["name"]: c["expect"] for c in data["cases"] if "expect" in c}
        # The cases cover each source and each word the panel has.
        self.assertEqual({got[k] for k in got if k.endswith(": source")}, {"recording", "frames"})
        self.assertEqual({got[k] for k in got if k.endswith(": opts.empty")},
                         {frames.NONE_TEXT, frames.EARLY_TEXT,
                          frames.DROPPED_TEXT, frames.FILE_TEXT,
                          frames.WAITING_TEXT})
        assert_vectors_pass(self, data)


if __name__ == "__main__":
    unittest.main()
