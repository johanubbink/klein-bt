"""The selection (``selection.js``), the inspector's ports (``view.js``) and
facts (``facts.js``), hand tables; a node's activity against the harness
Model.
"""
from unittest import mock

from klein import recording
from tests.make_vectors.reference import Model
from tests.make_vectors.scenarios import CHUNK_SIZE, STATIC, T0, build_named
from tests.make_vectors.store import store_cases, time_at_seq

# renderers.js's tooltip for a value it can't show (null: unset, or no JSON converter).
NO_VALUE_HINT = ("Either no value has been written, or its type has no JSON converter "
                 "(register one with BT::RegisterJsonDefinition<T>() to see it here).")


# The selection (selection.js), the inspector's ports (view.js) and facts
# (facts.js), by hand from docs/ui-rules.md §4 ("Double-click") and §5, and
# §3's inspector.
def _selection_cases():
    """The one selection: a click selects and remembers what it replaced, so
    the double-click it starts can put that back; any other selecting
    forgets it; clearing says whether there was anything to clear; a
    selection deferred to the next tree is taken once."""
    node = lambda uid: {"kind": "node", "uid": uid}          # noqa: E731
    key = {"kind": "key", "board": "MainTree", "key": "goal"}
    steps = [
        ("nothing at first", "get", [], None),
        ("nothing to clear", "clear", [], False),
        ("a click selects", "click", [node(4)], True),
        ("selected", "get", [], node(4)),
        ("a click on another", "click", [node(7)], True),
        ("its double-click puts the first back", "restore", [], True),
        ("the first is selected again", "get", [], node(4)),
        ("a second restore has nothing to put back", "restore", [], False),
        ("a click on the selected card changes nothing", "click", [node(4)], False),
        ("its double-click keeps it", "restore", [], False),
        ("still selected", "get", [], node(4)),
        ("a click from nothing", "clear", [], True),
        ("a click from nothing selects", "click", [node(9)], True),
        ("its double-click restores nothing selected", "restore", [], True),
        ("nothing selected", "get", [], None),
        ("a key", "select", [key], True),
        ("the same key again", "select", [dict(key)], False),
        ("a click after a key", "click", [node(4)], True),
        ("selecting otherwise forgets the click", "select", [node(5)], True),
        ("so a restore has nothing to put back", "restore", [], False),
        ("clear", "clear", [], True),
        ("cleared", "get", [], None),
        ("nothing deferred", "takeDeferred", [], None),
        ("a node for the next tree", "defer", [node(6)], "returns nothing"),
        ("is not selected yet", "get", [], None),
        ("taken once", "takeDeferred", [], node(6)),
        ("then forgotten", "takeDeferred", [], None),
    ]
    cases = [{"name": "selection: a store", "call": "KleinSelection.create", "save": "sel"}]
    cases += [{"name": f"selection: {what}", "call": f"$sel.{method}", "args": args,
               **({"save": "nothing"} if want == "returns nothing" else {"expect": want})}
              for what, method, args, want in steps]
    same = [("one node", node(3), node(3), True), ("two nodes", node(3), node(4), False),
            ("a node and a key", node(3), key, False), ("one key", key, dict(key), True),
            ("nothing and nothing", None, None, True), ("nothing and a node", None, node(3), False)]
    return cases + [{"name": f"selection: same, {what}", "call": "KleinSelection.same",
                     "args": [a, b], "expect": want} for what, a, b, want in same]


