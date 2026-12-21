"""mock_robot.py — a fake BehaviorTree.CPP Groot2 publisher for testing klein.

Serves FULLTREE, STATUS, BLACKBOARD, TOGGLE_RECORDING and GET_TRANSITIONS
over a ZeroMQ REP socket for one of a few built-in trees (or a replayed
.btlog), and can swap trees mid-run the way a robot loading a new mission does.
"""
import argparse
import collections
import math
import os
import signal
import struct
import sys
import time
import xml.etree.ElementTree as ET

import msgpack
import zmq

from .btlog import read_btlog
from .groot2_protocol import (
    HEADER_FORMAT,
    IDLE_TRANSITION,
    PROTOCOL_ID,
    REQ_BLACKBOARD,
    REQ_FULLTREE,
    REQ_GET_TRANSITIONS,
    REQ_STATUS,
    REQ_TOGGLE_RECORDING,
    RECORDING_START,
    RECORDING_STOP,
    REQUEST_HEADER_SIZE,
    STATUS_RECORD_FORMAT,
    TRANSITION_BUFFER_MAX,
    TREE_UUID_SIZE,
    NodeStatus,
    encode_transition,
)
from .mock_barista import (BARISTA_BLACKBOARD_NAMES, BARISTA_TIMELINE, BARISTA_UIDS, BARISTA_XML,
                           barista_variants, build_barista_timeline, renumbered_board)

# examples/t11_groot_howto.cpp's CrossDoor as a FULLTREE reply: _uids in BT.CPP's
# depth-first creation order, ``_fullpath`` (the blackboard name) on both the
# <BehaviorTree> and its <SubTree>, as real robots send it. ``door_open`` is
# remapped, so it lives on the parent's board, not DoorClosed's. The fixture
# groot2_mock.btlog pins this XML. <TreeNodesModel> is the real registrations
# (crossdoor_nodes.cpp): SmashDoor is a Condition, OpenDoor an Action, so a
# category can't be inferred from shape.
CROSSDOOR_XML = """<root BTCPP_format="4" main_tree_to_execute="MainTree">
  <BehaviorTree ID="MainTree" _fullpath="MainTree">
    <Sequence name="Sequence" _uid="1">
      <Script name="Script" code="door_open:=false" _uid="2"/>
      <UpdatePosition name="UpdatePosition" pos="{robot_position}" _uid="3"/>
      <Fallback name="Fallback" _uid="4">
        <Inverter name="Inverter" _uid="5">
          <IsDoorClosed name="IsDoorClosed" _skipIf="door_open" _uid="6"/>
        </Inverter>
        <SubTree ID="DoorClosed" door_open="{door_open}" _uid="7" _fullpath="DoorClosed::7"/>
      </Fallback>
      <PassThroughDoor name="PassThroughDoor" goal="{goal}" speed="0.35" timeout_ms="2500" _uid="13"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="DoorClosed" _fullpath="DoorClosed::7">
    <Fallback name="tryOpen" _uid="8">
      <OpenDoor name="OpenDoor" _uid="9"/>
      <RetryUntilSuccessful name="RetryUntilSuccessful" num_attempts="5" _uid="10">
        <PickLock name="PickLock" _onSuccess="lock_status:='picked'" _uid="11"/>
      </RetryUntilSuccessful>
      <SmashDoor name="SmashDoor" _uid="12"/>
    </Fallback>
  </BehaviorTree>
  <TreeNodesModel>
    <Control ID="Fallback"/>
    <Condition ID="IsDoorClosed"/>
    <Decorator ID="Inverter"/>
    <Action ID="OpenDoor"/>
    <Action ID="PassThroughDoor">
      <input_port name="goal" type="geometry_msgs::msg::PoseStamped"/>
      <input_port name="speed" type="double"/>
      <input_port name="timeout_ms" type="unsigned int"/>
    </Action>
    <Action ID="PickLock"/>
    <Decorator ID="RetryUntilSuccessful">
      <input_port name="num_attempts" type="int">Repeat a failed child up to N times</input_port>
    </Decorator>
    <Action ID="Script">
      <input_port name="code" type="std::string">Piece of code that can be parsed</input_port>
    </Action>
    <Control ID="Sequence"/>
    <Condition ID="SmashDoor"/>
    <SubTree ID="SubTree">
      <input_port name="_autoremap" type="bool" default="false">If true, all the ports with the same name will be remapped</input_port>
    </SubTree>
    <Action ID="UpdatePosition">
      <output_port name="pos" type="Position2D"/>
    </Action>
  </TreeNodesModel>
</root>"""

CROSSDOOR_BLACKBOARD_NAMES = ["MainTree", "DoorClosed::7"]

# SmashDoor (12) never runs: PickLock always cracks the lock first.
CROSSDOOR_UIDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]

IDLE = NodeStatus.IDLE
RUNNING = NodeStatus.RUNNING
SUCCESS = NodeStatus.SUCCESS
FAILURE = NodeStatus.FAILURE


