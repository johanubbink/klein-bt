"""Unit tests for klein.layout: ``parse_layout`` of a FULLTREE XML into the
dashboard's tree (subtree unrolling, uids and ids, ports and their blackboard
bindings, node categories, and the blackboards to ask for)."""
import re
import unittest
from pathlib import Path

from klein import btlog, layout, mock_robot
from klein.layout import parse_layout
from tests.helpers import (INFERRED_DUMP, INFERRED_XML, MODEL_LESS_XML, collect_ids,
                           collect_uids, nodes)


def _find(node, uid):
    if node.get("uid") == uid:
        return node
    for child in node.get("children", []):
        hit = _find(child, uid)
        if hit is not None:
            return hit
    return None


class LayoutTest(unittest.TestCase):
    def test_crossdoor_unrolls_with_unique_string_ids(self):
        parsed = parse_layout(mock_robot.CROSSDOOR.xml, 1)
        self.assertEqual(parsed.tree["root_tree_id"], "MainTree")
        uids = collect_uids(parsed.tree)
        self.assertEqual(parsed.uids, sorted(mock_robot.CROSSDOOR.uids))
        self.assertEqual(sorted(uids), parsed.uids)
        self.assertEqual(len(uids), parsed.node_count)  # every node got a stable id + uid
        ids = collect_ids(parsed.tree)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(isinstance(i, str) for i in ids))
        # The BLACKBOARD request's argument frame: every board, in tree order.
        self.assertEqual(parsed.blackboard_request, b"MainTree;DoorClosed::7")

    def test_each_generation_gets_its_own_node_ids(self):
        # Ids that restarted per tree would let the dashboard's keyed join match
        # a new tree's nodes onto the old tree's cards, keeping the old labels.
        # The gateway parses each handshake's new tree with the next generation.
        first = set(collect_ids(parse_layout(mock_robot.CROSSDOOR.xml, 1).tree))
        second = set(collect_ids(parse_layout(MODEL_LESS_XML, 2).tree))
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(first & second, set())

    def test_root_tree_selection(self):
        two_blocks = ('<BehaviorTree ID="First"><Action _uid="1"/></BehaviorTree>'
                      '<BehaviorTree ID="Second"><Action _uid="2"/></BehaviorTree></root>')
        cases = [
            ("main_tree_to_execute honoured",
             '<root BTCPP_format="4" main_tree_to_execute="Second">' + two_blocks, "Second"),
            ("first block without entrypoint", '<root BTCPP_format="4">' + two_blocks, "First"),
            ("missing entrypoint falls back to first",
             '<root BTCPP_format="4" main_tree_to_execute="Nope">'
             '<BehaviorTree ID="First"><Action _uid="1"/></BehaviorTree></root>', "First"),
        ]
        for label, xml, expected in cases:
            with self.subTest(label):
                self.assertEqual(parse_layout(xml, 1).tree["root_tree_id"], expected)

    def test_unusable_xml_raises(self):
        cases = [
            ("no BehaviorTree", '<root BTCPP_format="4"></root>'),
            ("empty BehaviorTree",
             '<root BTCPP_format="4"><BehaviorTree ID="X"></BehaviorTree></root>'),
        ]
        for label, xml in cases:
            with self.subTest(label), self.assertRaises(ValueError):
                parse_layout(xml, 1)

    def test_subtree_stitched_in_place(self):
        tree = parse_layout(mock_robot.CROSSDOOR.xml, 1).tree
        subtree_ref = _find(tree, 7)                    # <SubTree ID="DoorClosed" _uid="7"/>
        self.assertTrue(subtree_ref["is_subtree_root"])
        self.assertEqual(subtree_ref["subtree_id"], "DoorClosed")
        self.assertEqual(subtree_ref["category"], "SubTree")
        # its single child is the DoorClosed definition root (Fallback "tryOpen" _uid="8")
        self.assertEqual(subtree_ref["children"][0]["uid"], 8)
        # FULLTREE writes one <BehaviorTree> per *instance*, sharing the ID:
        # each SubTree takes the block whose _fullpath is its own, wherever it
        # is listed. Without _fullpath (hand-written XML), with a block path
        # that differs from its reference's (a name equal to the ID: the node
        # path gets "::uid", the block's doesn't), or with one two blocks
        # share (BT.CPP before 4.8.4 let two instances share a name), the n-th
        # reference of an ID takes the n-th block of that ID (BT.CPP lists them
        # in creation order), and a lone definition serves every reference.
        swapped = re.sub(r'(<BehaviorTree ID="Nav" _fullpath="Nav::)([25])',
                         lambda m: m[1] + {"2": "5", "5": "2"}[m[2]], REPEATED_SUBTREE_XML)
        no_paths = re.sub(r' _fullpath="[^"]*"', "", REPEATED_SUBTREE_XML)
        name_is_id = re.sub(r'(<BehaviorTree ID="Nav" _fullpath=")Nav::2"', r'\1Nav"',
                            REPEATED_SUBTREE_XML)
        shared_path = re.sub(r'"Nav::[25]"', '"nav"', REPEATED_SUBTREE_XML)
        one_definition = re.sub(r'(?s)  <BehaviorTree ID="Nav" _fullpath="Nav::5">.*?'
                                r'</BehaviorTree>\n', "", REPEATED_SUBTREE_XML)
        cases = [
            ("by _fullpath", REPEATED_SUBTREE_XML, {2: 3, 5: 6}, [1, 2, 3, 4, 5, 6, 7]),
            ("by _fullpath, not order", swapped, {2: 6, 5: 3}, [1, 2, 6, 7, 5, 3, 4]),
            ("by order without _fullpath", no_paths, {2: 3, 5: 6}, [1, 2, 3, 4, 5, 6, 7]),
            ("by order on a name equal to the ID", name_is_id, {2: 3, 5: 6},
             [1, 2, 3, 4, 5, 6, 7]),
            ("by order on a shared _fullpath", shared_path, {2: 3, 5: 6},
             [1, 2, 3, 4, 5, 6, 7]),
            ("one definition, two references", one_definition, {2: 3, 5: 3},
             [1, 2, 3, 4, 5, 3, 4]),
        ]
        for label, xml, child_of, uids in cases:
            with self.subTest(label):
                parsed = parse_layout(xml, 1)
                for ref, child in child_of.items():
                    self.assertEqual(_find(parsed.tree, ref)["children"][0]["uid"], child)
                self.assertEqual(collect_uids(parsed.tree), uids)

    def test_a_nodes_uid_is_its_uid_attribute(self):
        # _uid, else uid, as an int; ID is a subtree's *name*, never its uid.
        cases = [('_uid="5"', 5), ('uid="7"', 7), ('ID="PickSub"', None), ('ID="PickSub" _uid="4"', 4),
                 ('_uid="abc"', None), ("", None)]
        tree = parse_layout('<root BTCPP_format="4" main_tree_to_execute="A"><BehaviorTree ID="A">'
                            '<Sequence _uid="1">' + "".join(f"<Action {a}/>" for a, _ in cases)
                            + "</Sequence></BehaviorTree></root>", 1).tree
        self.assertEqual([child["uid"] for child in tree["children"]], [uid for _, uid in cases])

    def test_cyclic_subtree_terminates(self):
        xml = ('<root BTCPP_format="4" main_tree_to_execute="A">'
               '<BehaviorTree ID="A"><SubTree ID="A" _uid="1"/></BehaviorTree></root>')
        top = parse_layout(xml, 1).tree                 # must not recurse forever
        self.assertTrue(top["is_subtree_root"])
        # expanded exactly once; the cycle guard stops the inner copy from expanding
        self.assertEqual(top["children"][0]["children"], [])


