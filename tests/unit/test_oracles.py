"""The oracles in ``tests/harness/oracles.py`` fail on known-bad input.

An oracle that wrongly passes would let every test built on it pass silently,
so each one is fed a table of broken variants of real data (the t11 FileLogger2
fixture, the mock's groot2 fixture) and must reject every row, naming the
cause in its ``detail``. (The reference ``.btlog`` reader and writer are
checked on the fixtures in ``test_btlog``.)
"""
import unittest
from pathlib import Path

from tests.harness import btlog_ref
from tests.harness.oracles import (
    state_in_frames,
    state_matches,
    transitions_match,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
GROOT2_FIXTURE = FIXTURES / "groot2_mock.btlog"
T11_FIXTURE = FIXTURES / "t11_filelogger2.btlog"


class TransitionsMatchTest(unittest.TestCase):
    """Truth is the real t11 FileLogger2 fixture; "klein" is it seen through a
    constant 7 µs clock offset, the way klein's ``r start`` anchor differs from it."""

    def test_bad_records_fail(self):
        truth = btlog_ref.absolute(btlog_ref.read(T11_FIXTURE))
        klein = [(t + 7, uid, st) for t, uid, st in truth]

        flipped = list(klein)
        t, uid, st = flipped[20]
        flipped[20] = (t, uid, 2 if st != 2 else 3)

        # Armed 3 µs before a record that the next one follows by >= 100 µs:
        # klein's list skips both, and the second is past the ambiguous zone
        # around the arm, so it is owed.
        i = next(i for i in range(len(truth) - 2) if truth[i + 1][0] - truth[i][0] >= 100)
        arm = truth[i][0] - 3

        # A 12 µs step for a stretch between two quiet gaps (>= 1 ms), so no
        # record moves past a neighbour and only the timing is wrong.
        gaps = [k for k in range(1, len(truth)) if truth[k][0] - truth[k - 1][0] >= 1000]
        drift = [(t + (12 if gaps[0] <= k < gaps[1] else 0), uid, st)
                 for k, (t, uid, st) in enumerate(truth)]

        cases = [
            ("one status flipped", flipped, truth, {}, "record #20"),
            ("one record dropped", klein[:30] + klein[31:], truth, {}, "record #30"),
            ("a record skipped after the arm", klein[i + 2:], truth, {"from_time": arm},
             "lacks"),
            ("offset beyond tolerance", [(t + 80, u, s) for t, u, s in truth], truth, {},
             "exceeds 50 us"),
            ("offset not constant", drift, truth, {}, "not constant"),
            ("a spurious trailing record", klein + [(klein[-1][0] + 1000, 13, 1)], truth, {},
             f"klein has {len(truth) + 1} records where the truth has {len(truth)}"),
            ("klein empty", [], truth, {}, "nothing to compare"),
            ("truth empty", klein, [], {}, "nothing to compare"),
        ]
        for label, observed, reference, kwargs, why in cases:
            with self.subTest(label):
                result = transitions_match(observed, reference, **kwargs)
                self.assertFalse(result, result.detail)
                self.assertIn(why, result.detail)


class StateMatchesTest(unittest.TestCase):
    def setUp(self):
        log = btlog_ref.read(T11_FIXTURE)
        mid = log.records[30][0]
        self.reference = btlog_ref.decode(
            btlog_ref.replay(log.records, btlog_ref.tree_uids(log.xml), until=mid))
        self.was = next(u for u, e in self.reference.items() if e["from"])

    def altered(self, uid, entry=None):
        state = dict(self.reference)
        if entry is None:
            del state[uid]
        else:
            state[uid] = entry
        return state

    def test_bad_states_fail_and_a_state_in_a_frame_passes(self):
        was, ref = self.was, self.reference
        other = "FAILURE" if ref[was]["from"] != "FAILURE" else "SUCCESS"
        plain_idle = {"status": "IDLE", "from": None}
        cases = [
            # "was X" against plain IDLE passes only with the allowance.
            ("was X versus plain IDLE, strict", self.altered(was, plain_idle), ref,
             {"allow_was_vs_idle": False}, f"uid {was}"),
            # Both sides carry history, so it must agree even with the allowance.
            ("was SUCCESS versus was FAILURE", self.altered(was, {"status": "IDLE", "from": other}),
             ref, {}, f"uid {was}"),
            ("one status altered", self.altered(11, {"status": "SUCCESS", "from": None}), ref, {},
             "1 of 13 nodes differ"),
            ("a missing node", self.altered(4), ref, {}, "uid 4"),
            ("both empty", {}, {}, {}, "both states are empty"),
        ]
        for label, observed, reference, kwargs, why in cases:
            with self.subTest(label):
                result = state_matches(observed, reference, **kwargs)
                self.assertFalse(result, result.detail)
                self.assertIn(why, result.detail)
        # state_in_frames: equal to one of the frames, strictly.
        altered = self.altered(11, {"status": "SUCCESS", "from": None})
        self.assertTrue(state_in_frames(ref, [altered, ref]), "equal to a frame")
        for label, frames, why in (("in no frame", [altered, altered], "uid 11"),
                                   ("was X as plain IDLE in the frame", [self.altered(was, plain_idle)],
                                    f"uid {was}")):
            with self.subTest(label):
                result = state_in_frames(ref, frames)
                self.assertFalse(result, result.detail)
                self.assertIn(why, result.detail)


if __name__ == "__main__":
    unittest.main()