def _build_crossdoor_timeline():
    """Build the mission as ``(duration_ticks, {uid: status}, {bb_key: value})``.

    Frames hold live statuses only (absent = IDLE); ``build_status_buffer``
    derives the "was …" bytes. Finished nodes keep their result, as a
    non-reactive Sequence/Fallback holds it, until the final reset.
    """
    frames = []
    done = {}
    bb = {"mission_phase": "init", "door_open": 0,
          "pick_attempts": 0, "lock_status": "locked"}

    def frame(dur, running, failed=()):
        status = dict(done)
        for uid in running:
            status[uid] = RUNNING
        for uid in failed:
            status[uid] = FAILURE
        frames.append((dur, status, dict(bb)))

    frame(3, [1, 2])
    done[2] = SUCCESS
    frame(3, [1, 3])
    done[3] = SUCCESS
    bb["mission_phase"] = "check_door"
    frame(3, [1, 4, 5, 6])
    done[6] = SUCCESS
    done[5] = FAILURE

    bb["mission_phase"] = "unlocking"
    frame(5, [1, 4, 7, 8, 9])
    done[9] = FAILURE

    for attempt in range(1, 6):
        bb["pick_attempts"] = attempt
        frame(4, [1, 4, 7, 8, 10, 11])
        if attempt < 5:
            frame(1, [1, 4, 7, 8, 10], failed=[11])
    done[11] = SUCCESS
    done[10] = SUCCESS
    done[8] = SUCCESS
    done[7] = SUCCESS
    done[4] = SUCCESS

    bb["lock_status"] = "picked"
    bb["door_open"] = 1
    bb["mission_phase"] = "passing_through"
    frame(5, [1, 13])
    done[13] = SUCCESS
    done[1] = SUCCESS

    bb["mission_phase"] = "done"
    frames.append((15, dict(done), dict(bb)))
    frames.append((6, {}, dict(bb)))
    frames.append((12, {}, {"mission_phase": "idle", "door_open": 0,
                            "pick_attempts": 0, "lock_status": "locked"}))
    return frames


def _cycle_ticks(timeline):
    return sum(dur for dur, _, _ in timeline)


CROSSDOOR_TIMELINE = _build_crossdoor_timeline()


def _frame_at(tick, tree):
    """Return the ``({uid: status}, {bb_key: value})`` frame for a given tick."""
    t = tick % tree.cycle_ticks
    for dur, status, bb in tree.timeline:
        if t < dur:
            return status, bb
        t -= dur
    return tree.timeline[-1][1], tree.timeline[-1][2]   # unreachable


# ROS 2 messages as BT.CPP serializes them: JSON tagged with the C++ type name
# at every level, which the dashboard's renderers key on.
DOOR_X = 4.0
PATH_POSES = 8
MOCK_EPOCH_SEC = 1761922    # arbitrary


def _ros_time(seconds):
    sec = int(seconds)
    return {
        "__type": "builtin_interfaces::msg::Time",
        "sec": sec,
        "nanosec": int(round((seconds - sec) * 1e9)),
    }


def _header(seconds, frame_id="map"):
    return {
        "__type": "std_msgs::msg::Header",
        "frame_id": frame_id,
        "stamp": _ros_time(seconds),
    }


def _quaternion(yaw):
    return {
        "__type": "geometry_msgs::msg::Quaternion",
        "x": 0.0, "y": 0.0,
        "z": math.sin(yaw / 2), "w": math.cos(yaw / 2),
    }


def _pose(x, y, yaw):
    return {
        "__type": "geometry_msgs::msg::Pose",
        "position": {"__type": "geometry_msgs::msg::Point", "x": x, "y": y, "z": 0.0},
        "orientation": _quaternion(yaw),
    }


def _pose_stamped(x, y, yaw, seconds):
    return {
        "__type": "geometry_msgs::msg::PoseStamped",
        "header": _header(seconds),
        "pose": _pose(x, y, yaw),
    }


def _accumulated(step, times):
    """Sum ``step`` ``times`` over, keeping a pose integrator's float noise
    (1.2999999999999985), which the dashboard's formatting must hide."""
    total = 0.0
    for _ in range(times):
        total += step
    return total


def _crossdoor_blackboard(tick):
    """Return ``{blackboard_name: {key: value}}`` for the current tick.

    Every value shape a real robot sends: bools as 0/1, a vector, ``__type``
    structs, an unset entry (``None``), ROS messages, float noise, DBL_MAX for
    "no limit", and a private ``_`` key the gateway must drop.
    """
    _status, bb = _frame_at(tick, CROSSDOOR)
    t = tick % CROSSDOOR.cycle_ticks
    seconds = MOCK_EPOCH_SEC + t * 0.1
    robot_x = _accumulated(0.05, t)
    remaining = DOOR_X - robot_x
    step = remaining / PATH_POSES
    return {
        "MainTree": {
            "door_open": bb["door_open"],
            "mission_phase": bb["mission_phase"],
            "tick": t,
            "robot_position": [round(robot_x, 2), 0.5, 1.57],
            "target_pose": {"__type": "Pose2D", "x": 3.0, "y": 0.5, "theta": 1.57},
            "last_error": None,
            "path": {
                "__type": "nav_msgs::msg::Path",
                "header": _header(seconds),
                "poses": [
                    _pose_stamped(robot_x + step * i, 0.5, 0.0, seconds)
                    for i in range(PATH_POSES)
                ],
            },
            "goal": _pose_stamped(DOOR_X, 0.5, math.pi / 2, MOCK_EPOCH_SEC),
            "heading": _quaternion(robot_x * 0.1),
            "distance_to_goal": remaining,
            "distance_to_end_of_route": sys.float_info.max,
            "_debug_internal": "must never reach the dashboard",
        },
        "DoorClosed::7": {
            "pick_attempts": bb["pick_attempts"],
            "lock_status": bb["lock_status"],
        },
    }