class PortsTest(unittest.TestCase):
    """Ports ride along with the layout so the dashboard can draw them."""

    def test_ports_ride_along_as_written(self):
        tree = parse_layout(mock_robot.CROSSDOOR.xml, 1).tree
        cases = [
            (2, {"code": "door_open:=false"}),           # <Script code="door_open:=false"/>
            (10, {"num_attempts": "5"}),                 # <RetryUntilSuccessful num_attempts="5"/>
            (1, {}),                                     # name + _uid only
            (9, {}),                                     # inside a subtree, still bare
            # A <SubTree>'s remapping is the author's writing, so it shows; ID
            # and _fullpath are how klein stitches and names the instance.
            (7, {"door_open": "{door_open}"}),
            # Both ends of the scripting-hook family, as the mock publishes them.
            (6, {"_skipIf": "door_open"}),
            (11, {"_onSuccess": "lock_status:='picked'"}),
        ]
        for uid, expected in cases:
            with self.subTest(uid=uid):
                self.assertEqual(_find(tree, uid)["ports"], expected)
        subtree_ref = _find(tree, 7)
        self.assertEqual(subtree_ref["subtree_id"], "DoorClosed")
        self.assertEqual(subtree_ref["board"], "DoorClosed::7")
        inline = [
            ("document order",
             '<Switch2 name="pick" _uid="1" variable="{mode}" case_1="GO" case_2="STOP"/>',
             [("variable", "{mode}"), ("case_1", "GO"), ("case_2", "STOP")]),
            # _skipIf and friends are written by the tree author, unlike _uid.
            ("scripting hook",
             '<Wait name="hold" _uid="1" _skipIf="done" msec="500"/>',
             [("_skipIf", "done"), ("msec", "500")]),
        ]
        for label, node, expected in inline:
            with self.subTest(label):
                tree = parse_layout(
                    '<root BTCPP_format="4" main_tree_to_execute="A"><BehaviorTree ID="A">'
                    + node + '</BehaviorTree></root>', 1).tree
                self.assertEqual(list(tree["ports"].items()), expected)

    def bindings(self, xml, boards=None):
        """``{uid: [(port, dir, board, key)]}`` for every node with a binding,
        the layout inferred from the first dump ``boards`` if given."""
        tree = parse_layout(xml, 1, boards=boards).tree
        found = {}

        def walk(node):
            if node["bindings"]:
                found[node["uid"]] = [(b["port"], b["dir"], b["board"], b["key"])
                                      for b in node["bindings"]]
            for child in node["children"]:
                walk(child)
        walk(tree)
        return found

    def test_bindings_resolve_to_the_board_holding_the_key(self):
        # References below are BehaviorTree.CPP files. The directions come from
        # each model's input_port/output_port/inout_port (xml_parsing.cpp :: addNodeModelToXML).
        t11 = (Path(__file__).parents[1] / "fixtures" / "t11_filelogger2.btlog").read_bytes()
        cases = {
            "crossdoor (mock)": (mock_robot.CROSSDOOR.xml, {
                # Script code: `x:=` writes x (script_node.h :: loadExecutor, operators.hpp :: ExprAssignment).
                2: [("code", "out", "MainTree", "door_open")],
                3: [("pos", "out", "MainTree", "robot_position")],
                # A hook reads its bare names on the node's own board (bt_factory.cpp :: instantiateTreeNode).
                6: [("_skipIf", "in", "MainTree", "door_open")],
                # A {key} remap names the parent's key (xml_parsing.cpp :: recursivelyCreateSubtree);
                # nothing inside writes or reads it, so the direction is unknown.
                7: [("door_open", "inout", "MainTree", "door_open")],
                # Not remapped: created on the subtree's own board (Blackboard::createEntryImpl).
                11: [("_onSuccess", "out", "DoorClosed::7", "lock_status")],
                # speed="0.35", timeout_ms="2500" are literals: no entry.
                13: [("goal", "in", "MainTree", "goal")],
            }),
            "patrol (mock)": (mock_robot.PATROL.xml, {
                # The remap's direction is what the subtree does with it: MoveTo reads.
                3: [("waypoint", "in", "PatrolTree", "next_waypoint")],
                # {waypoint} is remapped, so it lives on the parent (Blackboard::createEntryImpl).
                5: [("goal", "in", "PatrolTree", "next_waypoint")],
                # dwell_msec="1500" on the SubTree is a literal stored on the
                # subtree's board (recursivelyCreateSubtree), and found there first
                # (Blackboard::getEntry).
                6: [("msec", "in", "VisitWaypoints::3", "dwell_msec")],
            }),
            "nested (mock)": (mock_robot.NESTED.xml, {
                # Remapped twice: GraspItem's {object} is FetchItem's {item},
                # which is the root's {target_item}, so the reads land there.
                4: [("item", "in", "FetchMission", "target_item")],
                # Not remapped: FetchItem's own board.
                6: [("goal", "in", "FetchItem::4", "shelf")],
                8: [("object", "in", "FetchMission", "target_item")],
                # The hook writes a key GraspItem doesn't remap: its own board,
                # named by the nested instance path (recursivelyCreateSubtree).
                12: [("object", "in", "FetchMission", "target_item"),
                     ("_onSuccess", "out", "FetchItem::4/GraspItem::8", "held")],
                14: [("object", "in", "FetchMission", "target_item")],
                16: [("object", "in", "FetchMission", "target_item")],
                18: [("item", "in", "FetchMission", "target_item")],
                20: [("item", "in", "FetchMission", "target_item")],
            }),
            "t11 (real FULLTREE)": (btlog.read_btlog(t11).xml, {
                2: [("code", "out", "MainTree", "door_open")],
                3: [("pos", "out", "MainTree", "pos_2D"),
                    ("vec_double", "out", "MainTree", "doubles"),
                    ("vec_string", "out", "MainTree", "strings"),
                    ("waypoints", "out", "MainTree", "waypoints")],
                # The inner _onSuccess writes door_open, so the remap is out.
                7: [("door_open", "out", "MainTree", "door_open")],
                8: [("_onSuccess", "out", "MainTree", "door_open")],
            }),
            "remap kinds": (REMAP_KINDS_XML, {
                2: [("code", "out", "Main", k) for k in ("a", "b", "c", "root_k", "target", "speed")],
                3: [("x", "inout", "Main", "a")],
                # x := x + 1 reads and writes; x is remapped to {a}.
                5: [("code", "inout", "Main", "a"),
                    # _autoremap sends b to the parent (Blackboard::getEntry, createEntryImpl)...
                    ("code", "inout", "Main", "b"),
                    # ...but never a private key (blackboard.cpp :: IsPrivateKey).
                    ("code", "out", "Inner::3", "_p"),
                    ("code", "out", "Main", "lit2"),
                    # A literal port stays local even with _autoremap (recursivelyCreateSubtree).
                    ("code", "in", "Inner::3", "lit")],
                # `=` assigns; `==` compares (script_tokenizer.cpp matchTwoCharOp).
                6: [("code", "out", "Main", "c"), ("code", "in", "Inner::3", "num"),
                    ("_skipIf", "in", "Main", "b")],
                # {@k} goes to the root board (Blackboard::getEntry); {=} is {port}
                # (recursivelyCreateSubtree); z="=" is a literal on a SubTree.
                7: [("w", "out", "Main", "root_k"), ("y", "out", "Main", "y")],
                9: [("code", "out", "Main", "y"), ("code", "out", "Main", "root_k"),
                    ("code", "out", "Main", "g"), ("code", "out", "Inner2::7", "target"),
                    ("code", "out", "Inner2::7", "speed")],
                # {=} and = on an ordinary node are the port's own name
                # (TreeNode::getRemappedKey); label="plain" is a literal.
                10: [("target", "in", "Inner2::7", "target"),
                     ("speed", "in", "Inner2::7", "speed"),
                     ("note", "out", "Main", "g")],
                # output_key holds a key name (set_blackboard_node.h tick).
                11: [("output_key", "out", "Main", "sb"), ("value", "in", "Main", "a")],
            }),
            "hooks and key-name ports": (HOOKS_XML, {
                2: [("code", "out", "Main", k) for k in ("k", "e", "u", "f1", "f2")],
                # A SubTree's hooks run on the parent's board: they go into its
                # config, whose blackboard is the parent's (XMLParser::PImpl::createNodeFromXML).
                3: [("_skipIf", "in", "Main", "k"), ("_while", "in", "Main", "k"),
                    ("_onSuccess", "out", "Main", "done")],
                4: [("code", "out", "S::3", "inner")],
                5: [("code", "in", "Main", "k")],
                6: [("if", "in", "Main", "e")],           # else="FAILURE" is a literal
                7: [("_failureIf", "in", "Main", "f1"), ("_successIf", "in", "Main", "f2"),
                    ("_onHalted", "out", "Main", "hh"), ("_onFailure", "out", "Main", "ff"),
                    ("_post", "out", "Main", "pp")],
                # Plain key names (unset_blackboard_node.h, updated_action.cpp,
                # updated_decorator.cpp).
                8: [("key", "out", "Main", "u")],
                10: [("entry", "in", "Main", "k")],
                11: [("entry", "in", "Main", "e")],
                15: [("entry", "in", "Main", "k")],
            }),
            # The FULLTREE drops _autoremap; the robot's first dump shows it.
            # BT.CPP creates an entry for every {key} port as it builds the
            # tree (xml_parsing.cpp :: createNodeFromXML -> createEntry), so a
            # subtree whose {key} entries are all missing from its own board
            # sent them on to its parent (Blackboard::createEntryImpl).
            "inferred autoremap": (INFERRED_XML, {
                # Leave's entries went to Core, whose own went to Mission: a
                # container with no ports of its own, autoremapped too. A
                # script follows the inferred remap like any key, and {=}
                # names the port.
                6: [("goal", "in", "Mission", "goal"), ("error", "out", "Mission", "err"),
                    ("result", "out", "Mission", "result")],
                7: [("code", "out", "Mission", "tmp")],
                # An explicit remap and a literal beside the inferred
                # autoremap: the literal stays on the subtree's board either
                # way, so it is no evidence.
                9: [("pad", "in", "Mission", "pad_id")],
                10: [("pad", "in", "Mission", "pad_id"), ("in", "in", "Dock::9", "speed"),
                     ("out", "out", "Mission", "slot")],
                # The key is on its own board: not autoremapped.
                13: [("out", "out", "Own::12", "k")],
                # A literal and a private key stay on the subtree's board
                # either way: no evidence (the dump leaves out _ keys).
                15: [("in", "in", "Lit::14", "speed"), ("out", "out", "Lit::14", "_p")],
                # Script keys are not created at build time: no evidence.
                17: [("code", "out", "Scr::16", "s")],
                # A board the dump doesn't hold says nothing.
                19: [("out", "out", "Gone::18", "g")],
            }, INFERRED_DUMP),
        }
        for label, (xml, expected, *boards) in cases.items():
            with self.subTest(label):
                self.assertEqual(self.bindings(xml, *boards), expected)

    def test_a_model_ports_binding_carries_the_type_it_declares(self):
        # Shown in the inspector, never decided by. A script, a remap and a
        # key-name port name a key, not a typed port.
        types = {(node["uid"], b["port"], b["key"]): b.get("type")
                 for node in nodes(parse_layout(REMAP_KINDS_XML, 1).tree) for b in node["bindings"]}
        self.assertEqual({ref: t for ref, t in types.items() if t}, {
            (10, "target", "target"): "std::string", (10, "speed", "speed"): "std::string",
            (10, "note", "g"): "int", (11, "value", "a"): "BT::AnyTypeAllowed"})

    def test_inferring_autoremap_keeps_the_node_ids(self):
        # The dashboard keys its cards by id: a layout re-parsed with the
        # dump is the same tree, only its bindings moved.
        plain = parse_layout(INFERRED_XML, 1)
        inferred = parse_layout(INFERRED_XML, 1, boards=INFERRED_DUMP)
        self.assertEqual(collect_ids(inferred.tree), collect_ids(plain.tree))
        self.assertEqual(plain.autoremapped, frozenset())
        self.assertEqual(inferred.autoremapped, {"Core::2", "Core::2/Leave::4", "Dock::9"})

    def test_script_references(self):
        cases = [
            ("door_open:=false", [("door_open", "out")]),
            ("a = b == c", [("a", "out"), ("b", "in"), ("c", "in")]),
            ("n += 1; m != 2 && m >= 0", [("n", "inout"), ("m", "in"), ("m", "in")]),
            # Strings, numbers, booleans and ALL_CAPS enums are not keys.
            ("msg := 'x := y'; ok := true", [("msg", "out"), ("ok", "out")]),
            ("state == RUNNING ? 0x1F : 2.5e3", [("state", "in")]),
            ("@g := 3foo", [("@g", "out")]),
        ]
        for code, expected in cases:
            with self.subTest(code):
                self.assertEqual([r[:2] for r in layout.script_references(code)], expected)

    def test_each_binding_says_where_its_port_names_the_key(self):
        """``at``: the braces of a {key} or a remap's {outer}, a whole `=` or
        {=}, a key-name port trimmed, and each name in a script, also inside a
        subtree whose two names are remapped to other keys outside."""
        tree = parse_layout(SPANS_XML, 1).tree
        found = {}

        def walk(node):
            for b in node["bindings"]:
                found.setdefault(node["uid"], []).append((b["port"], b["key"], b["at"]))
            for child in node["children"]:
                walk(child)
        walk(tree)
        self.assertEqual(found, {
            2: [("p", "a", [[1, 4]]), ("q", "b", [[0, 3]])],
            3: [("code", "a", [[0, 1], [9, 10]]), ("code", "b", [[5, 6]])],
            4: [("output_key", "sb", [[1, 3]]), ("value", "a", [[0, 3]])],
            5: [("target", "target", [[0, 1]]), ("speed", "speed", [[0, 3]])],
        })

    def test_binding_spans_name_their_key_in_every_tree(self):
        """In every mock tree and fixture: each span lies within its port's
        value and reads as a name, {name}, @name, = or {=}; on the node's own
        board that name (less an @) is the key (= and {=}: the port)."""
        trees = {name: tree.xml for name, tree in mock_robot.TREES.items()}
        for path in sorted((Path(__file__).parents[1] / "fixtures").glob("*.btlog")):
            trees[path.name] = btlog.read_btlog(path.read_bytes()).xml
        trees.update(remap_kinds=REMAP_KINDS_XML, hooks=HOOKS_XML, spans=SPANS_XML)
        for label, xml in trees.items():
            tree = parse_layout(xml, 1).tree
            spans = 0

            def walk(node, board):
                nonlocal spans
                for b in node["bindings"]:
                    value = node["ports"][b["port"]]
                    for start, end in b["at"]:
                        spans += 1
                        with self.subTest(label, uid=node["uid"], binding=b):  # noqa: B023 (walk runs in-loop)
                            self.assertTrue(0 <= start < end <= len(value))
                            name = value[start:end]
                            if name[:1] == "{" and name[-1:] == "}":
                                name = name[1:-1]
                            self.assertRegex(name, r"^(=|@?[A-Za-z_]\w*)$")
                            if b["board"] == board:
                                self.assertEqual(b["key"], b["port"] if name == "=" else name.lstrip("@"))
                inner = node.get("board", board) if node.get("is_subtree_root") else board
                for child in node["children"]:
                    walk(child, inner)
            walk(tree, tree["board"])
            self.assertGreater(spans, 0, label)


