"""What the tree shows (``focus.js``) and its undo (``history.js``): a
sequence of folds, V, reveals, undo and redo on one tree, written out by
hand from docs/architecture.md, "What the tree shows".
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
# TREE drawn again with a node it lacked.
GROWN = {**TREE, "children": [*TREE["children"], _node(10, "Added", [_node(11, "e")])]}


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
        *_call("met grown: a node it names keeps its state, a new one takes its first fold",
               "Focus.meet", "$s1", GROWN, ["n2", "n10"], save="s1c", get=["n10", "n5", "n7"]),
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


#   1 root ─┬─ 2 P ─┬─ 3 a
#           │       ├─ 4 b
#           │       ├─ 5 c ─┬─ 6 c1
#           │       │       └─ 7 c2
#           │       └─ 8 d
#           └─ 9 Q ── 10 e
C = _node(5, "c", [_node(6, "c1"), _node(7, "c2")])
A, B, D, E = _node(3, "a"), _node(4, "b"), _node(8, "d"), _node(10, "e")
P, Q = _node(2, "P", [A, B, C, D]), _node(9, "Q", [E])
HIDING = _node(1, "root", [P, Q])


def _card(node, folded=()):
    """A node as the shown tree has it, nothing under it hidden."""
    children = [_card(c, folded) for c in node["children"]]
    return {**node, "children": children, "folded": bool(children) and node["id"] in folded,
            "below": sum(1 + c["below"] for c in children)}


def _pill(parent, before, members, count):
    """The pill for a run of hidden siblings: keyed by its parent and the
    shown sibling before it; it hides ``count`` nodes."""
    uids = [u for m in members for u in _uids(m)]
    return {"id": f"pill:{parent}:{before}", "pill": True, "members": members, "uids": uids,
            "names": [m["name"] for m in members], "count": count, "children": [], "below": 0,
            "folded": False}


def _uids(node):
    return [node["uid"]] + [u for c in node["children"] for u in _uids(c)]


def _hiding_cases():
    """Hiding P's children top-down, bottom-up and from the middle: after
    each step P's shown children, a run of hidden siblings one pill keyed by
    its place (it keeps its key as it grows; two runs never share one; the
    sibling between two hidden shows no more and they merge under the
    earlier place), its count every node it hides. Then S, H and All on the
    root, S twice and S inside a solo, a pill's click, a reveal and V, each
    as a shape and what shows of it."""
    pill = lambda before, members, count: _pill("n2", before, members, count)   # noqa: E731
    cards = {n["id"]: _card(n) for n in (A, B, C, D)}
    a, b, c, d = (cards[k] for k in ("n3", "n4", "n5", "n8"))
    sequences = [
        ("top-down", ["n3", "n4", "n5", "n8"], [
            [pill("first", [A], 1), b, c, d],
            [pill("first", [A, B], 2), c, d],
            [pill("first", [A, B, C], 5), d],
            [pill("first", [A, B, C, D], 6)]]),
        ("bottom-up", ["n8", "n5", "n4", "n3"], [
            [a, b, c, pill("n5", [D], 1)],
            [a, b, pill("n4", [C, D], 4)],
            [a, pill("n3", [B, C, D], 5)],
            [pill("first", [A, B, C, D], 6)]]),
        ("from the middle", ["n4", "n8", "n5"], [
            [a, pill("n3", [B], 1), c, d],
            [a, pill("n3", [B], 1), c, pill("n5", [D], 1)],
            [a, pill("n3", [B, C, D], 5)]]),
    ]
    out = _call("hiding: met", "Focus.meet", "$s0", HIDING, [], save="p0")
    for what, ids, steps in sequences:
        ref = "p0"
        for i, (id_, want) in enumerate(zip(ids, steps)):
            name = f"hiding {what}, {i + 1}: {id_}"
            out += _call(name, "Focus.hide", f"${ref}", HIDING, id_, save=f"{what}{i}")
            out += _call(f"{name}: P shows", "Focus.shown", HIDING, f"${what}{i}", save=f"v{what}{i}")
            out.append({"name": f"focus: {name}: P's children", "get": f"$v{what}{i}.children.0.children",
                        "expect": want})
            ref = f"{what}{i}"
    root_below = [("top-down3", 4), ("bottom-up3", 4), ("from the middle2", 5)]
    out += [{"name": f"focus: hiding {r}: the root's +N counts P's pill once", "get":
             f"$v{r}.below", "expect": n} for r, n in root_below]
    return out + _hiding_actions(pill, a, b, d)


def _hiding_actions(pill, a, b, d):
    root_pill = _pill("n1", "n2", [Q], 2)
    soloed_c = [pill("first", [A, B], 2), _card(C), pill("n5", [D], 1)]
    return [
        *_call("hide the root: refused", "Focus.hide", "$p0", HIDING, "n1", same="p0"),
        *_call("solo the root: refused", "Focus.solo", "$p0", HIDING, "n1", same="p0"),
        *_call("hide a hidden node again", "Focus.hide", "$top-down0", HIDING, "n3",
               same="top-down0"),
        *_call("solo c", "Focus.solo", "$p0", HIDING, "n5", save="solo",
               get=[]),
        *_call("solo c hides the siblings of c and of P", "Focus.shown", HIDING, "$solo",
               save="vsolo"),
        {"name": "focus: solo c: the root shows P and Q's pill", "get": "$vsolo.children",
         "expect": [{**_card(P), "children": soloed_c, "below": 5}, root_pill]},
        *_call("solo c again changes nothing", "Focus.solo", "$solo", HIDING, "n5", same="solo"),
        *_call("solo c1 inside it narrows", "Focus.solo", "$solo", HIDING, "n6", save="solo2"),
        *_call("solo c1: c's children", "Focus.shown", HIDING, "$solo2", save="vsolo2"),
        {"name": "focus: solo c1: c shows c1 and c2's pill", "get": "$vsolo2.children.0.children.1",
         "expect": {**_card(C), "children": [_card(_node(6, "c1")), _pill("n5", "n6", [C["children"][1]], 1)],
                    "below": 2}},
        *_call("isShown: a hidden node has no card", "Focus.isShown", "$vsolo2", 7, expect=False),
        *_call("isShown: its soloed sibling has", "Focus.isShown", "$vsolo2", 6, expect=True),
        *_call("hiddenUids: every node the pills hide, in tree order", "Focus.hiddenUids", "$vsolo2",
               expect=[3, 4, 7, 8, 9, 10]),
        *_call("a pill's click shows its nodes", "Focus.show", "$from the middle2", ["n4", "n5", "n8"],
               save="shown"),
        *_call("after the pill's click", "Focus.shown", HIDING, "$shown", save="vshown"),
        {"name": "focus: a pill's click: P's children all show", "get": "$vshown.children.0.children",
         "expect": [a, b, _card(C), d]},
        *_call("hiddenUids: none hidden", "Focus.hiddenUids", "$vshown", expect=[]),
        *_call("a pill's click on shown nodes changes nothing", "Focus.show", "$p0", ["n4"], same="p0"),
        *_call("fold P over a solo", "Focus.fold", "$solo2", HIDING, "n2", save="folded"),
        *_call("reveal c2: shown, and P opened", "Focus.reveal", "$folded", HIDING, "n7", save="rev",
               get=[]),
        {"name": "focus: reveal c2: c2 and nothing else shown", "get": "$rev.hidden",
         "expect": ["n3", "n4", "n8", "n9"]},
        *_call("V after hides: nothing hidden", "Focus.whatRan", "$solo2", HIDING, [1, 2, 3], save="v",
               get=["n5", "n9"]),
        {"name": "focus: V after hides: nothing hidden", "get": "$v.hidden", "expect": []},
        *_call("All: shows all? not after a hide", "Focus.showsAll", "$top-down0", HIDING, expect=False),
        *_call("not with a fold", "Focus.showsAll", "$folded", HIDING, expect=False),
        *_call("All", "Focus.all", "$folded", HIDING, save="all", get=[]),
        {"name": "focus: All: nothing hidden", "get": "$all.hidden", "expect": []},
        *_call("All shows all", "Focus.showsAll", "$all", HIDING, expect=True),
        *_call("All again changes nothing", "Focus.all", "$all", HIDING, same="all"),
    ]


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
            "cases": _shape_cases() + _shown_cases() + _hiding_cases() + _history_cases()}