# The tree a swap goes to: unmistakably not CrossDoor, but reusing UIDs 1-6, so
# a client that misses the swap paints its statuses on the wrong cards. Its
# <SubTree> has the other two remap kinds: a key remapped to a differently named
# parent key, and a literal.
PATROL_XML = """<root BTCPP_format="4" main_tree_to_execute="PatrolTree">
  <BehaviorTree ID="PatrolTree" _fullpath="PatrolTree">
    <ReactiveSequence name="ReactiveSequence" _uid="1">
      <BatteryOk name="BatteryOk" min_percent="20" _uid="2"/>
      <SubTree ID="VisitWaypoints" waypoint="{next_waypoint}" dwell_msec="1500" _uid="3" _fullpath="VisitWaypoints::3"/>
    </ReactiveSequence>
  </BehaviorTree>
  <BehaviorTree ID="VisitWaypoints" _fullpath="VisitWaypoints::3">
    <SequenceWithMemory name="visitAll" _uid="4">
      <MoveTo name="MoveTo" goal="{waypoint}" speed="0.4" _uid="5"/>
      <Wait name="Dwell" msec="{dwell_msec}" _uid="6"/>
    </SequenceWithMemory>
  </BehaviorTree>
  <TreeNodesModel>
    <Control ID="ReactiveSequence"/>
    <Control ID="SequenceWithMemory"/>
    <Condition ID="BatteryOk">
      <input_port name="min_percent" type="int">Fail below this charge</input_port>
    </Condition>
    <Action ID="MoveTo">
      <input_port name="goal" type="Position2D"/>
      <input_port name="speed" type="double"/>
    </Action>
    <Action ID="Wait">
      <input_port name="msec" type="unsigned int"/>
    </Action>
    <SubTree ID="SubTree">
      <input_port name="_autoremap" type="bool" default="false">If true, all the ports with the same name will be remapped</input_port>
    </SubTree>
  </TreeNodesModel>
</root>"""

PATROL_UIDS = [1, 2, 3, 4, 5, 6]
PATROL_BLACKBOARD_NAMES = ["PatrolTree", "VisitWaypoints::3"]
PATROL_WAYPOINTS = ["dock", "corridor", "lab", "atrium"]


def _build_patrol_timeline():
    """One lap of the patrol: check the battery, then drive-and-dwell per waypoint."""
    frames = []
    for leg, waypoint in enumerate(PATROL_WAYPOINTS):
        bb = {"patrol_leg": leg, "next_waypoint": waypoint,
              "battery_pct": 95 - leg * 7}
        checking = {1: RUNNING, 2: RUNNING}
        driving = {1: RUNNING, 2: SUCCESS, 3: RUNNING, 4: RUNNING, 5: RUNNING}
        dwelling = {1: RUNNING, 2: SUCCESS, 3: RUNNING, 4: RUNNING,
                    5: SUCCESS, 6: RUNNING}
        frames.append((2, checking, dict(bb)))
        frames.append((6, driving, dict(bb)))
        frames.append((3, dwelling, dict(bb)))
    done = {uid: SUCCESS for uid in PATROL_UIDS}
    finished = {"patrol_leg": len(PATROL_WAYPOINTS), "next_waypoint": "dock",
                "battery_pct": 95 - len(PATROL_WAYPOINTS) * 7}
    frames.append((6, done, dict(finished)))
    frames.append((4, {}, dict(finished)))
    return frames


PATROL_TIMELINE = _build_patrol_timeline()


def _patrol_blackboard(tick):
    """The patrol's two boards."""
    _status, bb = _frame_at(tick, PATROL)
    return {
        "PatrolTree": {
            "battery_pct": bb["battery_pct"],
            "patrol_leg": bb["patrol_leg"],
            # Remapped keys live on the parent's board (blackboard.cpp :: getEntry).
            "next_waypoint": bb["next_waypoint"],
            "waypoints": list(PATROL_WAYPOINTS),
            "_debug_internal": "must never reach the dashboard",
        },
        # A literal <SubTree> port is stored on the subtree's own board
        # (xml_parsing.cpp :: recursivelyCreateSubtree).
        "VisitWaypoints::3": {
            "dwell_msec": 1500,
        },
    }