# Real BehaviorTree.CPP 4 FULLTREE output (WriteTreeToXML, after createTree;
# names dropped) for a tree using every remap kind. Running it, BT.CPP held
# exactly these keys: "" (Main): a b c g lit2 root_k sb speed target y;
# Inner::3: _p lit num; Inner2::7: speed target z (z is an unread literal).
# Two edits: FULLTREE drops `_autoremap` (a reserved attribute,
# basic_types.cpp :: IsReservedAttribute), so it is put back here, and the SetBlackboard model is
# copied from the builtins t11 publishes. Root Script's target:= and speed:=
# land on Main, Inner2's on Inner2::7: no autoremap there.
REMAP_KINDS_XML = """<root BTCPP_format="4">
  <BehaviorTree ID="Main" _fullpath="">
    <Sequence _uid="1">
      <Script _uid="2" code="a:=1; b:=2; c:=3; root_k:=7; target:='t'; speed:='s'"/>
      <SubTree ID="Inner" _fullpath="Inner::3" _uid="3" _autoremap="true" num="5" lit="hello" x="{a}"/>
      <SubTree ID="Inner2" _fullpath="Inner2::7" _uid="7" w="{@root_k}" z="=" y="{=}"/>
      <SetBlackboard _uid="11" output_key="sb" value="{a}"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Inner" _fullpath="Inner::3">
    <Sequence _uid="4">
      <Script _uid="5" code="x := x + 1; b := b + 1; _p := 1; lit2 := lit"/>
      <Script _uid="6" code="c = num" _skipIf="b == 99"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Inner2" _fullpath="Inner2::7">
    <Sequence _uid="8">
      <Script _uid="9" code="y := 1; w := 4; @g := 3; target := 'u'; speed := 'v'"/>
      <Report _uid="10" target="{=}" speed="=" label="plain" note="{@g}"/>
    </Sequence>
  </BehaviorTree>
  <TreeNodesModel>
    <Action ID="Report">
      <input_port name="label" type="std::string"/>
      <input_port name="speed" type="std::string"/>
      <output_port name="note" type="int"/>
      <input_port name="target" type="std::string"/>
    </Action>
    <Action ID="SetBlackboard">
      <inout_port name="output_key" type="BT::AnyTypeAllowed"/>
      <input_port name="value" type="BT::AnyTypeAllowed"/>
    </Action>
  </TreeNodesModel>
</root>"""


