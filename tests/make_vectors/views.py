"""Saved views (``focus.js``), the name paths they name nodes by
(``namepath.js``) and what of the views strip gives way when it is narrow
(``view.js``'s ``stripFit``): hand tables from docs/ui-rules.md §3,
"Views strip".
"""
from tests.make_vectors.scenarios import STATIC, _node

#   1 barista ─┬─ 2 Brew ─┬─ 3 Rinse ── 4 Open
#              │          ├─ 5 Rinse ── 6 Open       (a repeated name: Rinse~2)
#              │          ├─ 7 Grind
#              │          └─ 10 Tamp
#              └─ 8 report ── 9 Log
BASE = _node(1, "barista", [
    _node(2, "Brew", [_node(3, "Rinse", [_node(4, "Open")]), _node(5, "Rinse", [_node(6, "Open")]),
                      _node(7, "Grind"), _node(10, "Tamp")]),
    _node(8, "report", [_node(9, "Log")])])


def _m(uid, name, children=()):
    """A node of the variant: another generation's id, renumbered uids."""
    return {**_node(uid, name, children), "id": f"m{uid}"}


# The robot's next tree, the barista edited: Grind renamed GrindCoffee,
# Tamp removed, report moved under a new Clean, a third Rinse, every uid
# renumbered.
VARIANT = _m(21, "barista", [
    _m(22, "Brew", [_m(23, "Rinse", [_m(24, "Open")]), _m(25, "Rinse", [_m(26, "Open")]),
                    _m(30, "Rinse", [_m(31, "Open")]), _m(27, "GrindCoffee")]),
    _m(32, "Clean", [_m(28, "report", [_m(29, "Log")])])])

FIRST = ["n3", "n5"]                # BASE's first folds: its two Rinses
FIRST_V = ["m23", "m25", "m30"]

_NONE = object()


def _case(name, call, *args, save=None, expect=_NONE, same=None):
    case = {"name": name, "call": call,
            "args": [{"$ref": a[1:]} if isinstance(a, str) and a.startswith("$") else a for a in args]}
    if save:
        case["save"] = save
    if same:
        case["same"] = same
    if expect is not _NONE:
        case["expect"] = expect
    return case


def _get(name, ref, expect=_NONE, save=None):
    case = {"name": name, "get": ref}
    if save:
        case["save"] = save
    if expect is not _NONE:
        case["expect"] = expect
    return case


def _namepath_cases():
    """A path is the names from the root, a repeated sibling name `~2`; it
    matches by path, else by a name only one node has, never by a name two
    have or by a numbered one."""
    out = [_case("namepath: index", "NamePath.index", BASE, save="ix"),
           _get("namepath: every node's path", "$ix.pathOf", sorted({
               "n1": "barista", "n2": "barista/Brew", "n3": "barista/Brew/Rinse",
               "n4": "barista/Brew/Rinse/Open", "n5": "barista/Brew/Rinse~2",
               "n6": "barista/Brew/Rinse~2/Open", "n7": "barista/Brew/Grind", "n10": "barista/Brew/Tamp",
               "n8": "barista/report", "n9": "barista/report/Log"}.items())),
           _case("namepath: variant index", "NamePath.index", VARIANT, save="iv")]
    matches = [
        ("ix", "barista/Brew/Rinse~2/Open", "n6", "by path"),
        ("ix", "elsewhere/Grind", "n7", "by a name only one node has"),
        ("ix", "elsewhere/Open", None, "never by a name two nodes have"),
        ("ix", "barista/Brew/Grind~2", None, "never a numbered name to another"),
        ("iv", "barista/report/Log", "m29", "moved: by its name"),
        ("iv", "barista/Brew/Grind", None, "renamed: nothing"),
        ("iv", "barista/Brew/Tamp", None, "removed: nothing"),
        ("iv", "barista/Brew/Rinse~3", "m30", "a third copy: its own path"),
        ("iv", "barista/Brew/Rinse~2", "m25", "renumbered: by path"),
    ]
    return out + [_case(f"namepath: {what}", "NamePath.match", f"${ix}", path, expect=want)
                  for ix, path, want, what in matches]


SAVED = {"name": "View 1", "hidden": ["barista/Brew/Tamp"],
         "folded": ["barista/Brew/Rinse", "barista/Brew/Rinse~2", "barista/report"],
         "open": ["barista", "barista/Brew"]}