# A subtree inside a subtree, with a never-taken branch at each level, for
# folding. A nested instance path is the parent's, "/", then its own
# (xml_parsing.cpp :: recursivelyCreateSubtree).
NESTED_XML = """<root BTCPP_format="4" main_tree_to_execute="FetchMission">
  <BehaviorTree ID="FetchMission" _fullpath="FetchMission">
    <Sequence name="fetch" _uid="1">
      <BatteryOk name="BatteryOk" min_percent="30" _uid="2"/>
      <Fallback name="getItem" _uid="3">
        <SubTree ID="FetchItem" item="{target_item}" _uid="4" _fullpath="FetchItem::4"/>
        <Sequence name="askForHelp" _uid="17">
          <CallOperator name="CallOperator" item="{target_item}" _uid="18"/>
          <WaitForHandover name="WaitForHandover" _uid="19"/>
        </Sequence>
      </Fallback>
      <DeliverItem name="DeliverItem" item="{target_item}" _uid="20"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="FetchItem" _fullpath="FetchItem::4">
    <Sequence name="fetchSteps" _uid="5">
      <MoveTo name="MoveTo" goal="{shelf}" speed="0.4" _uid="6"/>
      <Fallback name="pickUp" _uid="7">
        <SubTree ID="GraspItem" object="{item}" _uid="8" _fullpath="FetchItem::4/GraspItem::8"/>
        <RetryUntilSuccessful name="retrySuction" num_attempts="2" _uid="15">
          <SuctionPick name="SuctionPick" object="{item}" _uid="16"/>
        </RetryUntilSuccessful>
      </Fallback>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="GraspItem" _fullpath="FetchItem::4/GraspItem::8">
    <Sequence name="grasp" _uid="9">
      <OpenGripper name="OpenGripper" _uid="10"/>
      <Fallback name="grip" _uid="11">
        <CloseGripper name="CloseGripper" object="{object}" _onSuccess="held:=true" _uid="12"/>
        <Timeout name="regripTimeout" msec="2000" _uid="13">
          <Regrip name="Regrip" object="{object}" _uid="14"/>
        </Timeout>
      </Fallback>
    </Sequence>
  </BehaviorTree>
  <TreeNodesModel>
    <Condition ID="BatteryOk">
      <input_port name="min_percent" type="int">Fail below this charge</input_port>
    </Condition>
    <Action ID="CallOperator">
      <input_port name="item" type="std::string"/>
    </Action>
    <Action ID="CloseGripper">
      <input_port name="object" type="std::string"/>
    </Action>
    <Action ID="DeliverItem">
      <input_port name="item" type="std::string"/>
    </Action>
    <Control ID="Fallback"/>
    <Action ID="MoveTo">
      <input_port name="goal" type="Position2D"/>
      <input_port name="speed" type="double"/>
    </Action>
    <Action ID="OpenGripper"/>
    <Action ID="Regrip">
      <input_port name="object" type="std::string"/>
    </Action>
    <Decorator ID="RetryUntilSuccessful">
      <input_port name="num_attempts" type="int">Repeat a failed child up to N times</input_port>
    </Decorator>
    <Control ID="Sequence"/>
    <Action ID="SuctionPick">
      <input_port name="object" type="std::string"/>
    </Action>
    <Decorator ID="Timeout">
      <input_port name="msec" type="unsigned int"/>
    </Decorator>
    <Action ID="WaitForHandover"/>
    <SubTree ID="SubTree">
      <input_port name="_autoremap" type="bool" default="false">If true, all the ports with the same name will be remapped</input_port>
    </SubTree>
  </TreeNodesModel>
</root>"""

NESTED_UIDS = list(range(1, 21))
NESTED_BLACKBOARD_NAMES = ["FetchMission", "FetchItem::4", "FetchItem::4/GraspItem::8"]


def _build_nested_timeline():
    """One fetch, then the finished tree, and a reset. Every fallback's first
    option succeeds."""
    frames = []
    done = {}
    bb = {"target_item": "mug", "battery_pct": 88, "held": 0}

    def frame(dur, running):
        frames.append((dur, {**done, **dict.fromkeys(running, RUNNING)}, dict(bb)))

    frame(2, [1, 2])
    done[2] = SUCCESS
    frame(5, [1, 3, 4, 5, 6])
    done[6] = SUCCESS
    frame(3, [1, 3, 4, 5, 7, 8, 9, 10])
    done[10] = SUCCESS
    frame(4, [1, 3, 4, 5, 7, 8, 9, 11, 12])
    bb["held"] = 1                              # its _onSuccess
    done.update(dict.fromkeys([12, 11, 9, 8, 7, 5, 4, 3], SUCCESS))
    frame(5, [1, 20])
    done.update({20: SUCCESS, 1: SUCCESS})
    frames.append((8, dict(done), dict(bb)))
    frames.append((4, {}, {**bb, "held": 0}))
    return frames


NESTED_TIMELINE = _build_nested_timeline()


def _nested_blackboard(tick):
    """The fetch's three boards."""
    _status, bb = _frame_at(tick, NESTED)
    return {
        "FetchMission": {"target_item": bb["target_item"], "battery_pct": bb["battery_pct"]},
        "FetchItem::4": {"shelf": "shelf_b"},
        "FetchItem::4/GraspItem::8": {"held": bb["held"]},
    }


def _barista_blackboard(tick):
    """The barista's ten boards (``mock_barista``), as they stand at ``tick``."""
    _status, bb = _frame_at(tick, BARISTA)
    return {name: dict(bb[name]) for name in BARISTA_BLACKBOARD_NAMES}


MockTree = collections.namedtuple(
    "MockTree", "name xml uids blackboard_names timeline cycle_ticks blackboard")