# A subtree's script names two keys remapped to other names outside, beside a
# {key} with an outer space, a key-name port with spaces, `=` and {=}.
SPANS_XML = """<root BTCPP_format="4">
  <BehaviorTree ID="Main" _fullpath="">
    <Sequence _uid="1">
      <SubTree ID="S" _fullpath="S::2" _uid="2" p=" {a}" q="{b}"/>
      <SetBlackboard _uid="4" output_key=" sb " value="{a}"/>
      <Report _uid="5" target="=" speed="{=}"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="S" _fullpath="S::2">
    <Script _uid="3" code="p := q + p"/>
  </BehaviorTree>
</root>"""


# Real BehaviorTree.CPP 4 FULLTREE output for every hook and the builtins whose
# port holds a script or a key name (names and <TreeNodesModel> dropped).
# After a run BT.CPP held "" (Main): done e f1 f2 k pp; S::3: inner (u was
# unset; _onHalted and _onFailure never ran).
HOOKS_XML = """<root BTCPP_format="4">
  <BehaviorTree ID="Main" _fullpath="">
    <Sequence _uid="1">
      <Script _uid="2" code="k:=1; e:=0; u:=1; f1:=false; f2:=false"/>
      <SubTree ID="S" _fullpath="S::3" _uid="3" _skipIf="k == 9" _while="k &lt; 5" _onSuccess="done := true"/>
      <ScriptCondition _uid="5" code="k != 0"/>
      <Precondition _uid="6" if="e == 0" else="FAILURE">
        <AlwaysSuccess _uid="7" _failureIf="f1" _successIf="f2" _onHalted="hh := 1" _onFailure="ff := 1" _post="pp := 1"/>
      </Precondition>
      <UnsetBlackboard _uid="8" key="u"/>
      <ForceSuccess _uid="9"><WasEntryUpdated _uid="10" entry="k"/></ForceSuccess>
      <SkipUnlessUpdated _uid="11" entry="e"><AlwaysSuccess _uid="12"/></SkipUnlessUpdated>
      <ForceSuccess _uid="13">
        <Timeout _uid="14" msec="5">
          <WaitValueUpdate _uid="15" entry="k"><AlwaysSuccess _uid="16"/></WaitValueUpdate>
        </Timeout>
      </ForceSuccess>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="S" _fullpath="S::3">
    <Script _uid="4" code="inner := 1"/>
  </BehaviorTree>
</root>"""


