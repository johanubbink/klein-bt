"""The Log tab's rows (``logRows`` in ``static/recording.js``: its ``count``,
``at`` and ``indexOf``) and the row it keeps at its top across a new listing
(``anchorAfter`` in ``static/view.js``) and the rows it lists, those in the
Timeline's window (``windowRows``), run under gjs against what the Python
model says.

A seeded Python ``Recording`` (``make_vectors.scenarios.build_named``: a same-tree
restart, a tree swap, then a new run of the first tree after an outage, small
chunks with the oldest evicted, a subtree in each tree) is streamed through
``klein.streaming`` into the browser store; for several filters (the search
field's matcher, smart case) every row
must equal the Python record it stands for, with the node and subtree names
taken from the layout and ``from`` from Python's ``state_at_seq``; a record
kept, evicted, filtered out, past the head or of a segment that is gone,
as the row at the top, is found again exactly when it is still listed; a
window lists exactly the rows whose time lies in it (none for a window off
either end); the first row of a segment after another's says whether the
tree is new or resumed. A list kept up as each frame arrives (the previous one passed
back, as the Log does) ends with the same rows as one listed at the end.
Without a recording there are no rows. Skips without gjs.
"""
import unittest
from unittest import mock

from klein import recording
from klein.groot2_protocol import NodeStatus, decode_status
from tests.harness.js import assert_vectors_pass
from tests.harness.model import name_filter, names
from tests.make_vectors.scenarios import STATIC, build_named
from tests.make_vectors.store import store_cases

# Lower case ignores case, an upper-case letter matches it (smart case);
# "dr" is a subsequence, "Pick" a name in one tree, "patrol" a subtree.
FILTERS = ["", "door", "dr", "Pick", "PICK", "visit", "patrol", "zzz"]
# Nodes hidden in the first tree (layout 1): PickLock and DoorClosed.
HIDDEN = {"layout": 1, "uids": [2, 4]}


def expected_rows(rec, needle, hidden=None):
    keep = name_filter(needle)
    rows = []
    for seg in rec.segments:
        table = names(seg.layout.tree)
        drop = hidden["uids"] if hidden and seg.layout.generation == hidden["layout"] else ()
        for seq, ts, uid, status in seg.iter_records(seg.start_seq, seg.head_seq):
            if uid in drop:
                continue
            name, subtree = table[uid]
            if keep and not keep(name, subtree):
                continue
            rows.append({"seg": seg.id, "seq": seq, "t": ts, "uid": uid, "name": name,
                         "subtree": subtree, "to": NodeStatus(status).name,
                         "from": decode_status(seg.state_at_seq(seq)[uid])[0]})
    return rows


def vectors():
    """Called with CHUNK_SIZE patched to 8, as the Python model reads it."""
    rec, frames = build_named()
    assert rec.segments[0].start_seq > 0, "the scenario should evict a chunk"
    cases = store_cases("s", frames)
    probes = [(s.id, q) for s in rec.segments
              for q in (0, s.start_seq - 1, s.start_seq, s.start_seq + 3, s.head_seq - 1, s.head_seq)]
    probes += [(-1, 0), (99, 0)]
    for needle, hidden in [(f, None) for f in FILTERS] + [("", HIDDEN), ("door", HIDDEN)]:
        rows = expected_rows(rec, needle, hidden)
        label = needle + (" hidden" if hidden else "")
        ref, saved = {"$ref": f"rows {label}"}, f"$rows {label}"
        cases.append({"name": f"{label!r}: rows", "call": "KleinRecording.logRows",
                      "args": [{"$ref": "s_rec"}, needle, hidden], "save": f"rows {label}"})
        cases.append({"name": f"{label!r}: count", "get": f"{saved}.count", "expect": len(rows)})
        for i, row in enumerate(rows):
            cases.append({"name": f"{label!r}: row {i}", "call": f"{saved}.at", "args": [i],
                          "expect": row})
        for i in (-1, len(rows)):
            cases.append({"name": f"{label!r}: no row {i}", "call": f"{saved}.at", "args": [i],
                          "expect": None})
        keys = [(r["seg"], r["seq"]) for r in rows]
        for seg, seq in probes:
            index = next((i for i, key in enumerate(keys) if key >= (seg, seq)), len(keys))
            cases.append({"name": f"{label!r}: index of {seg}:{seq}",
                          "call": f"{saved}.indexOf", "args": [seg, seq], "expect": index})
            cases.append({"name": f"{label!r}: anchor {seg}:{seq}",
                          "call": "KleinView.anchorAfter", "args": [ref, {"seg": seg, "seq": seq}],
                          "expect": keys.index((seg, seq)) if (seg, seq) in keys else None})
        cases += window_cases(label, rows, ref)
        if not hidden:
            cases += boundary_cases(label, rows, rec)
    cases += [{"name": "no recording: rows", "call": "KleinRecording.logRows", "args": [None, ""],
               "save": "no rows"},
              {"name": "no recording: count", "get": "$no rows.count", "expect": 0},
              {"name": "no recording: no row 0", "call": "$no rows.at", "args": [0], "expect": None},
              {"name": "no recording: index of 0:0", "call": "$no rows.indexOf", "args": [0, 0],
               "expect": 0}]
    cases += incremental_cases(frames, rec)
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinView": str(STATIC / "view.js")}, "cases": cases}, rec