def _tree(name, xml, uids, blackboard_names, timeline, blackboard):
    """Bundle one tree's mission state, ``cycle_ticks`` derived."""
    return MockTree(name, xml, uids, blackboard_names, timeline,
                    _cycle_ticks(timeline), blackboard)


CROSSDOOR = _tree("crossdoor", CROSSDOOR_XML, CROSSDOOR_UIDS,
                  CROSSDOOR_BLACKBOARD_NAMES, CROSSDOOR_TIMELINE,
                  _crossdoor_blackboard)
PATROL = _tree("patrol", PATROL_XML, PATROL_UIDS,
               PATROL_BLACKBOARD_NAMES, PATROL_TIMELINE, _patrol_blackboard)
NESTED = _tree("nested", NESTED_XML, NESTED_UIDS,
               NESTED_BLACKBOARD_NAMES, NESTED_TIMELINE, _nested_blackboard)
BARISTA = _tree("barista", BARISTA_XML, BARISTA_UIDS,
                BARISTA_BLACKBOARD_NAMES, BARISTA_TIMELINE, _barista_blackboard)

TREES = {tree.name: tree for tree in (CROSSDOOR, PATROL, NESTED, BARISTA)}


# What ``--switch-every`` cycles through; swapping from another tree enters it.
SWAP_CYCLE = (CROSSDOOR, PATROL)


def _next_tree(tree, cycle=SWAP_CYCLE):
    """The tree a swap moves to next."""
    i = cycle.index(tree) if tree in cycle else -1
    return cycle[(i + 1) % len(cycle)]


def variant_trees():
    """What ``--variants`` cycles through: the barista's edits, then CrossDoor."""
    trees = []
    for name, xml in barista_variants().items():
        rename = renumbered_board if name == "renumbered" else (lambda board: board)
        barista = {rename(board): board for board in BARISTA_BLACKBOARD_NAMES}
        trees.append(_variant(f"barista-{name}", xml, barista))
    return (*trees, CROSSDOOR)


def _variant(name, xml, barista):
    """A barista variant's tree. ``barista`` maps each board to the barista's;
    one the barista lacks (a third Rinse) copies the first Rinse's."""
    root = ET.fromstring(xml)
    names = [block.get("_fullpath") for block in root.findall("BehaviorTree")]
    uids = sorted({int(e.get("_uid")) for e in root.iter() if e.get("_uid")})
    holder = {}

    def blackboard(tick):
        _status, bb = _frame_at(tick, holder["tree"])
        return {n: dict(bb[barista.get(n, "Brew::31/Rinse::33")]) for n in names}

    holder["tree"] = _tree(name, xml, uids, names, build_barista_timeline(xml), blackboard)
    return holder["tree"]


_STATUS_TABLES = {}     # tree name -> STATUS buffer per tick, two laps


def build_status_buffer(tick, tree):
    """Return the STATUS buffer for the current tick.

    Built as the robot builds it, applying each transition from all-IDLE, so
    "was …" is right by construction. From the second lap on the bytes repeat,
    so two laps are computed once.
    """
    table = _STATUS_TABLES.get(tree.name)
    if table is None:
        state, before, table = {uid: IDLE for uid in tree.uids}, {}, []
        for t in range(2 * tree.cycle_ticks):
            after = _frame_at(t, tree)[0]
            for uid in tree.uids:
                if before.get(uid, IDLE) != after.get(uid, IDLE):
                    _apply_transition(state, uid, after.get(uid, IDLE))
            table.append(b"".join(struct.pack(STATUS_RECORD_FORMAT, uid, state[uid])
                                  for uid in tree.uids))
            before = after
        _STATUS_TABLES[tree.name] = table
    cycle = tree.cycle_ticks
    return table[tick if tick < 2 * cycle else cycle + (tick - cycle) % cycle]


def build_blackboard_reply(request_frames, tick, tree):
    """Encode the msgpack payload for a BLACKBOARD request.

    Like the publisher: unknown names are dropped, and no match is nil.
    """
    raw_names = request_frames[1].decode("utf-8", errors="replace") if len(request_frames) >= 2 else ""
    names = [name for name in raw_names.split(";") if name]
    boards = tree.blackboard(tick)
    payload = {name: boards[name] for name in names if name in boards}
    return msgpack.packb(payload or None, use_bin_type=True)


def _live_status(value):
    """A frame status as the publisher's callback sees it: the ``+10`` "was …"
    form is a STATUS-buffer encoding, and on a transition it is plain IDLE."""
    return IDLE if value >= IDLE_TRANSITION else value