class NodeCategoryTest(unittest.TestCase):
    """Every node carries the category the robot declared for it, so the
    dashboard can style Controls, Decorators, Conditions and Actions apart."""

    def categories(self, node, acc=None):
        acc = {} if acc is None else acc
        acc[node["uid"]] = node["category"]
        for child in node["children"]:
            self.categories(child, acc)
        return acc

    def test_model_section_decides_every_category(self):
        crossdoor = parse_layout(mock_robot.CROSSDOOR.xml, 1).tree
        self.assertEqual(crossdoor["type"], "Sequence")     # the registration name, untouched
        cases = [
            (crossdoor, 1, "Control"),       # Sequence
            (crossdoor, 5, "Decorator"),     # Inverter
            (crossdoor, 6, "Condition"),     # IsDoorClosed
            (crossdoor, 7, "SubTree"),       # the <SubTree> reference
            (crossdoor, 10, "Decorator"),    # Retry, inside the subtree
            # OpenDoor and SmashDoor are both childless; the robot registers one
            # as an Action and the other as a Condition. Only the model knows.
            (crossdoor, 9, "Action"),
            (crossdoor, 12, "Condition"),
            # The editor spelling: the tag IS the category and ID is the
            # registration name. See docs/protocol.md.
            (parse_layout(REAL_SHAPED_XML, 1).tree, 47, "Action"),
        ]
        for tree, uid, expected in cases:
            with self.subTest(uid=uid):
                self.assertEqual(self.categories(tree)[uid], expected)

    def test_a_robot_with_no_usable_model_section(self):
        # The builtin table covers the standard nodes; a custom one is
        # Undefined, never guessed. Malformed model entries are skipped.
        malformed = """<root BTCPP_format="4">
          <BehaviorTree ID="MainTree"><Dock _uid="1"/></BehaviorTree>
          <TreeNodesModel>
            <Action/>
            <NotACategory ID="Dock"/>
            <MetadataFields><Metadata author="x"/></MetadataFields>
          </TreeNodesModel>
        </root>"""
        cases = [
            (MODEL_LESS_XML, 1, "Control"),
            (MODEL_LESS_XML, 2, "Decorator"),
            (MODEL_LESS_XML, 4, "Control"),       # a one-child Sequence is still Control
            (MODEL_LESS_XML, 3, "Undefined"),     # custom Dock, 0 children
            (MODEL_LESS_XML, 5, "Undefined"),     # custom Wait, 0 children
            (malformed, 1, "Undefined"),
        ]
        for xml, uid, expected in cases:
            with self.subTest(uid=uid, malformed=xml is malformed):
                parsed = parse_layout(xml, 1)
                self.assertEqual(parsed.categories, {})
                self.assertEqual(self.categories(parsed.tree)[uid], expected)


