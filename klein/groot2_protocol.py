"""klein.groot2_protocol — the Groot2 publisher wire protocol.

BehaviorTree.CPP's ``groot2_protocol.h`` / ``basic_types.h`` constants, shared
by the gateway (decode) and the mock (encode) so the two can't drift apart.
"""

import math
import struct
from enum import IntEnum

import msgpack

# groot2_protocol.h :: kProtocolID and RequestType.
PROTOCOL_ID = 2
REQ_FULLTREE = ord("T")
REQ_STATUS = ord("S")
REQ_BLACKBOARD = ord("B")
REQ_TOGGLE_RECORDING = ord("r") # frame 1 is "start" or "stop"
REQ_GET_TRANSITIONS = ord("t")  # drains the transition buffer

RECORDING_START = "start"
RECORDING_STOP = "stop"

HEADER_FORMAT = "<BBI"
REQUEST_HEADER_SIZE = struct.calcsize(HEADER_FORMAT)

# ReplyHeader: the request header echoed, then the tree UUID as 16 raw bytes
# (SerializeHeader() memcpys the array: not a hex string).
TREE_UUID_OFFSET = REQUEST_HEADER_SIZE
TREE_UUID_SIZE = 16
REPLY_HEADER_SIZE = REQUEST_HEADER_SIZE + TREE_UUID_SIZE

STATUS_RECORD_FORMAT = "<HB"
STATUS_RECORD_SIZE = struct.calcsize(STATUS_RECORD_FORMAT)

# groot2_publisher.cpp :: GET_TRANSITIONS: a u48 timestamp (µs since recording
# started), packed by hand as struct has no 48-bit type, then uid and status.
TRANSITION_TIMESTAMP_SIZE = 6
TRANSITION_TAIL_FORMAT = "<HB"
TRANSITION_RECORD_SIZE = TRANSITION_TIMESTAMP_SIZE + struct.calcsize(TRANSITION_TAIL_FORMAT)

# Beyond this many unread transitions the publisher silently drops the oldest
# (groot2_publisher.cpp :: callback).
TRANSITION_BUFFER_MAX = 1000


class NodeStatus(IntEnum):
    """NodeStatus values from basic_types.h."""
    IDLE = 0
    RUNNING = 1
    SUCCESS = 2
    FAILURE = 3
    SKIPPED = 4


# A STATUS record of IDLE_TRANSITION + X means "just became IDLE, was X".
IDLE_TRANSITION = 10

_STATUS_NAMES = {int(s): s.name for s in NodeStatus}


def decode_status(value):
    """Decode a raw NodeStatus int into ``(status_name, transitioned_from)``:
    ``12 -> ("IDLE", "SUCCESS")``, unrecognized -> ``("UNKNOWN", None)``."""
    if value >= IDLE_TRANSITION:
        previous = value - IDLE_TRANSITION
        if previous in _STATUS_NAMES:
            return NodeStatus.IDLE.name, _STATUS_NAMES[previous]
        return "UNKNOWN", None
    return _STATUS_NAMES.get(value, "UNKNOWN"), None


def decode_tree_uuid(header_frame):
    """Return the 16-byte tree UUID from a reply's frame 0, or ``None``.

    ``None`` (an error reply, or too short) means unknown, never a change.
    """
    if header_frame is None or len(header_frame) < REPLY_HEADER_SIZE:
        return None
    # bytes(): frames may be memoryview/bytearray; callers compare with bytes.
    return bytes(header_frame[TREE_UUID_OFFSET:REPLY_HEADER_SIZE])


def iter_status(buffer):
    """Iterate a STATUS payload's ``(node_uid, status_int)`` records."""
    usable = len(buffer) - len(buffer) % STATUS_RECORD_SIZE
    return struct.iter_unpack(STATUS_RECORD_FORMAT, memoryview(buffer)[:usable])


def encode_transition(timestamp_usec, node_uid, status):
    """Pack one 9-byte GET_TRANSITIONS record."""
    return (int(timestamp_usec).to_bytes(TRANSITION_TIMESTAMP_SIZE, "little")
            + struct.pack(TRANSITION_TAIL_FORMAT, node_uid, status))


def decode_transitions(payload):
    """Unpack a GET_TRANSITIONS payload into ``[(timestamp_usec, node_uid, status)]``.

    Unlike STATUS, IDLE here is a plain ``0``, never ``IDLE_TRANSITION + X``.
    """
    records = []
    for offset in range(0, len(payload) - TRANSITION_RECORD_SIZE + 1, TRANSITION_RECORD_SIZE):
        timestamp = int.from_bytes(payload[offset:offset + TRANSITION_TIMESTAMP_SIZE], "little")
        uid, status = struct.unpack_from(TRANSITION_TAIL_FORMAT, payload,
                                         offset + TRANSITION_TIMESTAMP_SIZE)
        records.append((timestamp, uid, status))
    return records


def parse_status(buffer):
    """Unpack a status buffer into ``{node_uid: {"status", "from"}}``."""
    updates = {}
    for node_uid, status_int in iter_status(buffer):
        status, transitioned_from = decode_status(status_int)
        updates[node_uid] = {"status": status, "from": transitioned_from}
    return updates


