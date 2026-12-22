"""Unit tests for klein.groot2_protocol — the shared wire-protocol constants,
the NodeStatus decode rule, the STATUS and blackboard replies decoded, and
the node-category vocabulary."""
import json
import re
import struct
import unittest
from pathlib import Path

import msgpack

from klein import gateway, streaming

from klein.groot2_protocol import (
    BUILTIN_CATEGORIES,
    HEADER_FORMAT,
    IDLE_TRANSITION,
    NODE_CATEGORIES,
    PROTOCOL_ID,
    REQ_BLACKBOARD,
    REQ_FULLTREE,
    REQ_GET_TRANSITIONS,
    REQ_STATUS,
    REQ_TOGGLE_RECORDING,
    REPLY_HEADER_SIZE,
    REQUEST_HEADER_SIZE,
    STATUS_RECORD_FORMAT,
    STATUS_RECORD_SIZE,
    TRANSITION_BUFFER_MAX,
    TRANSITION_RECORD_SIZE,
    TREE_UUID_OFFSET,
    TREE_UUID_SIZE,
    NodeStatus,
    decode_status,
    decode_transitions,
    decode_tree_uuid,
    encode_transition,
    parse_blackboard,
    parse_status,
)
from tests.helpers import status_record


class ConstantsTest(unittest.TestCase):
    def test_wire_format_matches_btcpp(self):
        # Literals on purpose: these pin the wire format against
        # groot2_protocol.h, so deriving them here would assert nothing.
        self.assertEqual(PROTOCOL_ID, 2)
        self.assertEqual(REQ_FULLTREE, ord("T"))
        self.assertEqual(REQ_STATUS, ord("S"))
        self.assertEqual(REQ_BLACKBOARD, ord("B"))
        self.assertEqual(REQ_TOGGLE_RECORDING, ord("r"))
        self.assertEqual(REQ_GET_TRANSITIONS, ord("t"))
        self.assertEqual(TRANSITION_BUFFER_MAX, 1000)
        self.assertEqual(struct.calcsize(HEADER_FORMAT), 6)         # u8 u8 u32
        self.assertEqual(struct.calcsize(STATUS_RECORD_FORMAT), 3)  # u16 u8
        self.assertEqual(STATUS_RECORD_SIZE, 3)
        self.assertEqual(TRANSITION_RECORD_SIZE, 9)                 # u48 u16 u8
        self.assertEqual(REQUEST_HEADER_SIZE, 6)
        self.assertEqual(TREE_UUID_OFFSET, 6)
        self.assertEqual(TREE_UUID_SIZE, 16)
        self.assertEqual(REPLY_HEADER_SIZE, 22)

    def test_protocol_doc_matches_the_constants(self):
        # docs/protocol.md is written by hand; its tables and sizes are read
        # back here, so the doc and groot2_protocol.py can't drift apart.
        doc = (Path(__file__).resolve().parents[2] / "docs" / "protocol.md").read_text()
        used = dict(re.findall(r"^\| (\w+)[^|]* \| `(\w)`[^|]* \|[^|]*\| ✅", doc, re.M))
        self.assertEqual({name: ord(letter) for name, letter in used.items()},
                         {"FULLTREE": REQ_FULLTREE, "STATUS": REQ_STATUS,
                          "BLACKBOARD": REQ_BLACKBOARD, "TOGGLE_RECORDING": REQ_TOGGLE_RECORDING})
        self.assertIn("`r` / `t`", doc)  # GET_TRANSITIONS shares TOGGLE_RECORDING's row
        self.assertEqual(REQ_GET_TRANSITIONS, ord("t"))
        self.assertIn(f"every {gateway.POLL_INTERVAL * 1000:.0f} ms", doc)
        self.assertIn(f"every {gateway.BLACKBOARD_POLL_INTERVAL * 1000:.0f} ms", doc)
        statuses = re.search(r"^\| 0–4 \| ([\w, ]+) \|", doc, re.M).group(1).split(", ")
        self.assertEqual(statuses, [s.name for s in sorted(NodeStatus)])
        self.assertIn(f"| ≥ {IDLE_TRANSITION} |", doc)
        sizes = {"request header": f"{REQUEST_HEADER_SIZE}-byte little-endian\n`{HEADER_FORMAT}`",
                 "reply header": f"Frame 0 is a {REPLY_HEADER_SIZE}-byte header",
                 "tree UUID": f"{TREE_UUID_SIZE}-byte tree UUID",
                 "status record": f"{STATUS_RECORD_SIZE}-byte little-endian `{STATUS_RECORD_FORMAT}`",
                 "transition": f"list of {TRANSITION_RECORD_SIZE}-byte little-endian records",
                 "records frame": f"`{streaming.RECORDS_HEADER_FORMAT}`, "
                                  f"{struct.calcsize(streaming.RECORDS_HEADER_FORMAT)} bytes"}
        for what, text in sizes.items():
            with self.subTest(what):
                self.assertIn(text, doc)