# A trimmed copy of a real ROS 2 mission tree's FULLTREE reply. It carries the
# three shapes that matter: one subtree ID defined more than once with a
# different _fullpath per instance, a nested instance path, and an instance
# named in the XML whose path therefore carries no ::uid at all.
REAL_SHAPED_XML = """<root BTCPP_format="4" main_tree_to_execute="MissionBehaviorTree">
  <BehaviorTree ID="Pick_SubTree" _fullpath="Pick_SubTree::12">
    <Sequence _uid="13">
      <SubTree ID="MoveLift" _uid="17"
               _fullpath="Pick_SubTree::12/MoveLift::17"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="MissionBehaviorTree" _fullpath="">
    <Sequence _uid="1">
      <SubTree ID="Pick_SubTree" _uid="12" _fullpath="Pick_SubTree::12"/>
      <SubTree ID="MoveLift" _uid="46" _fullpath="park_sequence"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="MoveLift" _fullpath="Pick_SubTree::12/MoveLift::17">
    <Action ID="SetLiftHeight" _uid="18"/>
  </BehaviorTree>
  <BehaviorTree ID="MoveLift" _fullpath="park_sequence">
    <Action ID="SetLiftHeight" _uid="47"/>
  </BehaviorTree>
</root>"""


# The same subtree used twice, as FULLTREE sends it (addTreeToXML in BT.CPP's
# src/xml_parsing.cpp): one <BehaviorTree> per instance, the ID shared, each
# instance's nodes with their own uids.
REPEATED_SUBTREE_XML = """<root BTCPP_format="4" main_tree_to_execute="Main">
  <BehaviorTree ID="Main" _fullpath="">
    <Sequence _uid="1">
      <SubTree ID="Nav" goal="{a}" _fullpath="Nav::2" _uid="2"/>
      <SubTree ID="Nav" goal="{b}" _fullpath="Nav::5" _uid="5"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Nav" _fullpath="Nav::2">
    <Sequence _uid="3"><Action ID="MoveTo" goal="{goal}" _uid="4"/></Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Nav" _fullpath="Nav::5">
    <Sequence _uid="6"><Action ID="MoveTo" goal="{goal}" _uid="7"/></Sequence>
  </BehaviorTree>
</root>"""