def _port_value_cases():
    """``portValues(node, boards)``: each port as written, the entry a
    ``{key}`` pointer (or ``{=}``) reaches by the node's binding for that
    port (so a key remapped to another board reads that board), and its
    value in ``boards`` when set; its direction, the binding's (``in``,
    ``out``, ``inout``), and the type its model declares. A literal, or a
    script naming keys, reaches no one entry and is an input."""
    def port(name, text, ref=None, value=None, has=False, dir="in", type=None):
        return {"port": name, "text": text, "ref": ref, "has": has, "value": value, "dir": dir,
                "type": type}

    def bound(name, board, key, dir="in", **typed):
        return {"port": name, "dir": dir, "board": board, "key": key, "at": [[0, 1]], **typed}

    goal = {"board": "MainTree", "key": "goal"}
    item = {"board": "MainTree", "key": "target_item"}
    boards = {"MainTree": {"goal": {"x": 1}, "target_item": "mug", "pos": None},
              "FetchItem::4": {"other": 1}}
    table = [
        ("a literal", {"speed": "0.35"}, [], boards, [port("speed", "0.35")]),
        ("a pointer resolved", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")], boards,
         [port("goal", "{goal}", goal, {"x": 1}, True)]),
        ("spaces round a pointer", {"goal": " {goal} "}, [bound("goal", "MainTree", "goal")],
         boards, [port("goal", " {goal} ", goal, {"x": 1}, True)]),
        ("a key not set", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")],
         {"MainTree": {}}, [port("goal", "{goal}", goal)]),
        ("no blackboard at all", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal")], None,
         [port("goal", "{goal}", goal)]),
        ("a key remapped to another board", {"object": "{item}"},
         [bound("object", "MainTree", "target_item")], boards,
         [port("object", "{item}", item, "mug", True)]),
        ("{=} names the port's own key, set to null", {"pos": "{=}"},
         [bound("pos", "MainTree", "pos", "out")], boards,
         [port("pos", "{=}", {"board": "MainTree", "key": "pos"}, None, True, "out")]),
        ("a bare = names the port's own key too", {"pos": "="},
         [bound("pos", "MainTree", "pos", "out")], boards,
         [port("pos", "=", {"board": "MainTree", "key": "pos"}, None, True, "out")]),
        ("a script reaches no one entry", {"_onSuccess": "held:=true"},
         [bound("_onSuccess", "MainTree", "held", "out")], boards,
         [port("_onSuccess", "held:=true")]),
        ("an inout pointer", {"goal": "{goal}"}, [bound("goal", "MainTree", "goal", "inout")],
         boards, [port("goal", "{goal}", goal, {"x": 1}, True, "inout")]),
        ("the type its model declares", {"goal": "{goal}"},
         [bound("goal", "MainTree", "goal", type="Pose2D")], boards,
         [port("goal", "{goal}", goal, {"x": 1}, True, type="Pose2D")]),
        ("in the order written", {"goal": "{goal}", "speed": "0.35"},
         [bound("goal", "MainTree", "goal")], boards,
         [port("goal", "{goal}", goal, {"x": 1}, True), port("speed", "0.35")]),
        ("no ports", {}, [], boards, []),
    ]
    return [{"name": f"portValues: {what}", "call": "KleinView.portValues",
             "args": [{"ports": ports, "bindings": bindings}, b], "expect": want}
            for what, ports, bindings, b, want in table]


