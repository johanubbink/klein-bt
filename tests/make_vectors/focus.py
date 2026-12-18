"""What the tree shows (``focus.js``) and its undo (``history.js``): a
sequence of folds, V, reveals, undo and redo on one tree, written out by
hand from docs/architecture.md, "Folds".
"""
from tests.make_vectors.canvas import CANVAS_TREE
from tests.make_vectors.scenarios import STATIC, _node

#   1 Sequence ─┬─ 2 Fallback ─┬─ 3
#               │              └─ 4
#               └─ 5 Parallel ─┬─ 6
#                              └─ 7 SubTree ── 8 SubTree ── 9
TREE = CANVAS_TREE
# Another tree (ids of another generation), drawn in between.
OTHER = {**_node(1, "Other", [_node(2, "x", [_node(3, "y")])]), "id": "m1"}
OTHER["children"][0]["id"] = "m2"
OTHER["children"][0]["children"][0]["id"] = "m3"


_NONE = object()


def _call(name, fn, *args, save=None, expect=_NONE, get=None, same=None):
    """A case calling ``fn`` (a "$name" argument is a saved value), saving
    its result as ``save``; it expects ``expect``, or with ``get`` a second
    case expects the saved shape's folded ids; with ``same`` the result is
    that saved shape itself (nothing changed: no undo step)."""
    case = {"name": f"focus: {name}", "call": fn,
            "args": [{"$ref": a[1:]} if isinstance(a, str) and a.startswith("$") else a
                     for a in args]}
    if save:
        case["save"] = save
    if same:
        case["same"] = same
    if expect is not _NONE:
        case["expect"] = expect
    return [case] + ([{"name": f"focus: {name}: folded", "get": f"${save}.folded",
                       "expect": get}] if get is not None else [])


def _shape_cases():
    """A sequence on TREE: met with n5 and n7 folded (its first folds); n8
    folded inside folded n7, which a shape keeps; V opens what ran and folds
    the rest; reveal opens only the folds above a node; a leaf has no fold;
    another tree met keeps this one's folds. A transition that changes
    nothing returns the very shape it was given."""
    return [
        *_call("empty", "Focus.empty", save="s0", get=[]),
        *_call("knows nothing", "Focus.knows", "$s0", TREE, expect=False),
        *_call("met: its first folds", "Focus.meet", "$s0", TREE, ["n5", "n7"], save="s1",
               get=["n5", "n7"]),
        *_call("knows the tree it met", "Focus.knows", "$s1", TREE, expect=True),
        *_call("met again: a node it names keeps its state", "Focus.meet", "$s1", TREE, ["n2"],
               save="s1b", get=["n5", "n7"], same="s1"),
        *_call("a fold inside a fold", "Focus.fold", "$s1", TREE, "n8", save="s2",
               get=["n5", "n7", "n8"]),
        *_call("a leaf has nothing to fold", "Focus.fold", "$s2", TREE, "n9", save="s2b",
               get=["n5", "n7", "n8"], same="s2"),
        *_call("a node of no tree has nothing to fold", "Focus.fold", "$s2", TREE, "n42",
               save="s2c", get=["n5", "n7", "n8"], same="s2"),
        *_call("V: what ran open, every other container folded", "Focus.whatRan", "$s2", TREE,
               [1, 5, 7, 8, 9], save="s3", get=["n2"]),
        *_call("V again changes nothing", "Focus.whatRan", "$s3", TREE, [1, 5, 7, 8, 9],
               save="s3b", get=["n2"], same="s3"),
        *_call("V with nothing ran folds the root too", "Focus.whatRan", "$s3", TREE, [],
               save="s3c", get=["n1", "n2", "n5", "n7", "n8"]),
        *_call("reveal opens the folds above a node", "Focus.reveal", "$s2", TREE, "n9",
               save="s4", get=[]),
        *_call("reveal under an open fold changes nothing", "Focus.reveal", "$s2", TREE, "n3",
               save="s4b", get=["n5", "n7", "n8"], same="s2"),
        *_call("reveal does not open the node itself", "Focus.reveal", "$s2", TREE, "n7",
               save="s4c", get=["n7", "n8"]),
        *_call("unfold of open nodes changes nothing", "Focus.unfold", "$s2", ["n2", "n3"],
               save="s5b", get=["n5", "n7", "n8"], same="s2"),
        *_call("unfold opens just those", "Focus.unfold", "$s2", ["n7", "n2"], save="s5",
               get=["n5", "n8"]),
        *_call("another tree met keeps this one's folds", "Focus.meet", "$s2", OTHER, ["m2"],
               save="s6", get=["m2", "n5", "n7", "n8"]),
        *_call("and still knows this one", "Focus.knows", "$s6", TREE, expect=True),
        *_call("the other tree's fold", "Focus.fold", "$s6", OTHER, "m2", save="s7",
               get=["n5", "n7", "n8"]),
    ]