def _view_cases():
    """On BASE: Tamp hidden and report folded, saved as View 1; All; the
    view chosen back exactly; a fold makes it edited, Update takes it;
    rename; Save again names View 2; delete. Then on VARIANT: the view
    chosen by path where it can be, its unmatched paths kept by an Update,
    a node it doesn't name (the third Rinse) folded as a new tree's first
    folds; and a stored shape met."""
    return [
        _case("views: met", "Focus.meet", {"$ref": "e"}, BASE, FIRST, save="b0"),
        _case("views: Tamp hidden", "Focus.hide", "$b0", BASE, "n10", save="b1"),
        _case("views: report folded", "Focus.fold", "$b1", BASE, "n8", save="b2"),
        _case("views: the state", "Focus.withShape", {"views": [], "active": None, "shape": None}, "$b2",
              save="st1"),
        _case("views: Save", "Focus.save", "$st1", BASE, save="st2"),
        _get("views: Save names View 1, the shape by name path", "$st2.views", [SAVED]),
        _get("views: and chooses it", "$st2.active", 0),
        _case("views: saved, not edited", "Focus.edited", "$st2", BASE, FIRST, expect=False),
        _case("views: Save greyed: same as View 1", "Focus.sameAs", "$st2", BASE, FIRST, expect="View 1"),
        _case("views: All", "Focus.all", "$b2", BASE, save="b3"),
        _case("views: All chosen", "Focus.withShape", "$st2", "$b3", None, save="st3"),
        _case("views: same as All", "Focus.sameAs", "$st3", BASE, FIRST, expect="All"),
        _case("views: choose View 1", "Focus.choose", "$st3", BASE, 0, FIRST, save="st4"),
        _get("views: chosen: hidden as saved", "$st4.shape.hidden", ["n10"]),
        _get("views: chosen: folded as saved", "$st4.shape.folded", ["n3", "n5", "n8"]),
        _case("views: chosen again changes nothing", "Focus.choose", "$st4", BASE, 0, FIRST, same="st4"),
        _get("views: chosen shape", "$st4.shape", save="b4"),
        _case("views: a fold", "Focus.fold", "$b4", BASE, "n2", save="b5"),
        _case("views: after the fold", "Focus.withShape", "$st4", "$b5", save="st5"),
        _case("views: edited", "Focus.edited", "$st5", BASE, FIRST, expect=True),
        _case("views: Save not greyed", "Focus.sameAs", "$st5", BASE, FIRST, expect=None),
        _case("views: Update", "Focus.update", "$st5", BASE, save="st6"),
        _case("views: updated, not edited", "Focus.edited", "$st6", BASE, FIRST, expect=False),
        _case("views: Update again changes nothing", "Focus.update", "$st6", BASE, same="st6"),
        _case("views: rename", "Focus.rename", "$st6", 0, "  Brewing ", save="st7"),
        _get("views: renamed, trimmed", "$st7.views.0.name", "Brewing"),
        _case("views: an empty name changes nothing", "Focus.rename", "$st7", 0, " ", same="st7"),
        _case("views: Save again", "Focus.save", "$st7", BASE, save="st8"),
        _get("views: View 2, chosen", "$st8.active", 1),
        _get("views: its name", "$st8.views.1.name", "View 2"),
        _case("views: delete the other", "Focus.remove", "$st8", 0, BASE, save="st9"),
        _get("views: the chosen one moves up", "$st9.active", 0),
        _case("views: Save beside View 2", "Focus.save", "$st9", BASE, save="st9b"),
        _get("views: View 3, a name no view has", "$st9b.views.1.name", "View 3"),
        _case("views: delete the chosen", "Focus.remove", "$st9", 0, BASE, save="st10"),
        _get("views: none chosen", "$st10.active", None),
        _get("views: nothing hidden", "$st10.shape.hidden", []),
        _get("views: the folds kept", "$st10.shape.folded", ["n2", "n3", "n5", "n8"]),
        _case("views: Save after a delete: View 1 again", "Focus.save", "$st10", BASE, save="st11"),
        _get("views: named", "$st11.views.0.name", "View 1"),
        # V, Save, All, the view chosen, then V again: V's shape is the view's.
        _case("views: V", "Focus.whatRan", "$b0", BASE, [1, 2, 7], save="r0"),
        _get("views: V folds what didn't run", "$r0.folded", ["n3", "n5", "n8"]),
        _case("views: V, then the state", "Focus.withShape", {"views": [], "active": None, "shape": None},
              "$r0", save="rs0"),
        _case("views: V, Save", "Focus.save", "$rs0", BASE, save="rs1"),
        _case("views: V, Save, All", "Focus.all", "$r0", BASE, save="r1"),
        _case("views: All chosen after V", "Focus.withShape", "$rs1", "$r1", None, save="rs2"),
        _case("views: the V view chosen", "Focus.choose", "$rs2", BASE, 0, FIRST, save="rs3"),
        _get("views: the V view's shape", "$rs3.shape", save="r2"),
        _case("views: V on the V view changes nothing", "Focus.whatRan", "$r2", BASE, [1, 2, 7], same="r2"),
        _case("views: V on the V view: Save greyed", "Focus.sameAs", "$rs3", BASE, FIRST, expect="View 1"),
        *_variant_cases(),
    ]