def _facts_cases():
    """The inspector's facts line by hand (docs/ui-rules.md §3, "Inspector"):
    ``nodeFacts(recent, ivs, t, origin)`` for each lead (running, since
    before the kept start, an outcome after a run or in one tick, idle after
    a run, a halt, a one-tick outcome, an outcome before the kept start,
    never run; a minute-long run; times from the session's start) and the
    ✓ / ✕ counts over the whole window, past t too (the first interval's
    status is no change; none without intervals);
    ``keyFacts(tChange, count, origin)``; and ``keyKind(values)``, the
    value strip's kind."""
    S = 1_000_000

    def ch(t0, status):
        return {"t0": t0, "status": status}

    start = lambda status: ch(None, status)            # noqa: E731
    leads = [
        ("running", [start(0), ch(S, 1)], 3.3 * S, 0, "Running 2.3 s"),
        ("running since before the kept start", [start(1)], 5 * S, 0, "Running"),
        ("running a minute and more", [start(0), ch(S, 1)], 126 * S, 0, "Running 2:05"),
        ("failure after its run", [start(0), ch(S, 1), ch(1.4 * S, 3)], 2 * S, 0,
         "Failure after 400 ms"),
        ("success in one tick", [start(0), ch(2 * S, 2)], 3 * S, 0, "Success"),
        ("an outcome whose run began before the kept start", [start(1), ch(2 * S, 2)], 3 * S, 0,
         "Success"),
        ("idle after a success", [ch(S, 1), ch(2.1 * S, 2), ch(3 * S, 12)], 10 * S, 0,
         "Last run 1.1 s \u00b7 at 0:02.1"),
        ("idle after a halt", [start(0), ch(S, 1), ch(1.5 * S, 11)], 4 * S, 0,
         "Last run 500 ms \u00b7 at 0:01.5"),
        ("idle after a one-tick success", [ch(S, 13), ch(2 * S, 2), ch(2.5 * S, 12)], 4 * S, 0,
         "Last run at 0:02.0"),
        ("idle after a skip in one tick", [start(0), ch(2 * S, 4), ch(2.5 * S, 14)], 4 * S, 0,
         "Last run at 0:02.0"),
        ("idle, the outcome before the kept start", [start(2), ch(3 * S, 12)], 4 * S, 0,
         "Was Success"),
        ("never run", [start(0)], 4 * S, 0, "Not run"),
        ("times from the session's start", [start(0), ch(T0 + 140 * S, 1), ch(T0 + 141 * S, 2),
                                           ch(T0 + 142 * S, 12)], T0 + 150 * S, T0,
         "Last run 1.0 s \u00b7 at 2:21.0"),
    ]
    cases = [{"name": f"nodeFacts: {what}", "call": "KleinFacts.nodeFacts",
              "args": [recent, [], t, origin], "expect": {"lead": want, "ok": 0, "bad": 0}}
             for what, recent, t, origin, want in leads]
    ivs = [{"t0": 0, "t1": S, "status": 2}, {"t0": S, "t1": 2 * S, "status": 2},
           {"t0": 2 * S, "t1": 3 * S, "status": 1}, {"t0": 3 * S, "t1": 4 * S, "status": 3},
           {"t0": 4 * S, "t1": 5 * S, "status": 13}, {"t0": 5 * S, "t1": 6 * S, "status": 2}]
    cases += [{"name": "nodeFacts: counts over the whole window, past t too", "call": "KleinFacts.nodeFacts",
               "args": [[start(13)], [ivs[:4], ivs[4:]], 4.5 * S, 0],
               "expect": {"lead": "Was Failure", "ok": 2, "bad": 1}},
              {"name": "nodeFacts: no counts without intervals", "call": "KleinFacts.nodeFacts",
               "args": [[start(0)], None, 4.5 * S, 0], "expect": {"lead": "Not run", "ok": None, "bad": None}}]
    keys = [("never changed", None, 0, 0, {"lead": "Unchanged", "count": ""}),
            ("changed, counted", 140 * S, 23, 0, {"lead": "Changed at 2:20.0", "count": "23 changes"}),
            ("one change, from the session's start", T0 + 5 * S, 1, T0,
             {"lead": "Changed at 0:05.0", "count": "1 change"}),
            ("many", 0, 12_345, 0, {"lead": "Changed at 0:00.0", "count": "12.3k changes"})]
    cases += [{"name": f"keyFacts: {what}", "call": "KleinFacts.keyFacts", "args": [t, n, origin],
               "expect": want} for what, t, n, origin, want in keys]
    kinds = [("numbers, one unset", [1, 2.5, None], "number"), ("strings", ["a", "b"], "enum"),
             ("booleans", [True, False], "enum"), ("numbers and a string", [1, "b"], "enum"),
             ("a struct", [{"x": 1}, None], "object"), ("an array", [[1, 2]], "object"),
             ("all unset", [None], "enum")]
    return cases + [{"name": f"keyKind: {what}", "call": "KleinFacts.keyKind", "args": [values],
                     "expect": want} for what, values, want in kinds]