def incremental_cases(frames, rec):
    """The frames fed into a second store one by one, a list listed after
    each with the one before it passed back (only the records since are
    read): at the end its rows are every row the Python model lists, for a
    filter, hidden nodes, and both."""
    cases = [{"name": "inc: a store", "call": "KleinRecording.createStore", "save": "inc"}]
    lists = [("door", None), ("", HIDDEN), ("door", HIDDEN)]
    for i, frame in enumerate(store_cases("inc", frames)[1:-1]):
        cases.append({**frame, "name": f"inc: frame {i}"})
        cases.append({"name": f"inc: frame {i}: its recording", "get": "$inc.recording", "save": "inc_rec"})
        for needle, hidden in lists:
            name = f"inc {needle} {hidden is not None}"
            cases.append({"name": f"{name}: after frame {i}", "call": "KleinRecording.logRows",
                          "args": [{"$ref": "inc_rec"}, needle, hidden, {"$ref": name} if i else None],
                          "save": name})
    for needle, hidden in lists:
        name = f"inc {needle} {hidden is not None}"
        rows = expected_rows(rec, needle, hidden)
        cases.append({"name": f"{name}: count", "get": f"${name}.count", "expect": len(rows)})
        cases += [{"name": f"{name}: row {i}", "call": f"${name}.at", "args": [i], "expect": row}
                  for i, row in enumerate(rows)]
    return cases


def boundary_cases(needle, rows, rec):
    """``rowBoundary`` for every listed row and the one above it: the first
    row of a segment after another's says the tree is new, or (the same
    layout) resumed."""
    tree = {s.id: s.layout.generation for s in rec.segments}
    return [{"name": f"{needle!r}: boundary of row {i}", "call": "KleinView.rowBoundary",
             "args": [{"$ref": "s_rec"}, row, prev],
             "expect": None if prev is None or prev["seg"] == row["seg"]
             else "resumed" if tree[prev["seg"]] == tree[row["seg"]] else "new tree"}
            for i, (prev, row) in enumerate(zip([None, *rows], rows))]


def window_cases(needle, rows, ref):
    """``windowRows`` over the listed rows: windows inside, round the
    middle row's exact time, and off either end; each slice's count, its
    first index, its first and last row, and its rows' places."""
    cases = []
    if not rows:
        return cases
    ts = [r["t"] for r in rows]
    mid = ts[len(ts) // 2]
    windows = [(ts[0] - 10, ts[-1] + 10), (mid, mid), (mid - 1, ts[-1]), (ts[0], mid - 1),
               (ts[-1] + 1, ts[-1] + 100), (ts[0] - 100, ts[0] - 1)]
    for t0, t1 in windows:
        inside = [i for i, t in enumerate(ts) if t0 <= t <= t1]
        name, saved = f"{needle!r}: window {t0}..{t1}", f"$win {needle} {t0} {t1}"
        cases.append({"name": f"{name}: slice", "call": "KleinView.windowRows", "args": [ref, t0, t1],
                      "save": saved[1:]})
        cases.append({"name": f"{name}: count", "get": f"{saved}.count", "expect": len(inside)})
        cases.append({"name": f"{name}: first", "get": f"{saved}.first",
                      "expect": inside[0] if inside else sum(t < t0 for t in ts)})
        for i in (0, len(inside) - 1, len(inside)):
            cases.append({"name": f"{name}: row {i}", "call": f"{saved}.at", "args": [i],
                          "expect": rows[inside[i]] if 0 <= i < len(inside) else None})
        if inside:
            last = rows[inside[-1]]
            cases.append({"name": f"{name}: index of its last row", "call": f"{saved}.indexOf",
                          "args": [last["seg"], last["seq"]], "expect": len(inside) - 1})
            first = rows[0]
            cases.append({"name": f"{name}: index of the oldest row", "call": f"{saved}.indexOf",
                          "args": [first["seg"], first["seq"]], "expect": 0})
    return cases


class LogRowsTest(unittest.TestCase):
    @mock.patch.object(recording, "CHUNK_SIZE", 8)      # small chunks: boundaries and eviction
    def test_rows_equal_the_python_records(self):
        data, rec = vectors()
        # The scenario is what the docstring says, and the filters bite.
        self.assertEqual([s.layout.generation for s in rec.segments], [1, 1, 2, 3])
        counts = [len(expected_rows(rec, f)) for f in FILTERS]
        self.assertTrue(counts[0] > counts[1] > 0 and counts[-1] == 0, counts)
        # Hiding drops rows of the first tree and keeps the same uids'
        # rows in the third (another layout).
        layout = {s.id: s.layout.generation for s in rec.segments}
        kept = [(layout[r["seg"]], r["uid"]) for r in expected_rows(rec, "", HIDDEN)]
        self.assertLess(len(kept), counts[0])
        self.assertTrue(any(gen == 3 and uid in HIDDEN["uids"] for gen, uid in kept), kept)
        notes = {c["expect"] for c in data["cases"] if ": boundary " in c["name"]}
        self.assertEqual(notes, {None, "resumed", "new tree"})
        anchors = [c["expect"] for c in data["cases"] if ": anchor " in c["name"]]
        self.assertTrue(None in anchors and any(anchors), "rows found again and gone")
        assert_vectors_pass(self, data)


if __name__ == "__main__":
    unittest.main()