def _variant_cases():
    upd = {"name": "Brewing", "hidden": ["barista/Brew/Tamp"],
           "folded": ["barista/Brew", "barista/Brew/Rinse", "barista/Brew/Rinse~2", "barista/Brew/Rinse~3",
                      "barista/Clean/report"],
           "open": ["barista", "barista/Clean"]}
    return [
        _case("variant: met", "Focus.meet", "$b5", VARIANT, FIRST_V, save="v0"),
        _case("variant: the state", "Focus.withShape", "$st7", "$v0", None, save="vs0"),
        _case("variant: choose Brewing", "Focus.choose", "$vs0", VARIANT, 0, FIRST_V, save="vs1"),
        _get("variant: Tamp is gone: nothing of this tree hidden", "$vs1.shape.hidden", ["n10"]),
        _get("variant: folded by path, report by its name, the new Rinse as a new tree's", "$vs1.shape.folded",
             ["m22", "m23", "m25", "m28", "m30", "n2", "n3", "n5", "n8"]),
        _case("variant: not edited", "Focus.edited", "$vs1", VARIANT, FIRST_V, expect=False),
        _case("variant: an Update keeps Tamp, which this tree lacks", "Focus.update", "$vs1", VARIANT,
              save="vs2"),
        _get("variant: updated", "$vs2.views.0", upd),
        _case("variant: stored", "Focus.toStorage", "$vs2", VARIANT, {"shape": SAVED}, save="json"),
        _case("variant: read back", "Focus.fromStorage", "$json", save="back"),
        _get("variant: the stored shape keeps Tamp", "$back.shape",
             {k: v for k, v in upd.items() if k != "name"}),
        _case("variant: a stored shape met on BASE", "Focus.meet", {"$ref": "e"}, BASE, FIRST,
              {"hidden": ["barista/Brew/Tamp"], "folded": ["barista/report"], "open": ["barista/Brew/Rinse"]},
              save="m0"),
        _get("variant: met: Tamp hidden", "$m0.hidden", ["n10"]),
        _get("variant: met: report folded, the open Rinse open, Rinse~2 as first folds", "$m0.folded",
             ["n5", "n8"]),
        _case("variant: a node named by its own path isn't named by its name too", "Focus.meet", {"$ref": "e"},
              BASE, FIRST, {"hidden": ["old/report"], "folded": ["barista/report"], "open": []}, save="m1"),
        _get("variant: report folded, not hidden", "$m1.hidden", []),
        _case("storage: nothing stored", "Focus.fromStorage", None, expect=None),
        _case("storage: malformed parts left out", "Focus.fromStorage",
              '{"views": [{"name": "A", "hidden": "x"}, {"hidden": []}, 3], "active": 4}',
              expect={"views": [{"name": "A", "hidden": [], "folded": [], "open": []}], "active": None,
                      "shape": None}),
    ]


def _strip_cases():
    """The strip's parts, measured: All 40, four views 70 each (the chosen
    one, 1, saves 20 by its name cut), +N 30, the tail 60, gaps 2. Room for
    everything, then less and less: the last views go behind +N first, then
    the chosen name is cut, then All goes, then the chosen view; the view
    being named never goes."""
    w = {"gap": 2, "all": 40, "views": [70, 70, 70, 70], "cut": 20, "more": 30, "tail": 60}
    rows = [
        (400, 1, None, {"all": True, "views": [0, 1, 2, 3], "cut": False, "over": []}, "all fits"),
        (300, 1, None, {"all": True, "views": [0, 1], "cut": False, "over": [2, 3]}, "the last views go"),
        (200, 1, None, {"all": True, "views": [1], "cut": True, "over": [0, 2, 3]},
         "the chosen stays, its name cut"),
        (150, 1, None, {"all": False, "views": [1], "cut": True, "over": ["all", 0, 2, 3]}, "then All"),
        (100, 1, None, {"all": False, "views": [], "cut": False, "over": ["all", 0, 1, 2, 3]},
         "then the chosen"),
        (100, 1, 1, {"all": False, "views": [1], "cut": True, "over": ["all", 0, 2, 3]}, "named: it stays"),
        (150, None, None, {"all": True, "views": [], "cut": False, "over": [0, 1, 2, 3]}, "none chosen"),
    ]
    return [_case(f"strip: {what}", "View.stripFit", {**w, "room": room}, active, naming, expect=want)
            for room, active, naming, want, what in rows]


def views_vectors():
    return {"modules": {"Focus": str(STATIC / "focus.js"), "NamePath": str(STATIC / "namepath.js"),
                        "View": str(STATIC / "view.js")},
            "cases": [_case("empty", "Focus.empty", save="e")]
            + _namepath_cases() + _view_cases() + _strip_cases()}