def _sections_cases():
    """The inspector's sections (sections.js) by hand: ``describe(world,
    subject, width, only)`` for a node and a key with no recording shown
    (each section's data in the panel's order, the activity hidden: null),
    the root with no ports (no type, ports hidden), a node's ports grouped
    into inputs (inout among them) and outputs, a group with none left out,
    ``only`` picking sections; and ``render`` escaping every robot-supplied
    string, a port named as its key showing the key alone."""
    goal = {"x": 1}
    world = {"rec": None, "pos": None, "boards": {"MainTree": {"goal": goal, "plan": "p1"}},
             "status": {"4": {"status": "RUNNING", "from": None}}}
    move = {"uid": 4, "name": "MoveTo", "type": "MoveBase", "category": "Action",
            "ports": {"goal": "{goal}", "speed": "0.35", "path": "{plan}", "pose": "{pose}"},
            "bindings": [{"port": p, "dir": d, "board": "MainTree", "key": k, "at": [[0, 1]], **typed}
                         for p, d, k, typed in (("goal", "in", "goal", {"type": "Pose"}),
                                                ("path", "out", "plan", {}),
                                                ("pose", "inout", "pose", {"type": "double"}))]}
    node = {"kind": "node", "data": move, "steps": [False, False],
            "path": [{"uid": 0, "name": "Root"}, {"uid": 2, "name": "Fetch"}]}
    root = {"kind": "node", "data": {"uid": 0, "name": "Root", "type": "Root", "ports": {}, "bindings": []},
            "steps": [False, False], "path": []}
    writer = {"uid": 4, "name": "MoveTo", "category": "Action", "type": "MoveBase"}
    reader = {"uid": 7, "name": "Look", "category": "Condition", "type": "Look"}
    key = {"kind": "key", "board": "MainTree", "key": "goal", "label": "MainTree", "steps": [True, False],
           "writers": [writer], "readers": [reader]}
    unset = {**key, "key": "pose", "writers": [], "readers": []}
    look = {"kind": "node", "data": {**move, "ports": {"speed": "0.35"}, "bindings": []},
            "steps": [False, False], "path": []}
    # A key with no value says what the Blackboard panel says, and why on hover.
    inputs = [{"port": "goal", "board": "MainTree", "key": "goal", "value": '{"x":1}',
               "missing": False, "title": "type: Pose"},
              {"port": "speed", "literal": "0.35"},
              {"port": "pose", "board": "MainTree", "key": "pose", "value": "(not shown)",
               "missing": True, "title": NO_VALUE_HINT + "\ntype: double"}]
    ports = {"inputs": inputs, "outputs": [{"port": "path", "board": "MainTree", "key": "plan",
                                            "value": "p1", "missing": False, "title": ""}]}
    table = [
        ("a node", node, None, [
            {"id": "where", "data": {"path": node["path"], "type": "MoveBase"}},
            {"id": "activity", "data": None},
            {"id": "ports", "data": ports}]),
        ("the root, named as its type, with no ports", root, None, [
            {"id": "where", "data": {"path": [], "type": ""}},
            {"id": "activity", "data": None}, {"id": "ports", "data": None}]),
        ("a key, its writer running, its reader idle", key, None, [
            {"id": "key", "data": {"value": '{"x":1}', "missing": False,
                                   "detail": [[None, '{\n  "x": 1\n}']]}},
            {"id": "activity", "data": None},
            {"id": "links", "data": {"writers": [{**writer, "status": "RUNNING", "from": None}],
                                     "readers": [{**reader, "status": "IDLE", "from": None}]}}]),
        ("a key not set", unset, ["key"], [
            {"id": "key", "data": {"value": "(not shown)", "missing": True, "detail": []}}]),
        ("only the ports, no outputs", look, ["ports"], [
            {"id": "ports", "data": {"inputs": [{"port": "speed", "literal": "0.35"}]}}]),
    ]
    cases = [{"name": f"sections: {what}", "call": "KleinSections.describe",
              "args": [world, subject, 0, *([only] if only else [])], "expect": want}
             for what, subject, only, want in table]
    marked = [
        ("a path's names and a type", "node", "where",
         {"path": [{"uid": 1, "name": "<b>"}, {"uid": 2, "name": "a&b"}], "type": '"T"'},
         '<nav id="insp-path" aria-label="Path"><button type="button" data-uid="1">&lt;b&gt;</button>'
         ' <span class="insp-slash">/</span> <button type="button" data-uid="2">a&amp;b</button></nav>'
         '<span id="insp-type">&quot;T&quot;</span>'),
        ("ports: a name, a key, a value, missing, a literal; one named as its key", "node", "ports",
         {"inputs": [{"port": "<p>", "board": "<b>", "key": "<k>", "value": "a<b",
                      "missing": False, "title": ""},
                     {"port": "<k>", "board": "B", "key": "<k>", "value": "(not shown)",
                      "missing": True, "title": "why<\ntype: T&"},
                     {"port": "s", "literal": "x&y"}],
          "outputs": [{"port": "o", "board": "B", "key": "o", "value": "1", "missing": False,
                       "title": "type: int"}]},
         '<span class="insp-label">Inputs</span><div class="insp-ports">'
         '<div class="insp-port"><div class="insp-port-name">&lt;p&gt; <button type="button" class="insp-key" '
         'data-board="&lt;b&gt;" data-key="&lt;k&gt;">{&lt;k&gt;}</button></div>'
         '<div class="insp-port-value" data-port="&lt;p&gt;" data-value="a&lt;b">a&lt;b</div></div>'
         '<div class="insp-port"><div class="insp-port-name"><button type="button" class="insp-key" '
         'data-board="B" data-key="&lt;k&gt;">{&lt;k&gt;}</button></div>'
         '<div class="insp-port-value insp-unset" data-port="&lt;k&gt;" title="why&lt;\ntype: T&amp;">'
         '(not shown)</div></div>'
         '<div class="insp-port"><div class="insp-port-name">s</div>'
         '<div class="insp-port-value insp-literal" data-port="s">x&amp;y</div></div></div>'
         '<span class="insp-label">Outputs</span><div class="insp-ports">'
         '<div class="insp-port"><div class="insp-port-name"><button type="button" class="insp-key" '
         'data-board="B" data-key="o">{o}</button></div>'
         '<div class="insp-port-value" data-port="o" data-value="1" title="type: int">1</div></div></div>'),
        ("a value and its detail", "key", "key",
         {"value": "<b>", "missing": False, "detail": [["<l>", "x&y"], [None, "{\"<\": 1}"]]},
         '<div id="insp-value">&lt;b&gt;</div><dl id="insp-detail"><dt>&lt;l&gt;</dt><dd>x&amp;y</dd>'
         '<dd class="insp-block">{&quot;&lt;&quot;: 1}</dd></dl>'),
    ]
    return cases + [{"name": f"sections: render escapes {what}", "call": "KleinSections.render",
                     "args": [kind, id_, data], "expect": want} for what, kind, id_, data, want in marked]