class TransitionRecorder:
    """The publisher's transition recording (TOGGLE_RECORDING / GET_TRANSITIONS).

    Diffs consecutive frames: finishing nodes deepest-first, then starting
    nodes root-first, the order a tick visits them. Frames skip the IDLE between
    runs, so it records fewer transitions than a robot, never wrong ones. One
    wall-clock anchor advanced by the monotonic clock keeps the ``start`` reply
    and ``truth`` (every transition, recording or not) on one time base.
    """
    STEP_USEC = 5

    def __init__(self, clock=time.monotonic, wall_clock=time.time, truth=None):
        self._clock = clock
        self._anchor_mono = clock()
        self._anchor_us = int(wall_clock() * 1_000_000)
        self._truth = truth
        self.recording = False
        self._start_us = 0
        self._buffer = collections.deque(maxlen=TRANSITION_BUFFER_MAX)

    def now_us(self):
        """Wall-clock microseconds on the recorder's time base."""
        return self._anchor_us + int((self._clock() - self._anchor_mono) * 1_000_000)

    def start(self):
        """Begin recording; returns the start time the reply carries."""
        self.recording = True
        self._start_us = self.now_us()
        self._buffer.clear()
        return self._start_us

    def stop(self):
        self.recording = False

    def add(self, records):
        """Take ``[(absolute_us, uid, status)]`` transitions, in order."""
        if self._truth and records:
            self._truth(records)
        if self.recording:
            for t_us, uid, status in records:
                # A replayed transition due before the start belongs to none.
                if t_us >= self._start_us:
                    self._buffer.append((t_us - self._start_us, uid, status))

    def record(self, before, after, uids):
        """Record every node whose status differs between two frames."""
        changed = [(uid, _live_status(after.get(uid, IDLE))) for uid in uids
                   if _live_status(before.get(uid, IDLE)) != _live_status(after.get(uid, IDLE))]
        ending = sorted((c for c in changed if c[1] != RUNNING), reverse=True)
        starting = sorted(c for c in changed if c[1] == RUNNING)
        now = self.now_us()
        self.add([(now + i * self.STEP_USEC, uid, status)
                  for i, (uid, status) in enumerate(ending + starting)])

    def drain(self):
        """The GET_TRANSITIONS payload; empties the buffer, like the publisher."""
        payload = b"".join(encode_transition(*t) for t in self._buffer)
        self._buffer.clear()
        return payload


def toggle_recording(request_frames, recorder):
    """Apply a TOGGLE_RECORDING request; returns the reply payload frames,
    ``None`` for the publisher's error. Any word but ``start`` gets no payload."""
    if len(request_frames) != 2:
        return None
    cmd = request_frames[1].decode("utf-8", errors="replace")
    if cmd == RECORDING_START:
        return [str(recorder.start()).encode()]
    if cmd == RECORDING_STOP:
        recorder.stop()
    return []


def _apply_transition(state, uid, status):
    """Update a STATUS-encoded state as groot2_publisher.cpp :: callback does.
    Unlike ``klein.recording.apply_transition``, IDLE on an idle node still
    writes ``10 + IDLE``, as the publisher does."""
    if status == IDLE:
        state[uid] = IDLE_TRANSITION + _live_status(state.get(uid, IDLE))
    else:
        state[uid] = status


# Both publishers give ``handle`` the same face: ``xml``, ``tree_uuid``,
# ``recorder``, ``say``, ``catch_up()``, ``status()``, ``blackboard(frames)``
# and ``start()``.
class ScriptedPublisher:
    """A built-in tree's mission, one tick per STATUS poll.

    A swap is a new publisher, as on a robot: a fresh UUID and a recorder
    that isn't recording.
    """

    def __init__(self, tree, switch_every=0, truth=None, say=print,
                 clock=time.monotonic, wall_clock=time.time, cycle=SWAP_CYCLE):
        self._switch_every = switch_every
        self._cycle = cycle
        self._swap_asked = False
        self._truth = truth
        self._new_recorder = lambda: TransitionRecorder(
            clock=clock, wall_clock=wall_clock, truth=truth)
        self.say = say
        self._become(tree)

    def _become(self, tree):
        self.tree, self.tick = tree, 0
        # Per publisher, like Groot2Publisher::serverLoop's CreateRandomUUID():
        # a constant would make a restart onto another tree invisible.
        self.tree_uuid = os.urandom(TREE_UUID_SIZE)
        self.recorder = self._new_recorder()

    def start(self):
        """Come up: the truth log's publisher line, then the transitions from
        all-IDLE into the first frame, as real as any later one."""
        if self._truth:
            self._truth.publisher(self.tree.name, self.tree_uuid, self.recorder.now_us())
        self.recorder.record({}, _frame_at(0, self.tree)[0], self.tree.uids)

    @property
    def xml(self):
        return self.tree.xml

    def catch_up(self):
        """Nothing to do: the mission only moves on STATUS polls."""

    def status(self):
        """This tick's STATUS buffer; then the mission steps, maybe swapping."""
        buffer = build_status_buffer(self.tick, self.tree)
        before = _frame_at(self.tick, self.tree)[0]
        self.tick += 1
        self.recorder.record(before, _frame_at(self.tick, self.tree)[0], self.tree.uids)
        if self._swap_asked or (self._switch_every and self.tick % self._switch_every == 0):
            # After this reply's header is built: the next reply is the first
            # with the new UUID, as with a restarted publisher.
            self._swap_asked = False
            self._become(_next_tree(self.tree, self._cycle))
            self.start()
            self.say(f"[mock_robot] swapped to the {self.tree.name} tree "
                     f"({len(self.tree.uids)} nodes, new publisher UUID)")
        return buffer

    def blackboard(self, request_frames):
        return build_blackboard_reply(request_frames, self.tick, self.tree)

    def swap_soon(self):
        """Swap to the next tree at the next STATUS poll (SIGUSR1)."""
        self._swap_asked = True


