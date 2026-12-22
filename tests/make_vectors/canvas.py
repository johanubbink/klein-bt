"""The canvas's rules (``view.js``): the running path, card geometry, folds,
the camera, the cursor flag and the splitters, each a hand-written table.
"""
from pathlib import Path

from tests.make_vectors.reference import flag_place
from tests.make_vectors.scenarios import STATIC, _node


# The canvas (view.js): which edges the running path lights, how wide a card
# is for its name, and which cards a new tree opens folded. All by hand from
# docs/ui-rules.md (§3, "Node", "Fold toggle", "Edge") and docs/architecture.md,
# "What the tree shows".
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
# CANVAS_TREE as the canvas shows it with the Parallel's children hidden
# (focus.js's shown): one pill under n5, hiding four nodes.
_PARALLEL = CANVAS_TREE["children"][1]
PILL = {"id": "pill:n5:first", "pill": True, "members": _PARALLEL["children"], "uids": [6, 7, 8, 9],
        "names": ["c", "Outer"], "count": 4, "children": [], "below": 0, "folded": False}
WITH_PILL = {**CANVAS_TREE, "children": [CANVAS_TREE["children"][0],
                                         {**_PARALLEL, "children": [PILL], "below": 1}]}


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
    pill = [
        ("a pill hiding a Running node: the edge into it lit", run(1, 5, 7, 8, 9), [],
         ["n5", "pill:n5:first"], []),
        ("a fold over that pill: its stub lit", run(1, 5, 7, 8, 9), ["n5"], ["n5"], ["n5"]),
    ]
    return [{"name": f"runningPath: {what}", "call": "KleinView.runningPath",
             "args": [tree, status, folded], "expect": {"edges": edges, "stubs": stubs}}
            for tree, rows in ((CANVAS_TREE, table), (WITH_PILL, pill))
            for what, status, folded, edges, stubs in rows]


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
    out = [{"name": f"matchesBelow: {what}", "call": "KleinView.matchesBelow",
            "args": [CANVAS_TREE, uids], "expect": want} for what, uids, want in table]
    return out + [{"name": "matchesBelow: a match a pill hides: the pill and every node above it",
                   "call": "KleinView.matchesBelow", "args": [WITH_PILL, [9]],
                   "expect": ["n1", "n5", "pill:n5:first"]}]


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
        ("a pill: how many it hides, their names, what runs in it", PILL, run(5, 7, 8, 9),
         "RUNNING", True, "4 hidden: c, Outer · running: d"),
        ("a fold over a pill: its +N counts the items drawn below it, the pill once",
         WITH_PILL["children"][1], {**run(5, 7, 8, 9), 6: fail}, "FAILURE", True,
         "+1 hidden · running: d · failed: c"),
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
                        "Measure": str(Path(__file__).parents[1] / "js" / "measure.js")},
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
    ``flag_place`` (``reference.py``): right of the cursor, flipped
    near the right end, never past either end."""
    table = [("mid-row: right of the cursor", 200), ("at the left end", 0),
             ("1 px in", 1), ("just fits", 441), ("one more px: flipped", 442),
             ("at the right end: flipped", 500), ("past it: held inside", 520)]
    cases = [{"name": f"flagPlace: {what}", "call": "KleinView.flagPlace", "args": [x, 60, 500],
              "expect": dict(zip(("left", "side"), flag_place(x, 60, 500)))} for what, x in table]
    cases.append({"name": "flagPlace: wider than its row: at the left end", "call": "KleinView.flagPlace",
                  "args": [10, 60, 40], "expect": dict(zip(("left", "side"), flag_place(10, 60, 40)))})
    return cases