class DecodeStatusTest(unittest.TestCase):
    def test_decode_status(self):
        cases = [
            (0, ("IDLE", None)),
            (1, ("RUNNING", None)),
            (2, ("SUCCESS", None)),
            (3, ("FAILURE", None)),
            (4, ("SKIPPED", None)),
            # 10..14 all mean "now IDLE, previously X" for X in 0..4.
            (IDLE_TRANSITION + 0, ("IDLE", "IDLE")),
            (IDLE_TRANSITION + 1, ("IDLE", "RUNNING")),
            (IDLE_TRANSITION + 2, ("IDLE", "SUCCESS")),
            (IDLE_TRANSITION + 3, ("IDLE", "FAILURE")),
            (IDLE_TRANSITION + 4, ("IDLE", "SKIPPED")),
            (7, ("UNKNOWN", None)),       # 5..9 gap
            (99, ("UNKNOWN", None)),      # transition of a non-status
            (255, ("UNKNOWN", None)),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(decode_status(value), expected)
        # A STATUS reply's buffer: (uid, status) records.
        buffers = [
            ("structured", status_record(1, 1) + status_record(2, 12) + status_record(3, 0), {
                1: {"status": "RUNNING", "from": None},
                2: {"status": "IDLE", "from": "SUCCESS"},
                3: {"status": "IDLE", "from": None},
            }),
            # one valid record + a stray byte
            ("trailing partial", status_record(1, 1) + b"\x99", {1: {"status": "RUNNING", "from": None}}),
            ("unknown int", status_record(9, 7), {9: {"status": "UNKNOWN", "from": None}}),
            ("empty", b"", {}),
        ]
        for label, buf, expected in buffers:
            with self.subTest(label):
                self.assertEqual(parse_status(buf), expected)


class BlackboardTest(unittest.TestCase):
    """Decoding the robot's msgpack blackboards into what the browser can parse."""

    def test_decoded_values_and_the_boards_asked_for(self):
        cases = [
            # The publisher replies msgpack nil when no requested name matched.
            ("nil payload", None, {}),
            ("private keys filtered",
             {"MainTree": {"speed": 1, "_debug_internal": "x", "_scratch": 4}},
             {"MainTree": {"speed": 1}}),
            ("value types survive", {"MainTree": {
                "flag": 1,                                   # BT.CPP stores bools as ints
                "name": "gripper",
                "speed": 0.25,
                "vec": [1.1, 2.2],
                "pos": {"__type": "Position2D", "x": 1.0},
                "unset": None,                               # declared but never written
            }}, {"MainTree": {"flag": 1, "name": "gripper", "speed": 0.25, "vec": [1.1, 2.2],
                              "pos": {"__type": "Position2D", "x": 1.0}, "unset": None}}),
            # A subtree whose only port is remapped to its parent holds nothing
            # locally and the publisher sends nil; the dashboard still lists it.
            ("nil board is empty, not dropped", {"MainTree": {"a": 1}, "DoorClosed::7": None},
             {"MainTree": {"a": 1}, "DoorClosed::7": {}}),
            ("unexpected board shape", {"Good": {"a": 1}, "Bad": "not a board"},
             {"Good": {"a": 1}, "Bad": {}}),
            ("integer keys stringified", {"MainTree": {1: "one"}}, {"MainTree": {"1": "one"}}),
            # NaN/Infinity would serialize to bare NaN/Infinity, which
            # JSON.parse rejects (killing the dashboard's message stream);
            # bytes are not JSON at all.
            ("non-JSON values as strings", {"MainTree": {
                "nan": float("nan"), "inf": float("inf"), "blob": b"\xff\xfe",
                "nested": [float("-inf"), {"deep": float("nan")}]}},
             {"MainTree": {"nan": "nan", "inf": "inf", "blob": "\ufffd\ufffd",
                           "nested": ["-inf", {"deep": "nan"}]}}),
        ]
        for label, payload, expected in cases:
            with self.subTest(label):
                board = parse_blackboard(msgpack.packb(payload, use_bin_type=True))
                self.assertEqual(board, expected)
                json.loads(json.dumps(board, allow_nan=False))      # browser-parseable
        selections = [
            # The robot walks an unordered map, so it may answer in any order;
            # the dashboard should still list the root tree first.
            ("requested order", {"DoorClosed::7": {"a": 1}, "MainTree": {"b": 2}},
             ["MainTree", "DoorClosed::7"], ["MainTree", "DoorClosed::7"]),
            # Some publishers attach the root board under "ROOT", duplicating the
            # board listed under the tree ID. A board klein never asked for
            # matches no node in the layout, so there is nowhere to put it.
            ("unrequested dropped", {"ROOT": {"b": 2}, "MainTree": {"b": 2}},
             ["MainTree", "Absent"], ["MainTree"]),
            ("nothing requested keeps all", {"Surprise": {"a": 1}, "MainTree": {"b": 2}},
             None, ["Surprise", "MainTree"]),
        ]
        for label, payload, order, expected in selections:
            with self.subTest(label):
                parsed = parse_blackboard(msgpack.packb(payload), order)
                self.assertEqual(list(parsed), expected)


class TransitionRecordTest(unittest.TestCase):
    def test_layout_round_trip_and_a_trailing_partial_record(self):
        record = encode_transition(0x0102030405, 0x0A0B, NodeStatus.FAILURE)
        self.assertEqual(record, bytes([5, 4, 3, 2, 1, 0, 0x0B, 0x0A, 3]))   # the publisher's memcpys
        records = [(0, 1, 1), (2**48 - 1, 65535, 2), (123456, 9, 0)]   # incl. a 48-bit timestamp
        payload = b"".join(encode_transition(*r) for r in records)
        self.assertEqual(decode_transitions(payload), records)
        payload = encode_transition(7, 3, 1) + b"\x00" * 5
        self.assertEqual(decode_transitions(payload), [(7, 3, 1)])
        self.assertEqual(decode_transitions(b""), [])


class ReplyHeaderTest(unittest.TestCase):
    """The 16-byte tree UUID — the only signal that the robot swapped trees."""

    UUID = bytes(range(16))

    def header(self, uuid=None):
        return (struct.pack(HEADER_FORMAT, PROTOCOL_ID, REQ_STATUS, 7)
                + (self.UUID if uuid is None else uuid))

    def test_round_trips_the_uuid_and_a_frame_with_none_is_none(self):
        self.assertEqual(decode_tree_uuid(self.header()), self.UUID)
        other = b"\xaa" * 16
        self.assertEqual(decode_tree_uuid(self.header(other)), other)
        # zmq hands frames over as buffers; the result is compared against a
        # stored bytes object, so it must not come back as a memoryview.
        decoded = decode_tree_uuid(memoryview(self.header()))
        self.assertIsInstance(decoded, bytes)
        self.assertEqual(decoded, self.UUID)
        # An error reply's frame 0 is b"error", and a truncated header has
        # nothing to read. Neither is a tree change; both must say so.
        for frame in (None, b"", b"error", self.header()[:REPLY_HEADER_SIZE - 1]):
            with self.subTest(frame=frame):
                self.assertIsNone(decode_tree_uuid(frame))


class NodeCategoryTest(unittest.TestCase):
    """The category vocabulary and the builtin fallback table."""

    def test_builtin_table(self):
        self.assertTrue(set(BUILTIN_CATEGORIES.values()) <= NODE_CATEGORIES)
        # A robot too old to publish <TreeNodesModel> must still get its whole
        # control skeleton right — every Control and Decorator in BT.CPP is
        # builtin — and the leaf categories distinguished.
        cases = [
            ("Sequence", "Control"), ("ReactiveFallback", "Control"),
            ("Switch3", "Control"), ("IfThenElse", "Control"),
            ("Parallel", "Control"), ("TryCatch", "Control"),
            ("SequenceWithMemory", "Control"),
            ("Inverter", "Decorator"), ("RetryUntilSuccessful", "Decorator"),
            ("Timeout", "Decorator"), ("Precondition", "Decorator"),
            ("LoopString", "Decorator"), ("ForceSuccess", "Decorator"),
            ("SkipUnlessUpdated", "Decorator"),
            ("Script", "Action"), ("ScriptCondition", "Condition"),
            ("SubTree", "SubTree"),
        ]
        for name, category in cases:
            with self.subTest(name):
                self.assertEqual(BUILTIN_CATEGORIES[name], category)


if __name__ == "__main__":
    unittest.main()