def _json_safe(value):
    """Coerce a decoded msgpack value into JSON the browser accepts: a bare
    ``NaN``/``Infinity`` makes ``JSON.parse`` kill the whole stream."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def parse_blackboard(buffer, order=None):
    """Decode a msgpack blackboard dump into ``{board_name: {key: value}}``.

    A nil reply (no requested name matched) is no boards. ``_`` keys are
    private by BT.CPP convention (autoremapping skips them) and are dropped.
    ``order``, the names asked for in tree order, fixes the robot's arbitrary
    map order and is the guest list: some publishers add the root board to
    every dump as ``ROOT``, which would list it twice. A nil board (every port
    remapped to the parent) is reported empty, not dropped.
    """
    boards = msgpack.unpackb(buffer, raw=False, strict_map_key=False)
    if not isinstance(boards, dict):
        return {}
    boards = {str(name): entries for name, entries in boards.items()}
    names = (list(boards) if order is None
             else [name for name in order if name in boards])
    parsed = {}
    for name in names:
        entries = boards[name]
        parsed[name] = {} if not isinstance(entries, dict) else {
            str(key): _json_safe(value)
            for key, value in entries.items()
            if not str(key).startswith("_")
        }
    return parsed


# basic_types.h :: NodeType as toStr<NodeType>() spells it: the element tags
# of a FULLTREE reply's <TreeNodesModel>. Words on the wire, so no IntEnum.
CATEGORY_ACTION = "Action"
CATEGORY_CONDITION = "Condition"
CATEGORY_CONTROL = "Control"
CATEGORY_DECORATOR = "Decorator"
CATEGORY_SUBTREE = "SubTree"
CATEGORY_UNDEFINED = "Undefined"

NODE_CATEGORIES = frozenset({
    CATEGORY_ACTION,
    CATEGORY_CONDITION,
    CATEGORY_CONTROL,
    CATEGORY_DECORATOR,
    CATEGORY_SUBTREE,
})

# BT.CPP's own nodes, from BehaviorTreeFactory's constructor (bt_factory.cpp):
# the fallback without <TreeNodesModel>. Duplicate IDs are refused, so no user
# node shadows one; custom names are not guessed at.
BUILTIN_CATEGORIES = {
    "Fallback": CATEGORY_CONTROL,
    "AsyncFallback": CATEGORY_CONTROL,
    "Sequence": CATEGORY_CONTROL,
    "AsyncSequence": CATEGORY_CONTROL,
    "SequenceWithMemory": CATEGORY_CONTROL,
    "SequenceStar": CATEGORY_CONTROL,           # only under USE_BTCPP3_OLD_NAMES
    "Parallel": CATEGORY_CONTROL,
    "ParallelAll": CATEGORY_CONTROL,
    "ReactiveSequence": CATEGORY_CONTROL,
    "ReactiveFallback": CATEGORY_CONTROL,
    "IfThenElse": CATEGORY_CONTROL,
    "WhileDoElse": CATEGORY_CONTROL,
    "TryCatch": CATEGORY_CONTROL,
    "Switch2": CATEGORY_CONTROL,
    "Switch3": CATEGORY_CONTROL,
    "Switch4": CATEGORY_CONTROL,
    "Switch5": CATEGORY_CONTROL,
    "Switch6": CATEGORY_CONTROL,
    "Inverter": CATEGORY_DECORATOR,
    "RetryUntilSuccessful": CATEGORY_DECORATOR,
    "RetryUntilSuccesful": CATEGORY_DECORATOR,  # the v3 typo, deprecated
    "KeepRunningUntilFailure": CATEGORY_DECORATOR,
    "Repeat": CATEGORY_DECORATOR,
    "Timeout": CATEGORY_DECORATOR,
    "Delay": CATEGORY_DECORATOR,
    "RunOnce": CATEGORY_DECORATOR,
    "ForceSuccess": CATEGORY_DECORATOR,
    "ForceFailure": CATEGORY_DECORATOR,
    "Precondition": CATEGORY_DECORATOR,
    "LoopInt": CATEGORY_DECORATOR,
    "LoopBool": CATEGORY_DECORATOR,
    "LoopDouble": CATEGORY_DECORATOR,
    "LoopString": CATEGORY_DECORATOR,
    "SkipUnlessUpdated": CATEGORY_DECORATOR,
    "WaitValueUpdate": CATEGORY_DECORATOR,
    "AlwaysSuccess": CATEGORY_ACTION,
    "AlwaysFailure": CATEGORY_ACTION,
    "Script": CATEGORY_ACTION,
    "SetBlackboard": CATEGORY_ACTION,
    "Sleep": CATEGORY_ACTION,
    "UnsetBlackboard": CATEGORY_ACTION,
    "WasEntryUpdated": CATEGORY_ACTION,
    "ScriptCondition": CATEGORY_CONDITION,
    "SubTree": CATEGORY_SUBTREE,
}