# A SubTree whose name equals its ID: BT.CPP drops the name from FULLTREE,
# gives the node the path "Work::2" (xml_parsing.cpp :: createNodeFromXML) and
# its instance, whose blackboard the publisher names, the path "Work"
# (recursivelyCreateSubtree; groot2_publisher.cpp keys boards by it).
NAME_IS_ID_XML = """<root BTCPP_format="4" main_tree_to_execute="Main">
  <BehaviorTree ID="Main" _fullpath="">
    <Sequence _uid="1"><SubTree ID="Work" _fullpath="Work::2" _uid="2"/></Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Work" _fullpath="Work">
    <Action ID="Do" item="{item}" _uid="3"/>
  </BehaviorTree>
</root>"""


class BoardOnLayoutTest(unittest.TestCase):
    """The blackboards klein asks the robot for, and each layout node carrying
    the blackboard its subtree instance owns.

    The dashboard pairs a board with the node that owns it — to indent nested
    boards under their parent, and to fly the camera to a board's card. The name
    alone cannot do that (``park_sequence`` carries no uid), so the pairing has
    to come from the layout.
    """

    def test_blackboard_names(self):
        cases = [
            # The mock's XML carries "DoorClosed::7" on both the <BehaviorTree>
            # block and the <SubTree> element referencing it.
            ("prefers _fullpath, dedupes the reference", mock_robot.CROSSDOOR.xml,
             ["MainTree", "DoorClosed::7"]),
            ("tree ID without _fullpath", """<root BTCPP_format="4">
              <BehaviorTree ID="MainTree"><Sequence _uid="1"/></BehaviorTree>
              <BehaviorTree ID="Helper"><Sequence _uid="2"/></BehaviorTree>
            </root>""", ["MainTree", "Helper"]),
            # What a real robot sends: the root subtree's path is "", and its
            # blackboard is registered under the tree ID instead.
            ("root with empty _fullpath", """<root BTCPP_format="4">
              <BehaviorTree ID="MainTree" _fullpath=""><Sequence _uid="1"/></BehaviorTree>
            </root>""", ["MainTree"]),
            # A FULLTREE reply also declares the available node types; the
            # <SubTree> there is a model, not an instance with a blackboard.
            ("TreeNodesModel is not an instance", """<root BTCPP_format="4">
              <BehaviorTree ID="MainTree" _fullpath=""><Sequence _uid="1"/></BehaviorTree>
              <TreeNodesModel>
                <SubTree ID="SubTree"/>
                <Action ID="OpenDoor"/>
              </TreeNodesModel>
            </root>""", ["MainTree"]),
            # Two instances of the same subtree have distinct blackboards.
            ("nested instance paths", """<root BTCPP_format="4">
              <BehaviorTree ID="MainTree" _fullpath="MainTree">
                <Sequence _uid="1">
                  <SubTree ID="Nav" _uid="2" _fullpath="Nav::2"/>
                  <SubTree ID="Nav" _uid="3" _fullpath="second_nav"/>
                </Sequence>
              </BehaviorTree>
              <BehaviorTree ID="Nav" _fullpath="Nav::2"><Sequence _uid="4"/></BehaviorTree>
              <BehaviorTree ID="Nav" _fullpath="second_nav"><Sequence _uid="5"/></BehaviorTree>
            </root>""", ["MainTree", "Nav::2", "second_nav"]),
        ]
        for label, xml, expected in cases:
            with self.subTest(label):
                self.assertEqual(parse_layout(xml, 1).blackboard_names, expected)

    @staticmethod
    def boards(node, depth=0):
        """Walk the layout the way the dashboard does: [(board, depth, uid)]."""
        found = []
        board = node.get("board")
        if board:
            found.append((board, depth, node.get("uid")))
        for child in node.get("children", []):
            found.extend(BoardOnLayoutTest.boards(child, depth + 1 if board else depth))
        return found

    def test_board_fallbacks(self):
        cases = [
            ("subtree without _fullpath uses its ID", """<root BTCPP_format="4">
              <BehaviorTree ID="MainTree">
                <Sequence _uid="1"><SubTree ID="Nav" _uid="2"/></Sequence>
              </BehaviorTree>
              <BehaviorTree ID="Nav"><Action ID="Go" _uid="3"/></BehaviorTree>
            </root>""", lambda tree: tree["children"][0], "MainTree", "Nav"),
            ("root board from its own block", mock_robot.CROSSDOOR.xml,
             lambda tree: tree, "MainTree", "MainTree"),
            # The root block's _fullpath is empty, and main_tree_to_execute names
            # the *second* block: taking the first block's path would label the
            # root "Pick_SubTree::12".
            ("root board is the entrypoint's tree ID", REAL_SHAPED_XML,
             lambda tree: tree, "MissionBehaviorTree", "MissionBehaviorTree"),
            ("a name equal to the ID: the instance's path", NAME_IS_ID_XML,
             lambda tree: _find(tree, 2), "Main", "Work"),
            # One subtree ID used twice keeps each instance's own path.
            ("an instance's path", REAL_SHAPED_XML, lambda tree: _find(tree, 12),
             "MissionBehaviorTree", "Pick_SubTree::12"),
            ("a nested instance's path", REAL_SHAPED_XML, lambda tree: _find(tree, 17),
             "MissionBehaviorTree", "Pick_SubTree::12/MoveLift::17"),
            ("a named instance: no ::uid in its path", REAL_SHAPED_XML, lambda tree: _find(tree, 46),
             "MissionBehaviorTree", "park_sequence"),
        ]
        for label, xml, node, root_tree_id, board in cases:
            with self.subTest(label):
                tree = parse_layout(xml, 1).tree
                self.assertEqual(tree["root_tree_id"], root_tree_id)
                self.assertEqual(node(tree)["board"], board)
        # The subtree's own ports are read against that board too.
        inner = _find(parse_layout(NAME_IS_ID_XML, 1).tree, 3)
        self.assertEqual([(b["board"], b["key"]) for b in inner["bindings"]], [("Work", "item")])

    def test_every_requested_board_resolves_to_exactly_one_node(self):
        # The invariant the whole panel rests on: what klein asks the robot for
        # and what it can place in the tree are the same set, with no board
        # claimed twice, and no node uid claimed twice either.
        for xml in (mock_robot.CROSSDOOR.xml, REAL_SHAPED_XML, REPEATED_SUBTREE_XML,
                    NAME_IS_ID_XML):
            with self.subTest(xml=xml[:40]):
                parsed = parse_layout(xml, 1)
                found = [board for board, _depth, _uid in self.boards(parsed.tree)]
                self.assertEqual(sorted(found), sorted(parsed.blackboard_names))
                self.assertEqual(len(found), len(set(found)))
                uids = collect_uids(parsed.tree)
                self.assertEqual(len(uids), len(set(uids)))


if __name__ == "__main__":
    unittest.main()
