"""The search field's matcher and list (``search.js``, ``findlist.js``), a hand
table.
"""
from tests.make_vectors.scenarios import STATIC


# The nested mock's names, in tree order (MoveTo's type differs from its
# name), and two keys: what search.js ranks.
SEARCH_NODES = [
    (1, "fetch"), (2, "BatteryOk"), (3, "getItem"), (4, "FetchItem"), (5, "fetchSteps"),
    (6, "MoveTo"), (7, "pickUp"), (8, "GraspItem"), (9, "grasp"), (10, "OpenGripper"),
    (11, "grip"), (12, "CloseGripper"), (13, "regripTimeout"), (14, "Regrip"),
    (15, "retrySuction"), (16, "SuctionPick"), (17, "Sequence")]
SEARCH_KEYS = [{"board": "FetchMission", "key": "held"},
               {"board": "GraspItem", "key": "grip_force"}]


def _fuzzy_cases():
    """``fuzzy``: where a match lands (word starts, humps, after a separator,
    a run beating an earlier start), smart case, and what finds nothing."""
    found = [("cg", "CloseGripper", [0, 5]), ("fs", "fetchSteps", [0, 5]),
             ("grip", "OpenGripper", [4, 5, 6, 7]), ("suc", "retrySuction", [5, 6, 7]),
             ("ok", "BatteryOk", [7, 8]), ("Grip", "OpenGripper", [4, 5, 6, 7]),
             ("grip", "GRIP", [0, 1, 2, 3]), ("ri", "Regrip", [3, 4]), ("o", "door_open", [5])]
    cases = []
    for i, (q, text, pos) in enumerate(found):
        cases += [{"name": f"fuzzy {q!r} in {text!r}", "call": "KleinSearch.fuzzy",
                   "args": [q, text], "save": f"f{i}"},
                  {"name": f"fuzzy {q!r} in {text!r}: positions", "get": f"$f{i}.pos",
                   "expect": pos}]
    misses = [("Grip", "grip", "an upper case letter matches case"),
              ("zzz", "fetch", "no subsequence"), ("suc", "Sequence", "below the cut-off"),
              ("gripper", "grip", "longer than the text"), ("", "grip", "an empty query")]
    cases += [{"name": f"fuzzy {q!r} in {text!r}: {why}", "call": "KleinSearch.fuzzy",
               "args": [q, text], "expect": None} for q, text, why in misses]
    return cases + [{"name": "fuzzy: equal text scores 2 a character", "call": "KleinSearch.fuzzy",
                     "args": ["grip", "grip"], "expect": {"score": 8, "pos": [0, 1, 2, 3]}}]


def _ranked_cases(name, query, uids, keys=()):
    """``searchAll`` for one query: its total, then each node's and key's
    place in the ranking."""
    nodes = [{"uid": uid, "name": n, "type": "Inverter" if uid == 6 else n} for uid, n in SEARCH_NODES]
    state = {"11": {"status": "FAILURE"}, "13": {"status": "FAILURE"},
             "14": {"status": "IDLE", "from": "FAILURE"}, "9": {"status": "RUNNING"}}
    out = [{"name": f"searchAll {name}", "call": "KleinSearch.searchAll",
            "args": [nodes, SEARCH_KEYS, query, state], "save": name},
           {"name": f"searchAll {name}: total", "get": f"${name}.total",
            "expect": len(uids) + len(keys)}]
    out += [{"name": f"searchAll {name}: node {i}", "get": f"${name}.nodes.{i}.uid", "expect": uid}
            for i, uid in enumerate(uids)]
    return out + [{"name": f"searchAll {name}: key {i}", "get": f"${name}.keys.{i}.key", "expect": key}
                  for i, key in enumerate(keys)]