class ReplayPublisher:
    """``--replay``: publish a recorded ``.btlog`` as if its tree were running now.

    Transitions are re-emitted at their recorded times, looping, and STATUS is
    the state they leave, so ``S`` and ``t`` agree. Time advances only when a
    request arrives, invisibly to the client. Raises ValueError for a bad file.
    """
    LOOP_GAP_USEC = 2_000_000   # t11_groot_howto sleeps 2 s between missions

    def __init__(self, data, truth=None, say=print,
                 clock=time.monotonic, wall_clock=time.time):
        self._truth = truth
        self.say = say
        self.recorder = TransitionRecorder(clock=clock, wall_clock=wall_clock, truth=truth)
        log = read_btlog(data)
        self.xml, self._records = log.xml, log.records
        if not self._records:
            raise ValueError("it holds no transitions")
        self.uids = sorted({int(el.get("_uid")) for el in ET.fromstring(self.xml).iter()
                            if el.get("_uid")})
        self.tree_uuid = os.urandom(TREE_UUID_SIZE)     # see ScriptedPublisher
        self.t0 = self.recorder.now_us()    # the file's offset 0, first lap
        self.period = self._records[-1][0] + self.LOOP_GAP_USEC
        self._next = 0          # index into the endless looped record stream
        self.state = {uid: IDLE for uid in self.uids}

    def start(self):
        """Come up: the truth log's publisher line."""
        if self._truth:
            self._truth.publisher("replay", self.tree_uuid, self.t0)

    def catch_up(self):
        """Apply, and record, every transition now due."""
        now = self.recorder.now_us()
        emitted = []
        while True:
            lap, i = divmod(self._next, len(self._records))
            offset, uid, status = self._records[i]
            t_us = self.t0 + lap * self.period + offset
            if t_us > now:
                break
            _apply_transition(self.state, uid, status)
            emitted.append((t_us, uid, status))
            self._next += 1
        self.recorder.add(emitted)

    def status(self):
        return b"".join(struct.pack(STATUS_RECORD_FORMAT, uid, self.state[uid])
                        for uid in self.uids)

    def blackboard(self, request_frames):
        """A file carries no blackboard: nil, the publisher's no-match answer."""
        return msgpack.packb(None)


class TruthLog:
    """``--truth-log``: append every transition, as ``absolute_us uid status``
    lines, plus a ``# publisher`` line whenever a new publisher appears."""

    def __init__(self, path):
        self._file = open(path, "a", buffering=1)

    def publisher(self, name, tree_uuid, now_us):
        self._file.write(f"# publisher {name} uuid={tree_uuid.hex()} t={now_us}\n")

    def __call__(self, records):
        self._file.write("".join(f"{t} {uid} {status}\n" for t, uid, status in records))
        self._file.flush()

    def close(self):
        self._file.close()


class RequestLog:
    """``--log-requests``: count requests by type and print a line per second."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._since = clock()
        self._counts = collections.Counter()

    def add(self, req_type):
        self._counts[chr(req_type) if 32 < req_type < 127 else f"0x{req_type:02x}"] += 1
        now = self._clock()
        if now - self._since >= 1.0:
            rate = "  ".join(f"{k}={v / (now - self._since):.1f}/s"
                             for k, v in sorted(self._counts.items()))
            print(f"[mock_robot] requests: {rate}")
            self._since, self._counts = now, collections.Counter()


# For reproducible unit tests; a running mock draws one per publisher.
DEFAULT_TREE_UUID = bytes(range(TREE_UUID_SIZE))


def reply_header(request_first_frame, tree_uuid=DEFAULT_TREE_UUID):
    """Build the reply header: the request's header echoed back, then the tree UUID."""
    if len(request_first_frame) >= REQUEST_HEADER_SIZE:
        _proto, req_type, unique_id = struct.unpack(
            HEADER_FORMAT, request_first_frame[:REQUEST_HEADER_SIZE])
    else:
        req_type, unique_id = 0, 0
    return struct.pack(HEADER_FORMAT, PROTOCOL_ID, req_type, unique_id) + tree_uuid


def _request_type(frames):
    """The request type byte, 0 if there is none."""
    header = frames[0] if frames else b""
    return header[1] if len(header) >= 2 else 0


def handle(publisher, frames):
    """Answer one request: its frames in, the reply frames out, no socket."""
    req_type = _request_type(frames)
    publisher.catch_up()
    # Built first: a STATUS poll can swap the tree, and its own reply still
    # carries the old UUID.
    header = reply_header(frames[0] if frames else b"", publisher.tree_uuid)
    if req_type == REQ_FULLTREE:
        return [header, publisher.xml.encode("utf-8")]
    if req_type == REQ_STATUS:
        return [header, publisher.status()]
    if req_type == REQ_BLACKBOARD:
        return [header, publisher.blackboard(frames)]
    if req_type == REQ_TOGGLE_RECORDING:
        payload = toggle_recording(frames, publisher.recorder)
        if payload is None:
            return [b"error", b"must be 2 parts message"]
        publisher.say(f"[mock_robot] transition recording "
                      f"{'on' if publisher.recorder.recording else 'off'}")
        return [header, *payload]
    if req_type == REQ_GET_TRANSITIONS:
        return [header, publisher.recorder.drain()]
    return [b"error", b"unsupported request"]