def _shown_cases():
    """``shown``: a copy of the layout in which every node says whether it is
    folded and how many nodes are drawn under it, folded or not; and
    ``isShown``, whether a uid has a card (no fold above it)."""
    def expect(node, folded):
        children = [expect(c, folded) for c in node["children"]]
        return {**node, "children": children, "folded": bool(children) and node["id"] in folded,
                "below": sum(1 + c["below"] for c in children)}
    shown = [
        *_call("shown, met", "Focus.shown", TREE, "$s1", save="v1",
               expect=expect(TREE, {"n5", "n7"})),
        *_call("shown, a fold inside a fold", "Focus.shown", TREE, "$s2", save="v2",
               expect=expect(TREE, {"n5", "n7", "n8"})),
    ]
    # Below counts by hand: the root has 8 nodes under it, n5 four, n7 two.
    below = [("n1", 8), ("n5", 4), ("n7", 2), ("n9", 0)]
    assert all(_below(expect(TREE, set()), i) == n for i, n in below)
    cards = [("$v1", 3, True, "beside the folds"), ("$v1", 5, True, "a folded card itself"),
             ("$v1", 6, False, "under a fold"), ("$v2", 9, False, "under three folds"),
             ("$v1", 42, False, "no such node")]
    return shown + [c for ref, uid, want, what in cards
                    for c in _call(f"isShown: {what}", "Focus.isShown", ref, uid, expect=want)]


def _below(node, id_):
    if node["id"] == id_:
        return node["below"]
    return next((b for c in node["children"] if (b := _below(c, id_)) is not None), None)


def _history_cases():
    """``history.js``: undo goes back one change at a time, redo forward
    again, a new change drops what could be redone, undo with nothing to
    undo is null, and only the last ``limit`` changes are kept. The states
    are this module's shapes: an undo restores one exactly, a fold inside a
    fold included."""
    h = lambda what, call, args, **kw: _call(what, call, *args, **kw)    # noqa: E731
    return [
        *h("history", "History.create", [], save="h"),
        *h("record s1 before folding n8", "$h.record", ["$s1"], save="_"),
        *h("record s2 before V", "$h.record", ["$s2"], save="_"),
        *h("undo V: the fold inside the fold is back", "$h.undo", ["$s3"], save="u1",
           get=["n5", "n7", "n8"]),
        *h("undo the fold", "$h.undo", ["$u1"], save="u2", get=["n5", "n7"]),
        *h("nothing more to undo", "$h.undo", ["$u2"], expect=None),
        *h("redo the fold", "$h.redo", ["$u2"], save="r1", get=["n5", "n7", "n8"]),
        *h("redo V", "$h.redo", ["$r1"], save="r2", get=["n2"]),
        *h("nothing more to redo", "$h.redo", ["$r2"], expect=None),
        *h("undo V again", "$h.undo", ["$r2"], save="u3", get=["n5", "n7", "n8"]),
        *h("a new change", "$h.record", ["$u3"], save="_"),
        *h("drops what could be redone", "$h.redo", ["$s4"], expect=None),
        *h("a history of two", "History.create", [2], save="h2"),
        *h("one", "$h2.record", [1], save="_"),
        *h("two", "$h2.record", [2], save="_"),
        *h("three", "$h2.record", [3], save="_"),
        *h("the last two kept: 3", "$h2.undo", [4], expect=3),
        *h("then 2", "$h2.undo", [3], expect=2),
        *h("the first is gone", "$h2.undo", [2], expect=None),
        *h("clear", "$h2.clear", [], save="_"),
        *h("nothing to redo after clear", "$h2.redo", [2], expect=None),
    ]


def focus_vectors():
    """``focus.js``'s shapes and shown tree, and ``history.js``'s undo and
    redo of them, one sequence."""
    return {"modules": {"Focus": str(STATIC / "focus.js"), "History": str(STATIC / "history.js")},
            "cases": _shape_cases() + _shown_cases() + _history_cases()}