def _node_activity_cases():
    """``nodeActivity(rec, pos, uid, t0, t1, maxRecords)``'s facts on
    ``build_named`` (eviction, a restart, a swap, duplicate timestamps), for
    every uid at every other cursor seq of every segment, with a window
    ending past the cursor: as the reference Model's ``node_facts``, the
    segments of one tree joined. Too many records in the window: no
    counts."""
    rec, frames = build_named()
    model = Model(rec.debug_dump())
    cases = store_cases("facts", frames)
    for s in rec.segments:
        seg, _records = model.segments[s.id]
        for seq in range(seg["start_seq"], seg["head_seq"] + 1, 2):
            t = time_at_seq(s, seq) + 1
            t0, t1 = t - 3000, t + 500
            pos = {"seg": s.id, "seq": seq, "t": t, "live": False}
            for uid in s.layout.uids:
                name = f"facts s{s.id} seq {seq} uid {uid}"
                cases += [{"name": name, "call": "KleinFacts.nodeActivity",
                           "args": [{"$ref": "facts_rec"}, pos, uid, t0, t1, 100_000], "save": "act"},
                          {"name": f"{name}: facts", "get": "$act.facts",
                           "expect": model.node_facts(s.id, uid, seq, t, t0, t1)}]
    s = rec.segments[-1]
    pos = {"seg": s.id, "seq": s.head_seq, "t": rec.head, "live": False}
    cases += [{"name": "facts: too many records", "call": "KleinFacts.nodeActivity",
               "args": [{"$ref": "facts_rec"}, pos, s.layout.uids[0], rec.head - 3000, rec.head, 0],
               "save": "act"},
              {"name": "facts: too many records: no counts", "get": "$act.facts.ok", "expect": None}]
    return cases


def inspector_vectors():
    """The selection, the inspector's ports, facts and sections, each a
    hand table; a node's facts on a recording, against the reference Model."""
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        activity = _node_activity_cases()
    return {"modules": {"KleinSelection": str(STATIC / "selection.js"),
                        "KleinRecording": str(STATIC / "recording.js"),
                        "KleinView": str(STATIC / "view.js"),
                        "KleinFacts": str(STATIC / "facts.js"),
                        "KleinSections": str(STATIC / "sections.js")},
            "cases": _selection_cases() + _port_value_cases() + _facts_cases() + _sections_cases() + activity}