def search_vectors():
    """``search.js`` by hand: ``fuzzy`` (above); ``parse``; ``searchAll``
    ranks nodes by score (ties in tree order) then keys, ``is:<status>``
    keeps the nodes with that status at the cursor (a "was X" too) and no
    key, a type matches when the name doesn't; ``nameFilter`` keeps a node
    whose name or subtree name matches, and filters nothing without a term;
    ``KleinRecording.searchNodes`` lists what a tree gives it; findlist.js's
    ``stepShown`` moves ↑ / ↓ only through the rows the list shows."""
    cases = _fuzzy_cases()
    cases.append({"name": "parse: one prefix, any case, and the terms", "call": "KleinSearch.parse",
                  "args": [" is:Fail  open grip "],
                  "expect": {"terms": ["open", "grip"], "status": "FAIL"}})
    for name, query, uids, keys in [
            ("grip", "grip", [11, 10, 12, 14, 13], ["grip_force"]),
            ("g: word starts first", "g", [11, 9, 3, 8, 10, 12], ["grip_force"]),
            ("two terms", "open grip", [10], []), ("is:failure", "is:failure", [11, 13, 14], []),
            ("is:FAIL with a term", "is:FAIL grip", [11, 14, 13], []), ("is:run", "IS:run", [9], []),
            ("by type", "inverter", [6], []), ("nothing", "zzz", [], []), ("empty", "  ", [], [])]:
        cases += _ranked_cases(name, query, uids, keys)
    cases += [{"name": "searchAll: two terms underline both", "get": "$two terms.nodes.0.pos",
               "expect": [0, 1, 2, 3, 4, 5, 6, 7]},
              {"name": "searchAll: a type match underlines nothing", "get": "$by type.nodes.0.pos",
               "expect": []}]
    for query, name, subtree, want in [("door", "OpenDoor", "Main", True),
                                       ("door", "Unlock", "DoorClosed", True),
                                       ("Door", "opendoor", "Main", False),
                                       ("pick lock", "PickLock", "Unlock", True),
                                       ("zzz", "PickLock", "Unlock", False)]:
        cases += [{"name": f"nameFilter {query!r}", "call": "KleinSearch.nameFilter",
                   "args": [query], "save": f"filter {query}"},
                  {"name": f"nameFilter {query!r} on {name}/{subtree}", "call": f"$filter {query}",
                   "args": [name, subtree], "expect": want}]
    cases += [{"name": f"nameFilter {q!r} filters nothing", "call": "KleinSearch.nameFilter",
               "args": [q], "expect": None} for q in ("", "is:failure")]
    # What it searches of a tree: its nodes with a uid, in tree order, each
    # with the subtree it is in (a SubTree node opens its own).
    leaf = lambda uid, name, kind: {"id": f"n{uid}", "uid": uid, "name": name,        # noqa: E731
                                    "type": kind, "category": "Action", "children": []}
    grab = {**leaf(2, "Grab", "SubTree"), "category": "SubTree", "is_subtree_root": True,
            "children": [leaf(3, "Close", "CloseGripper")]}
    tree = {"id": "n1", "uid": 1, "name": "Main", "root_tree_id": "Fetch", "type": "Sequence",
            "category": "Control", "children": [grab, {**leaf(4, "x", "Nameless"), "uid": None},
                                                leaf(5, "Go", "MoveTo")]}
    row = lambda uid, name, kind, cat, sub: {"uid": uid, "name": name, "type": kind,  # noqa: E731
                                             "category": cat, "subtree": sub}
    cases.append({"name": "searchNodes: tree order, uids only, each in its subtree",
                  "call": "KleinRecording.searchNodes", "args": [tree],
                  "expect": [row(1, "Main", "Sequence", "Control", "Fetch"),
                             row(2, "Grab", "SubTree", "SubTree", "Grab"),
                             row(3, "Close", "CloseGripper", "Action", "Grab"),
                             row(5, "Go", "MoveTo", "Action", "Fetch")]})
    cases += [{"name": f"marked {text!r} at {pos}", "call": "KleinFindList.marked", "args": [text, pos],
               "expect": want} for text, pos, want in [
                   ("OpenDoor", [4, 5, 6, 7], "Open<mark>Door</mark>"),
                   ("a<b", [0, 2], "<mark>a</mark>&lt;<mark>b</mark>"), ("grip", [], "grip")]]
    # ↑ / ↓ in the list: only through the rows it shows, 50 a group.
    few, many = _results(3, 2), _results(60, 55)        # shown: 0-49, then 60-109
    for what, results, active, step, opening, want in [
            ("down from the last wraps", few, 4, 1, False, 0), ("up from the first wraps", few, 0, -1, False, 4),
            ("opening keeps the active row", few, 2, 1, True, 2),
            ("down past the nodes shown, to the keys", many, 49, 1, False, 60),
            ("up from the first key shown", many, 60, -1, False, 49),
            ("down from the last shown wraps", many, 109, 1, False, 0),
            ("up from the first wraps to the last shown", many, 0, -1, False, 109),
            ("opening on a row not shown takes the next shown", many, 55, -1, True, 60),
            ("down from a row not shown", many, 55, 1, False, 60),
            ("up from a row not shown", many, 55, -1, False, 49),
            ("nothing to step to", _results(0, 0), 0, 1, False, 0)]:
        cases.append({"name": f"stepShown: {what}", "call": "KleinFindList.stepShown",
                      "args": [results, active, step, opening], "expect": want})
    return {"modules": {"KleinSearch": str(STATIC / "search.js"),
                        "KleinRecording": str(STATIC / "recording.js"),
                        "KleinFindList": str(STATIC / "findlist.js")}, "cases": cases}


def _results(nodes, keys):
    """searchAll's {nodes, keys} with this many of each (only the counts count)."""
    return {"nodes": [{"uid": i} for i in range(nodes)], "keys": [{"key": f"k{i}"} for i in range(keys)]}