def _parse_args():
    """``(parser, args)``: the parser too, for later usage errors."""
    ap = argparse.ArgumentParser(description="Fake BehaviorTree.CPP publisher for testing klein.")
    ap.add_argument("--host", default="*", help="bind address (default: * = all interfaces)")
    ap.add_argument("--port", type=int, default=1667, help="ZeroMQ REP port (default: 1667)")
    ap.add_argument("--tree", choices=sorted(TREES), default="barista",
                    help="which tree to publish: barista (a robot barista, "
                         "76 nodes, failing now and then), crossdoor (t11's "
                         "CrossDoor), patrol (a small second tree, what "
                         "--switch-every swaps to), or nested (a fetch mission "
                         "with a subtree inside a subtree, some branches never "
                         "run). Default: barista")
    ap.add_argument("--switch-every", type=int, default=0, metavar="TICKS",
                    help="swap between crossdoor and patrol (with --variants, "
                         "the barista's edits) every N status polls, publishing "
                         "a fresh tree UUID — what a robot loading a different "
                         "tree looks like on the wire. A tick is one STATUS "
                         "request, so at klein's 10 Hz poll N=200 is about 20s. "
                         "Ticks only advance while a dashboard is connected, "
                         "since klein idles its pollers otherwise. 0 = never "
                         "(default).")
    ap.add_argument("--variants", action="store_true",
                    help="publish edits of the barista instead, in turn: a node "
                         "renamed, nodes removed, nodes added, a sequence moved, "
                         "two subtrees reordered, a third Rinse, every uid "
                         "renumbered, then crossdoor; --switch-every or SIGUSR1 "
                         "moves to the next")
    ap.add_argument("--log-requests", action="store_true",
                    help="print, once a second, how many requests of each type "
                         "arrived — handy for seeing what a client like Groot2 "
                         "actually sends")
    ap.add_argument("--truth-log", metavar="FILE",
                    help="append every transition the mock makes to FILE as "
                         "'absolute_us uid status' lines, whether or not a "
                         "client is recording — the ground truth tests compare "
                         "a client's recording against")
    ap.add_argument("--replay", metavar="FILE.btlog",
                    help="publish a recorded FileLogger2 file instead of a "
                         "built-in tree: its XML for FULLTREE, its transitions "
                         "re-emitted in real time (looping) for STATUS and "
                         "GET_TRANSITIONS")
    args = ap.parse_args()
    if args.replay and (args.switch_every or args.variants):
        ap.error("--replay cannot be combined with --switch-every or --variants")
    return ap, args


def _publisher(ap, args, truth):
    """The publisher the flags ask for; a bad ``--replay`` file is a usage error."""
    if args.variants:
        cycle = variant_trees()
        return ScriptedPublisher(cycle[0], args.switch_every, truth=truth, cycle=cycle)
    if not args.replay:
        return ScriptedPublisher(TREES[args.tree], args.switch_every, truth=truth)
    try:
        with open(args.replay, "rb") as f:
            return ReplayPublisher(f.read(), truth=truth)
    except (OSError, ValueError) as exc:
        ap.error(f"cannot replay {args.replay}: {exc}")


def _announce(args, endpoint, publisher):
    print(f"[mock_robot] publisher listening on {endpoint}")
    if args.replay:
        print(f"[mock_robot] replaying {args.replay} ({len(publisher.uids)} nodes, "
              f"looping)")
    else:
        subtrees = len(ET.fromstring(publisher.xml).findall("BehaviorTree//SubTree"))
        print(f"[mock_robot] tree: {publisher.tree.name} "
              f"({len(publisher.tree.uids)} nodes, {subtrees} "
              f"subtree{'' if subtrees == 1 else 's'})")
    if args.switch_every > 0:
        print(f"[mock_robot] swapping trees every {args.switch_every} status polls")
    print(f"[mock_robot] run:  klein-bt --robot-port {args.port}")


def main():
    ap, args = _parse_args()
    truth = TruthLog(args.truth_log) if args.truth_log else None
    publisher = _publisher(ap, args, truth)     # before the bind
    ctx = zmq.Context()
    sock = ctx.socket(zmq.REP)
    endpoint = f"tcp://{args.host}:{args.port}"
    sock.bind(endpoint)
    # Only once the port is ours, so a failed launch leaves no truth log.
    publisher.start()
    _announce(args, endpoint, publisher)
    if hasattr(signal, "SIGUSR1") and hasattr(publisher, "swap_soon"):
        signal.signal(signal.SIGUSR1, lambda _sig, _frame: publisher.swap_soon())

    request_log = RequestLog() if args.log_requests else None
    try:
        while True:
            frames = sock.recv_multipart()
            if request_log:
                request_log.add(_request_type(frames))
            sock.send_multipart(handle(publisher, frames))
    except KeyboardInterrupt:
        print("\n[mock_robot] shutting down.")
    finally:
        sock.close(linger=0)
        ctx.term()
        if truth:
            truth.close()


if __name__ == "__main__":
    main()
