"""mock_robot.py — a fake BehaviorTree.CPP Groot2 publisher for testing klein.

Implements just enough of that wire protocol (FULLTREE + STATUS + BLACKBOARD,
plus TOGGLE_RECORDING + GET_TRANSITIONS, over a ZeroMQ REP socket) to drive the klein dashboard with no real robot. By
default it runs a robot *barista*: 76 nodes, 7 subtrees (one used twice), a
script of orders that fail now and then, at the root too. Watch RUNNING,
SUCCESS, FAILURE and IDLE-transition ("was …") states live, plus blackboard
values that evolve with each order.

``--tree crossdoor`` replays the *CrossDoor* mission from BehaviorTree.CPP's
``examples/t11_groot_howto.cpp`` — the canonical tutorial, and the tree the
tests use. It can also publish a *second*, quite different tree, and swap
between the two mid-run the way a robot loading a new mission does — a fresh
publisher UUID and all — so klein's re-handshake can be watched with no C++ in
the loop. A fourth tree, ``nested``, holds a subtree inside a subtree, for the
dashboard's folds.

Usage:
    klein-bt-mock                       # bind tcp://*:1667 (BT.CPP's default)
    klein-bt-mock --port 1777           # use another port (e.g. real robot on 1667)
    klein-bt-mock --tree crossdoor      # t11's CrossDoor mission instead
    klein-bt-mock --tree patrol         # publish the other tree instead
    klein-bt-mock --tree nested         # a subtree inside a subtree (for folding)
    klein-bt-mock --switch-every 200    # swap trees every 200 status polls (~20s)
    klein-bt-mock --log-requests        # print which requests a client sends, per second
    klein-bt-mock --truth-log t.log     # write every transition it makes (test ground truth)
    klein-bt-mock --replay run.btlog    # publish a recorded .btlog, in real time, looping
    python -m klein.mock_robot          # equivalent, without the console script

Then, in another shell:
    klein-bt --robot-port <same-port>
"""
import argparse
import collections
import math
import os
import random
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

# The CrossDoor tree from examples/t11_groot_howto.cpp, with the integer _uid
# attributes BehaviorTree.CPP stamps on every node in a FULLTREE reply. UIDs are
# assigned in creation order (depth-first), exactly as BT.CPP does, so they line
# up with the status records below. The DoorClosed subtree is stitched in place
# by klein, unrolling to 13 nodes total — matching the real example.
#
# ``_fullpath`` is the subtree *instance path*, which doubles as the blackboard
# name in a BLACKBOARD request. Real robots stamp it on every <BehaviorTree>
# block and on the <SubTree> element that references it (hence the duplicate
# "DoorClosed::7" below, which klein dedupes).
#
# The nodes also carry ports, the way a real robot serializes them next to the
# _uid, so the dashboard's node cards have the same variety to draw: an output
# port bound to a blackboard key (UpdatePosition's ``pos``), the scripting hooks
# BT.CPP writes out of a node's pre/post-conditions (IsDoorClosed's ``_skipIf``,
# PickLock's ``_onSuccess``), a <SubTree> remapping a child key onto its
# parent's board (``door_open`` — remapped keys live in the parent, which is why
# the DoorClosed board further down does not list it), and a node with more
# ports than fit on a card (PassThroughDoor), for the truncation and the hover
# tooltip. Deliberately left bare: the control nodes, OpenDoor and SmashDoor.
# (The fixture groot2_mock.btlog pins this XML, so tryOpen has no _onSuccess here.)
#
# The <TreeNodesModel> at the end declares each node's category. A real reply
# lists every registered node, ~45 builtins included; the mock lists only the
# types this tree uses. These are the real CrossDoor registrations
# (sample_nodes/crossdoor_nodes.cpp :: CrossDoor::registerNodes): SmashDoor is
# a Condition while the equally childless OpenDoor is an Action, which is why a
# category cannot be inferred from the tree's shape. All five categories appear,
# so a robot-free run exercises every style the dashboard draws.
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

# Blackboard names the mock serves, in FULLTREE order (what klein derives from
# the _fullpath attributes above).
CROSSDOOR_BLACKBOARD_NAMES = ["MainTree", "DoorClosed::7"]

# Every UID in the tree, in order (the publisher reports status for all of them).
# SmashDoor (12) is the never-taken branch: PickLock always cracks it first.
CROSSDOOR_UIDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]

# Status values used by the animation, derived from the shared protocol enum.
IDLE = NodeStatus.IDLE
RUNNING = NodeStatus.RUNNING
SUCCESS = NodeStatus.SUCCESS
FAILURE = NodeStatus.FAILURE


def _build_crossdoor_timeline():
    """Build the mission as ``(duration_ticks, {uid: status}, {bb_key: value})``.

    Frames hold live statuses only; nodes absent from a frame are IDLE. The
    "was …" bytes STATUS reports are derived from the frame-to-frame transitions
    (see ``build_status_buffer``), never written here. This mirrors the deterministic CrossDoor
    run: the door starts closed and locked, so OpenDoor fails, PickLock retries
    (failing four times, cracking it on the fifth), and the robot then passes
    through. Completed nodes keep their SUCCESS/FAILURE color — a non-reactive
    Sequence/Fallback holds a finished child's result — so a colored trail grows
    as the mission advances; a final reset drops everything back to IDLE.

    Each frame also carries the mission's blackboard values at that moment, so
    the values the dashboard shows stay in lockstep with the node colors rather
    than being reconstructed from hard-coded tick ranges.
    """
    frames = []
    done = {}   # uid -> solid terminal status, accumulated as nodes complete
    bb = {"mission_phase": "init", "door_open": 0,
          "pick_attempts": 0, "lock_status": "locked"}

    def frame(dur, running, failed=()):
        status = dict(done)
        for uid in running:
            status[uid] = RUNNING
        for uid in failed:
            status[uid] = FAILURE
        frames.append((dur, status, dict(bb)))

    frame(3, [1, 2])                    # Script sets a blackboard flag
    done[2] = SUCCESS
    frame(3, [1, 3])                    # UpdatePosition
    done[3] = SUCCESS
    bb["mission_phase"] = "check_door"
    frame(3, [1, 4, 5, 6])             # IsDoorClosed under Inverter/Fallback: door IS closed
    done[6] = SUCCESS                   # IsDoorClosed -> SUCCESS (closed)
    done[5] = FAILURE                   # ...which the Inverter negates: the door is not open

    bb["mission_phase"] = "unlocking"
    frame(5, [1, 4, 7, 8, 9])          # into the DoorClosed subtree: OpenDoor tries first
    done[9] = FAILURE                   # OpenDoor -> FAILURE (the door is locked)

    for attempt in range(1, 6):        # RetryUntilSuccessful drives PickLock, 5 attempts
        bb["pick_attempts"] = attempt
        frame(4, [1, 4, 7, 8, 10, 11]) # PickLock working (pulsing amber)
        if attempt < 5:
            frame(1, [1, 4, 7, 8, 10], failed=[11])   # this attempt failed (red flash)
    done[11] = SUCCESS                  # PickLock cracked it on the fifth try
    done[10] = SUCCESS                  # RetryUntilSuccessful -> SUCCESS
    done[8] = SUCCESS                   # Fallback "tryOpen" -> SUCCESS (door_open:=true)
    done[7] = SUCCESS                   # DoorClosed subtree -> SUCCESS
    done[4] = SUCCESS                   # the outer Fallback -> SUCCESS

    bb["lock_status"] = "picked"         # the lock gave way...
    bb["door_open"] = 1                  # ...so the Script's flag is now true
    bb["mission_phase"] = "passing_through"
    frame(5, [1, 13])                   # PassThroughDoor: the door is open now
    done[13] = SUCCESS
    done[1] = SUCCESS                   # the mission Sequence -> SUCCESS

    bb["mission_phase"] = "done"
    frames.append((15, dict(done), dict(bb)))   # hold the completed mission to be read
    # Reset: the whole tree drops back to IDLE (STATUS shows each node's last result).
    frames.append((6, {}, dict(bb)))
    # Idle pause before the next lap: the blackboard reverts to its initial state
    # (the next lap's Script re-runs door_open:=false).
    frames.append((12, {}, {"mission_phase": "idle", "door_open": 0,
                            "pick_attempts": 0, "lock_status": "locked"}))
    return frames


def _cycle_ticks(timeline):
    return sum(dur for dur, _, _ in timeline)


CROSSDOOR_TIMELINE = _build_crossdoor_timeline()


def _frame_at(tick, tree):
    """Return the ``({uid: status}, {bb_key: value})`` frame for a given tick.

    Walks the tree's looping mission timeline. Shared by the status and
    blackboard builders so the two can never disagree about where the mission is.
    """
    t = tick % tree.cycle_ticks
    for dur, status, bb in tree.timeline:
        if t < dur:
            return status, bb
        t -= dur
    return tree.timeline[-1][1], tree.timeline[-1][2]   # unreachable: durations sum to cycle_ticks


# --------------------------------------------------------------------------- #
# ROS-shaped values
# --------------------------------------------------------------------------- #
# A real ROS 2 robot puts whole messages on its blackboard, and BehaviorTree.CPP
# serializes each one to JSON tagged with its C++ type name — nested all the way
# down, so a Path carries a Header which carries a Time. The dashboard's
# renderers key on those tags, so the mock has to produce the same shapes.
DOOR_X = 4.0                # where the door is; the mission drives toward it
PATH_POSES = 8              # waypoints between the robot and the door
MOCK_EPOCH_SEC = 1761922    # an arbitrary fixed wall-clock second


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
    """Sum ``step`` ``times`` over, keeping the float noise a real robot has.

    Repeated addition is how a pose integrator actually advances, and it is what
    turns a tidy 1.3 into 1.2999999999999985 — the noise the dashboard's number
    formatting exists to hide.
    """
    total = 0.0
    for _ in range(times):
        total += step
    return total


def _crossdoor_blackboard(tick):
    """Return ``{blackboard_name: {key: value}}`` for the current tick.

    Covers the value shapes a real robot can send, so the dashboard's rendering
    is exercised end to end: ints (BT.CPP stores bools as 0/1), strings, floats,
    a vector, a JSON-registered struct (tagged with ``__type``), and an entry
    that is declared but never written (``None``). ``_debug_internal`` is a
    private key: the gateway must filter it out before it reaches the browser.

    It also carries the ROS 2 messages the renderers know how to summarize — a
    live ``nav_msgs::msg::Path``, a ``PoseStamped``, a ``Quaternion`` — plus the
    two float cases that are unreadable raw: accumulated noise, and the DBL_MAX
    sentinel BT.CPP ports use for "no limit".
    """
    _status, bb = _frame_at(tick, CROSSDOOR)
    t = tick % CROSSDOOR.cycle_ticks
    seconds = MOCK_EPOCH_SEC + t * 0.1
    # The robot creeps toward the door, so the path ahead of it shortens and the
    # distance-to-goal ticks down — both visibly live in the panel.
    robot_x = _accumulated(0.05, t)
    remaining = DOOR_X - robot_x
    step = remaining / PATH_POSES
    return {
        "MainTree": {
            "door_open": bb["door_open"],
            "mission_phase": bb["mission_phase"],
            "tick": t,
            # Advances every tick: a streaming row, marked steadily.
            "robot_position": [round(robot_x, 2), 0.5, 1.57],
            # Static: proves unchanged rows stay quiet while their neighbours change.
            "target_pose": {"__type": "Pose2D", "x": 3.0, "y": 0.5, "theta": 1.57},
            "last_error": None,             # unset -> renders "(not shown)"
            "path": {
                "__type": "nav_msgs::msg::Path",
                "header": _header(seconds),
                "poses": [
                    _pose_stamped(robot_x + step * i, 0.5, 0.0, seconds)
                    for i in range(PATH_POSES)
                ],
            },
            # Stamped once at mission start, so this row stays quiet too.
            "goal": _pose_stamped(DOOR_X, 0.5, math.pi / 2, MOCK_EPOCH_SEC),
            "heading": _quaternion(robot_x * 0.1),
            "distance_to_goal": remaining,
            # DBL_MAX: what a "no limit" double port reports until something sets it.
            "distance_to_end_of_route": sys.float_info.max,
            "_debug_internal": "must never reach the dashboard",
        },
        "DoorClosed::7": {
            "pick_attempts": bb["pick_attempts"],
            "lock_status": bb["lock_status"],
        },
    }


# --------------------------------------------------------------------------- #
# A second tree, so a tree *swap* can be watched without a real robot
# --------------------------------------------------------------------------- #
# Deliberately small — its job is to prove the reload works, not to be a second
# showpiece mission. What matters is that it is unmistakably *not* CrossDoor:
# different node names, types and count, different board names, and a different
# root. It reuses UIDs 1-6, which is the point: before klein learned to watch
# the tree UUID, these UIDs' statuses landed on CrossDoor's cards, so Script and
# UpdatePosition lit up with a patrol robot's telemetry. It keeps one <SubTree>
# so nested boards and the subtree region rendering stay exercised, with the
# other two remap kinds: ``waypoint`` points at the parent's ``next_waypoint``,
# ``dwell_msec`` is a literal stored on the subtree's own board.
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
    """One lap of the patrol: check the battery, then drive-and-dwell per waypoint.

    Generated rather than hand-choreographed like CrossDoor's — this tree exists
    to be visibly different, not to be a second tutorial.
    """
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
    # The lap completes, then the whole tree drops back to IDLE — the same
    # reset CrossDoor ends on.
    done = {uid: SUCCESS for uid in PATROL_UIDS}
    finished = {"patrol_leg": len(PATROL_WAYPOINTS), "next_waypoint": "dock",
                "battery_pct": 95 - len(PATROL_WAYPOINTS) * 7}
    frames.append((6, done, dict(finished)))
    frames.append((4, {}, dict(finished)))
    return frames


PATROL_TIMELINE = _build_patrol_timeline()


def _patrol_blackboard(tick):
    """The patrol's two boards. Small on purpose — the ROS-shaped value zoo
    above belongs to CrossDoor, which is still the tree that exercises it."""
    _status, bb = _frame_at(tick, PATROL)
    return {
        "PatrolTree": {
            "battery_pct": bb["battery_pct"],
            "patrol_leg": bb["patrol_leg"],
            # The subtree reads it as {waypoint}: a remapped key lives on the
            # parent's board (blackboard.cpp :: getEntry, createEntryImpl).
            "next_waypoint": bb["next_waypoint"],
            "waypoints": list(PATROL_WAYPOINTS),
            "_debug_internal": "must never reach the dashboard",
        },
        # Only the <SubTree> port set to a literal: BT.CPP stores it on the
        # subtree's own board (xml_parsing.cpp :: recursivelyCreateSubtree).
        "VisitWaypoints::3": {
            "dwell_msec": 1500,
        },
    }


# --------------------------------------------------------------------------- #
# A third tree, with a subtree inside a subtree
# --------------------------------------------------------------------------- #
# For folding: a fetch mission whose FetchItem subtree holds a GraspItem
# subtree, so the dashboard has a fold inside a fold, and at each of the three
# levels a branch the mission never takes (askForHelp, retrySuction,
# regripTimeout: the fallbacks' second options, never needed) for the
# dashboard's V to leave folded. UIDs follow BT.CPP's creation order, the
# subtree's nodes right after its <SubTree>; a nested instance path is its
# parent's, "/", then its own (xml_parsing.cpp :: recursivelyCreateSubtree).
# GraspItem's {object} is FetchItem's {item}, which is the root's
# {target_item}: a key remapped through two levels.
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
    """One fetch: the battery, the drive to the shelf, the grasp in the
    nested subtree, the delivery; then the finished tree, and a reset. Every
    fallback's first option succeeds, so the second ones never run."""
    frames = []
    done = {}
    bb = {"target_item": "mug", "battery_pct": 88, "held": 0}

    def frame(dur, running):
        frames.append((dur, {**done, **dict.fromkeys(running, RUNNING)}, dict(bb)))

    frame(2, [1, 2])                            # BatteryOk
    done[2] = SUCCESS
    frame(5, [1, 3, 4, 5, 6])                   # MoveTo the shelf, in FetchItem
    done[6] = SUCCESS
    frame(3, [1, 3, 4, 5, 7, 8, 9, 10])         # OpenGripper, in GraspItem
    done[10] = SUCCESS
    frame(4, [1, 3, 4, 5, 7, 8, 9, 11, 12])     # CloseGripper
    bb["held"] = 1                              # its _onSuccess
    done.update(dict.fromkeys([12, 11, 9, 8, 7, 5, 4, 3], SUCCESS))
    frame(5, [1, 20])                           # DeliverItem
    done.update({20: SUCCESS, 1: SUCCESS})
    frames.append((8, dict(done), dict(bb)))    # the finished fetch, to be read
    frames.append((4, {}, {**bb, "held": 0}))   # reset
    return frames


NESTED_TIMELINE = _build_nested_timeline()


def _nested_blackboard(tick):
    """The fetch's three boards: one per subtree instance."""
    _status, bb = _frame_at(tick, NESTED)
    return {
        "FetchMission": {"target_item": bb["target_item"], "battery_pct": bb["battery_pct"]},
        "FetchItem::4": {"shelf": "shelf_b"},
        "FetchItem::4/GraspItem::8": {"held": bb["held"]},
    }


# --------------------------------------------------------------------------- #
# The barista: the default tree, about the size of a real robot's
# --------------------------------------------------------------------------- #
# A robot barista: 76 nodes, 7 subtrees, one of them (Rinse) used twice, by
# Brew and by Clean, so klein unrolls two copies with their own instance paths
# and uids; BT.CPP writes each instance as its own <BehaviorTree> block. A
# regrasp fallback under a retry, milk only for the drinks that take it, and a
# restock when the beans run low. Its orders fail now and then, at the root too.
# WaitForOrder and ParseOrder write the order keys; every subtree reaches them
# through a remap, so they live on the root's board.
BARISTA_XML = """<root BTCPP_format="4" main_tree_to_execute="BaristaMission">
  <BehaviorTree ID="BaristaMission" _fullpath="BaristaMission">
    <Sequence name="barista" _uid="1">
      <Sequence name="safetyChecks" _uid="2">
        <EStopReleased name="EStopReleased" _uid="3"/>
        <DoorClosed name="DoorClosed" _uid="4"/>
        <ArmCalibrated name="ArmCalibrated" _uid="5"/>
      </Sequence>
      <Fallback name="ensureSupplies" _uid="6">
        <SuppliesOk name="SuppliesOk" min_beans_g="200" min_milk_ml="500" _uid="7"/>
        <SubTree ID="Restock" _uid="8" _fullpath="Restock::8"/>
      </Fallback>
      <SubTree ID="TakeOrder" order="{order}" drink="{drink}" cup_size="{cup_size}" _uid="13" _fullpath="TakeOrder::13"/>
      <SubTree ID="PlaceCup" cup_size="{cup_size}" _uid="19" _fullpath="PlaceCup::19"/>
      <SubTree ID="Brew" _uid="31" _fullpath="Brew::31"/>
      <SubTree ID="Milk" drink="{drink}" _uid="44" _fullpath="Milk::44"/>
      <SubTree ID="Serve" drink="{drink}" order="{order}" _uid="54" _fullpath="Serve::54"/>
      <SubTree ID="Clean" _uid="64" _fullpath="Clean::64"/>
      <Sequence name="report" _uid="74">
        <LogOrder name="LogOrder" order="{order}" _uid="75"/>
        <UpdateStock name="UpdateStock" _uid="76"/>
      </Sequence>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Restock" _fullpath="Restock::8">
    <Sequence name="restock" _uid="9">
      <NotifyStaff name="NotifyStaff" _uid="10"/>
      <WaitForRestock name="WaitForRestock" _uid="11"/>
      <RecountStock name="RecountStock" _uid="12"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="TakeOrder" _fullpath="TakeOrder::13">
    <Sequence name="takeOrder" _uid="14">
      <WaitForOrder name="WaitForOrder" order="{order}" _uid="15"/>
      <ParseOrder name="ParseOrder" order="{order}" drink="{drink}" cup_size="{cup_size}" _uid="16"/>
      <PaymentOk name="PaymentOk" _uid="17"/>
      <PrintTicket name="PrintTicket" _uid="18"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="PlaceCup" _fullpath="PlaceCup::19">
    <Sequence name="placeCup" _uid="20">
      <MoveToCupStack name="MoveToCupStack" _uid="21"/>
      <RetryUntilSuccessful name="pickCupRetry" num_attempts="2" _uid="22">
        <Fallback name="pickCup" _uid="23">
          <GraspCup name="GraspCup" size="{cup_size}" _uid="24"/>
          <Sequence name="regrasp" _uid="25">
            <OpenGripper name="OpenGripper" _uid="26"/>
            <ReapproachCup name="ReapproachCup" _uid="27"/>
            <GraspCup name="GraspCup" size="{cup_size}" _uid="28"/>
          </Sequence>
        </Fallback>
      </RetryUntilSuccessful>
      <PlaceUnderSpout name="PlaceUnderSpout" _uid="29"/>
      <CupDetected name="CupDetected" _uid="30"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Rinse" _fullpath="Brew::31/Rinse::33">
    <Sequence name="rinse" _uid="34">
      <OpenValve name="OpenValve" _uid="35"/>
      <FlushWater name="FlushWater" _uid="36"/>
      <CloseValve name="CloseValve" _uid="37"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Brew" _fullpath="Brew::31">
    <Sequence name="brew" _uid="32">
      <SubTree ID="Rinse" _uid="33" _fullpath="Brew::31/Rinse::33"/>
      <GrindBeans name="GrindBeans" grams="18" _uid="38"/>
      <DoseGrounds name="DoseGrounds" _uid="39"/>
      <TampGrounds name="TampGrounds" force_n="150" _uid="40"/>
      <LockPortafilter name="LockPortafilter" _uid="41"/>
      <ExtractShot name="ExtractShot" target_s="28" _uid="42"/>
      <ShotTimeOk name="ShotTimeOk" _uid="43"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Milk" _fullpath="Milk::44">
    <Fallback name="milkIfNeeded" _uid="45">
      <IsBlackCoffee name="IsBlackCoffee" drink="{drink}" _uid="46"/>
      <Sequence name="steamMilk" _uid="47">
        <FetchMilkJug name="FetchMilkJug" _uid="48"/>
        <PourMilkIntoJug name="PourMilkIntoJug" ml="180" _uid="49"/>
        <InsertSteamWand name="InsertSteamWand" _uid="50"/>
        <SteamMilk name="SteamMilk" target_c="60" _uid="51"/>
        <MilkTempOk name="MilkTempOk" _uid="52"/>
        <PurgeSteamWand name="PurgeSteamWand" _uid="53"/>
      </Sequence>
    </Fallback>
  </BehaviorTree>
  <BehaviorTree ID="Serve" _fullpath="Serve::54">
    <Sequence name="serve" _uid="55">
      <Fallback name="topping" _uid="56">
        <IsBlackCoffee name="IsBlackCoffee" drink="{drink}" _uid="57"/>
        <Sequence name="pourMilk" _uid="58">
          <PourMilk name="PourMilk" _uid="59"/>
          <DrawLatteArt name="DrawLatteArt" _uid="60"/>
        </Sequence>
      </Fallback>
      <MoveCupToCounter name="MoveCupToCounter" _uid="61"/>
      <CallCustomer name="CallCustomer" order="{order}" _uid="62"/>
      <WaitForPickup name="WaitForPickup" _uid="63"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Rinse" _fullpath="Clean::64/Rinse::67">
    <Sequence name="rinse" _uid="68">
      <OpenValve name="OpenValve" _uid="69"/>
      <FlushWater name="FlushWater" _uid="70"/>
      <CloseValve name="CloseValve" _uid="71"/>
    </Sequence>
  </BehaviorTree>
  <BehaviorTree ID="Clean" _fullpath="Clean::64">
    <Sequence name="clean" _uid="65">
      <KnockOutPuck name="KnockOutPuck" _uid="66"/>
      <SubTree ID="Rinse" _uid="67" _fullpath="Clean::64/Rinse::67"/>
      <WipeSteamWand name="WipeSteamWand" _uid="72"/>
      <EmptyDripTray name="EmptyDripTray" _uid="73"/>
    </Sequence>
  </BehaviorTree>
  <TreeNodesModel>
    <Condition ID="ArmCalibrated"/>
    <Action ID="CallCustomer">
      <input_port name="order" type="std::string"/>
    </Action>
    <Action ID="CloseValve"/>
    <Condition ID="CupDetected"/>
    <Condition ID="DoorClosed"/>
    <Action ID="DoseGrounds"/>
    <Action ID="DrawLatteArt"/>
    <Action ID="EmptyDripTray"/>
    <Condition ID="EStopReleased"/>
    <Action ID="ExtractShot">
      <input_port name="target_s" type="double"/>
    </Action>
    <Control ID="Fallback"/>
    <Action ID="FetchMilkJug"/>
    <Action ID="FlushWater"/>
    <Action ID="GraspCup">
      <input_port name="size" type="std::string"/>
    </Action>
    <Action ID="GrindBeans">
      <input_port name="grams" type="int"/>
    </Action>
    <Action ID="InsertSteamWand"/>
    <Condition ID="IsBlackCoffee">
      <input_port name="drink" type="std::string"/>
    </Condition>
    <Action ID="KnockOutPuck"/>
    <Action ID="LockPortafilter"/>
    <Action ID="LogOrder">
      <input_port name="order" type="std::string"/>
    </Action>
    <Condition ID="MilkTempOk"/>
    <Action ID="MoveCupToCounter"/>
    <Action ID="MoveToCupStack"/>
    <Action ID="NotifyStaff"/>
    <Action ID="OpenGripper"/>
    <Action ID="OpenValve"/>
    <Action ID="ParseOrder">
      <input_port name="order" type="std::string"/>
      <output_port name="drink" type="std::string"/>
      <output_port name="cup_size" type="std::string"/>
    </Action>
    <Condition ID="PaymentOk"/>
    <Action ID="PlaceUnderSpout"/>
    <Action ID="PourMilk"/>
    <Action ID="PourMilkIntoJug">
      <input_port name="ml" type="int"/>
    </Action>
    <Action ID="PrintTicket"/>
    <Action ID="PurgeSteamWand"/>
    <Action ID="ReapproachCup"/>
    <Action ID="RecountStock"/>
    <Decorator ID="RetryUntilSuccessful">
      <input_port name="num_attempts" type="int">Repeat a failed child up to N times</input_port>
    </Decorator>
    <Control ID="Sequence"/>
    <Condition ID="ShotTimeOk"/>
    <Action ID="SteamMilk">
      <input_port name="target_c" type="double"/>
    </Action>
    <Condition ID="SuppliesOk">
      <input_port name="min_beans_g" type="int"/>
      <input_port name="min_milk_ml" type="int"/>
    </Condition>
    <Action ID="TampGrounds">
      <input_port name="force_n" type="double"/>
    </Action>
    <Action ID="UpdateStock"/>
    <Action ID="WaitForOrder">
      <output_port name="order" type="std::string"/>
    </Action>
    <Action ID="WaitForPickup"/>
    <Action ID="WaitForRestock"/>
    <Action ID="WipeSteamWand"/>
    <SubTree ID="SubTree">
      <input_port name="_autoremap" type="bool" default="false">If true, all the ports with the same name will be remapped</input_port>
    </SubTree>
  </TreeNodesModel>
</root>"""

BARISTA_UIDS = list(range(1, 77))
BARISTA_BLACKBOARD_NAMES = [
    "BaristaMission", "Restock::8", "TakeOrder::13", "PlaceCup::19",
    "Brew::31/Rinse::33", "Brew::31", "Milk::44", "Serve::54",
    "Clean::64/Rinse::67", "Clean::64"]

# Ticks (one per STATUS poll, ~100 ms) each leaf runs before it answers; a
# seeded jitter adds up to a third more, so no two orders take the same time.
BARISTA_TICKS = {
    "EStopReleased": 1, "DoorClosed": 1, "ArmCalibrated": 1, "SuppliesOk": 2,
    "NotifyStaff": 4, "WaitForRestock": 30, "RecountStock": 6,
    "WaitForOrder": 20, "ParseOrder": 3, "PaymentOk": 6, "PrintTicket": 4,
    "MoveToCupStack": 8, "GraspCup": 6, "OpenGripper": 3, "ReapproachCup": 6,
    "PlaceUnderSpout": 8, "CupDetected": 2,
    "OpenValve": 2, "FlushWater": 8, "CloseValve": 2,
    "GrindBeans": 12, "DoseGrounds": 4, "TampGrounds": 4, "LockPortafilter": 4,
    "ExtractShot": 28, "ShotTimeOk": 2, "IsBlackCoffee": 1,
    "FetchMilkJug": 6, "PourMilkIntoJug": 6, "InsertSteamWand": 3,
    "SteamMilk": 20, "MilkTempOk": 2, "PurgeSteamWand": 3,
    "PourMilk": 8, "DrawLatteArt": 8, "MoveCupToCounter": 10,
    "CallCustomer": 4, "WaitForPickup": 20,
    "KnockOutPuck": 4, "WipeSteamWand": 4, "EmptyDripTray": 4,
    "LogOrder": 1, "UpdateStock": 2,
}
BARISTA_SEED = 7
BLACK_DRINKS = frozenset({"espresso", "americano"})

# One lap of the script: an order each, ``(order, drink, cup_size, the leaf
# uids that fail on it)``. SuppliesOk and IsBlackCoffee answer from the
# blackboard instead: the beans run low on the third order.
BARISTA_ORDERS = (
    ("A-101", "espresso", "S", frozenset()),
    ("A-102", "latte", "L", frozenset({24})),           # the grasp slips; the regrasp holds
    ("A-103", "cappuccino", "M", frozenset()),          # beans below 200 g: restock first
    ("A-104", "flat_white", "M", frozenset({24, 28})),  # every grasp slips: the retries run out
    ("A-105", "americano", "L", frozenset()),
    ("A-106", "cortado", "S", frozenset({43})),         # the shot ran too fast
)


def _barista_board():
    """The boards as a lap starts: one per subtree instance."""
    return {
        "BaristaMission": {"order": "", "drink": "", "cup_size": "", "beans_g": 230,
                           "milk_stock_ml": 1400, "orders_served": 0, "orders_failed": 0},
        "Restock::8": {"staff_notified": 0, "restocks": 0},
        "TakeOrder::13": {"payment": "none", "ticket_no": 0},
        "PlaceCup::19": {"grasp_attempts": 0, "cup_present": 0},
        "Brew::31/Rinse::33": {"valve_open": 0, "water_ml": 0},
        "Brew::31": {"grind_g": 0, "brew_temp_c": 93.0, "shot_s": None},
        "Milk::44": {"milk_ml": 0, "milk_temp_c": None},
        "Serve::54": {"called": ""},
        "Clean::64/Rinse::67": {"valve_open": 0, "water_ml": 0},
        "Clean::64": {"pucks": 0, "drip_tray_pct": 10},
    }


def _barista_effect(bb, uid, tag, order):
    """What a leaf that just succeeded writes on the boards."""
    root, ticket = bb["BaristaMission"], order[0]
    rinse = "Brew::31/Rinse::33" if uid < 38 else "Clean::64/Rinse::67"
    writes = {
        "RecountStock": lambda: root.update(beans_g=1000, milk_stock_ml=2000),
        "NotifyStaff": lambda: bb["Restock::8"].update(
            staff_notified=1, restocks=bb["Restock::8"]["restocks"] + 1),
        "WaitForOrder": lambda: root.update(order=ticket),
        "ParseOrder": lambda: root.update(drink=order[1], cup_size=order[2]),
        "PaymentOk": lambda: bb["TakeOrder::13"].update(payment="paid"),
        "PrintTicket": lambda: bb["TakeOrder::13"].update(ticket_no=int(ticket[2:])),
        "MoveToCupStack": lambda: bb["PlaceCup::19"].update(grasp_attempts=0, cup_present=0),
        "CupDetected": lambda: bb["PlaceCup::19"].update(cup_present=1),
        "OpenValve": lambda: bb[rinse].update(valve_open=1),
        "FlushWater": lambda: bb[rinse].update(water_ml=bb[rinse]["water_ml"] + 120),
        "CloseValve": lambda: bb[rinse].update(valve_open=0),
        "GrindBeans": lambda: (bb["Brew::31"].update(grind_g=18),
                               root.update(beans_g=root["beans_g"] - 18)),
        "ExtractShot": lambda: bb["Brew::31"].update(shot_s=19.4 if 43 in order[3] else 27.6),
        "PourMilkIntoJug": lambda: (bb["Milk::44"].update(milk_ml=180),
                                    root.update(milk_stock_ml=root["milk_stock_ml"] - 180)),
        "SteamMilk": lambda: bb["Milk::44"].update(milk_temp_c=61.5),
        "CallCustomer": lambda: bb["Serve::54"].update(called=ticket),
        "KnockOutPuck": lambda: bb["Clean::64"].update(pucks=bb["Clean::64"]["pucks"] + 1),
        "EmptyDripTray": lambda: bb["Clean::64"].update(drip_tray_pct=0),
        "LogOrder": lambda: root.update(orders_served=root["orders_served"] + 1),
    }
    write = writes.get(tag)
    if write:
        write()


class _BaristaRun:
    """A small tick interpreter over the barista's XML, the way BT.CPP ticks a
    tree: a Sequence stops at a failing child, a Fallback at a succeeding
    one, RetryUntilSuccessful re-ticks a failed child (reset to IDLE first)
    until its attempts run out, a SubTree passes its child's status on. A
    leaf runs for its ticks, then answers. Finished nodes keep their colour
    until the order is done, as in the other mock trees."""

    def __init__(self, xml, seed):
        root = ET.fromstring(xml)
        self.categories = {el.get("ID"): el.tag for el in root.find("TreeNodesModel")}
        blocks = {b.get("_fullpath"): b for b in root.findall("BehaviorTree")}
        self.nodes = {}
        self._add(blocks[root.get("main_tree_to_execute")][0], blocks)
        self.rng = random.Random(seed)

    def _add(self, el, blocks):
        children = [blocks[el.get("_fullpath")][0]] if el.tag == "SubTree" else list(el)
        uid = int(el.get("_uid"))
        self.nodes[uid] = (el.tag, el.get("num_attempts"), [self._add(c, blocks) for c in children])
        return uid

    def below(self, uid):
        """Every node under ``uid``."""
        for child in self.nodes[uid][2]:
            yield child
            yield from self.below(child)

    def order(self, order, bb):
        """Run one order from the root, yielding ``({uid: status}, bb)`` per tick."""
        self.current, self.bb, self.status, self.mem = order, bb, {}, {}
        while True:
            result = self.tick(1)
            yield self.status, self.bb
            if result != RUNNING:
                return

    def tick(self, uid):
        tag, attempts, children = self.nodes[uid]
        if tag in ("Sequence", "Fallback"):
            result = self._control(uid, tag, children)
        elif tag == "RetryUntilSuccessful":
            result = self._retry(uid, int(attempts), children[0])
        elif tag == "SubTree":
            result = self.tick(children[0])
        else:
            result = self._leaf(uid, tag)
        self.status[uid] = result
        if result != RUNNING:
            self.mem.pop(uid, None)
        return result

    def _control(self, uid, tag, children):
        stop = FAILURE if tag == "Sequence" else SUCCESS
        mem = self.mem.setdefault(uid, {"next": 0})
        while mem["next"] < len(children):
            result = self.tick(children[mem["next"]])
            if result in (RUNNING, stop):
                return result
            mem["next"] += 1
        return SUCCESS if tag == "Sequence" else FAILURE

    def _retry(self, uid, attempts, child):
        mem = self.mem.setdefault(uid, {"tries": 0, "reset": False})
        if mem["reset"]:            # the failed attempt stayed painted for a tick
            for below in self.below(uid):
                self.status.pop(below, None)
            mem["reset"] = False
        result = self.tick(child)
        if result == FAILURE:
            mem["tries"] += 1
            if mem["tries"] < attempts:
                mem["reset"] = True
                return RUNNING
        return result

    def _leaf(self, uid, tag):
        if uid not in self.mem:
            base = BARISTA_TICKS[tag]
            self.mem[uid] = {"left": base + self.rng.randint(0, max(1, base // 3))}
        mem = self.mem[uid]
        if mem["left"] > 0:
            mem["left"] -= 1
            return RUNNING
        if not self._succeeds(uid, tag):
            return FAILURE
        _barista_effect(self.bb, uid, tag, self.current)
        return SUCCESS

    def _succeeds(self, uid, tag):
        root = self.bb["BaristaMission"]
        if tag == "SuppliesOk":
            return root["beans_g"] >= 200 and root["milk_stock_ml"] >= 500
        if tag == "IsBlackCoffee":
            return self.current[1] in BLACK_DRINKS
        return uid not in self.current[3]


def _build_barista_timeline():
    """One lap: every order in ``BARISTA_ORDERS``, ticked through the tree;
    each finished order held a while, then the tree reset to IDLE. Ticks
    that look the same are merged into one frame."""
    frames, run, bb = [], _BaristaRun(BARISTA_XML, BARISTA_SEED), _barista_board()

    def frame(dur, status):
        snapshot = (dict(status), {name: dict(keys) for name, keys in bb.items()})
        if frames and frames[-1][1:] == snapshot:
            frames[-1] = (frames[-1][0] + dur, *snapshot)
        else:
            frames.append((dur, *snapshot))

    for order in BARISTA_ORDERS:
        for status, _bb in run.order(order, bb):
            frame(1, status)
        if run.status[1] == FAILURE:
            bb["BaristaMission"]["orders_failed"] += 1
        frame(15, run.status)       # the finished order, to be read
        frame(8, {})                # reset
    return frames


BARISTA_TIMELINE = _build_barista_timeline()


def _barista_blackboard(tick):
    """The barista's ten boards, as they stand at ``tick``."""
    _status, bb = _frame_at(tick, BARISTA)
    return {name: dict(bb[name]) for name in BARISTA_BLACKBOARD_NAMES}


# --------------------------------------------------------------------------- #
# The trees the mock can publish
# --------------------------------------------------------------------------- #
MockTree = collections.namedtuple(
    "MockTree", "name xml uids blackboard_names timeline cycle_ticks blackboard")


def _tree(name, xml, uids, blackboard_names, timeline, blackboard):
    """Bundle one tree's mission state. ``cycle_ticks`` is derived rather than
    passed, so it can never drift from the timeline it counts."""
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


# What ``--switch-every`` cycles through. The nested and barista trees are
# not in it; swapping from one of them goes into the cycle.
SWAP_CYCLE = (CROSSDOOR, PATROL)


def _next_tree(tree):
    """The tree ``--switch-every`` moves to next, cycling."""
    i = SWAP_CYCLE.index(tree) if tree in SWAP_CYCLE else -1
    return SWAP_CYCLE[(i + 1) % len(SWAP_CYCLE)]


_STATUS_TABLES = {}     # tree name -> STATUS buffer per tick, over two laps


def build_status_buffer(tick, tree):
    """Return the 3-byte-per-node status buffer for the current tick.

    Derived the way the robot derives it: start from an all-IDLE tree and apply
    every frame-to-frame transition with the publisher's rule (IDLE after X is
    stored as ``10 + X``), so "was …" is right for any timeline by construction.
    From the second lap on the bytes repeat — every node that ever runs has run
    once since — so two laps are computed once and reused.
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

    The request's second frame is a ``;``-separated list of blackboard names.
    Like the real publisher, unknown names are silently dropped, and a request
    that matches nothing yields msgpack nil rather than an empty map.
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

    A real robot records a transition from its status-change callback; the mock
    has no callback, so it diffs consecutive mission frames instead. Within one
    step, finishing nodes are recorded deepest-first and starting nodes
    root-first — the order a tick visits them — a few microseconds apart.

    The mock's frames skip the IDLE a real node passes through between runs
    (PickLock goes FAILURE -> RUNNING here, FAILURE -> IDLE -> RUNNING on a
    robot), so it records fewer transitions than a robot would, never wrong ones.

    Time is one wall-clock anchor read at construction and advanced by the
    monotonic clock, so the ``start`` reply and every transition share a single
    time base: ``start reply + offset`` is exactly the absolute time handed to
    ``truth``. ``truth`` (``--truth-log``) is called with every transition,
    recording or not — the mock's ground truth.
    """
    STEP_USEC = 5       # spacing between transitions recorded in one step

    def __init__(self, clock=time.monotonic, wall_clock=time.time, truth=None):
        self._clock = clock
        self._anchor_mono = clock()
        self._anchor_us = int(wall_clock() * 1_000_000)
        self._truth = truth
        self.recording = False
        self._start_us = 0
        self._buffer = collections.deque(maxlen=TRANSITION_BUFFER_MAX)

    def now_us(self):
        """Absolute wall-clock microseconds on the recorder's own time base."""
        return self._anchor_us + int((self._clock() - self._anchor_mono) * 1_000_000)

    def start(self):
        """Begin recording; returns the wall-clock microseconds the reply carries."""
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
                # A replayed transition can fall due between an advance() and
                # the start it precedes; it belongs to no recording.
                if t_us >= self._start_us:
                    self._buffer.append((t_us - self._start_us, uid, status))

    def record(self, before, after, uids):
        """Record every node whose status differs between two ``{uid: status}`` frames."""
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
    """Apply a TOGGLE_RECORDING request; returns the reply payload frames.

    Mirrors the publisher: a request without its argument frame is an error
    (``None``), ``start`` replies with the wall-clock time as a decimal string,
    and ``stop`` — or any other word — replies with the header alone.
    """
    if len(request_frames) != 2:
        return None
    cmd = request_frames[1].decode("utf-8", errors="replace")
    if cmd == RECORDING_START:
        return [str(recorder.start()).encode()]
    if cmd == RECORDING_STOP:
        recorder.stop()
    return []


def _apply_transition(state, uid, status):
    """Update a STATUS-encoded ``{uid: byte}`` state the way the publisher's
    callback does (groot2_publisher.cpp :: callback): a node going IDLE is
    stored as ``IDLE_TRANSITION + previous live status``. Unlike
    ``klein.recording.apply_transition``, an IDLE on an idle node still writes
    ``10 + IDLE``, as the publisher does: the mock plays the robot."""
    if status == IDLE:
        state[uid] = IDLE_TRANSITION + _live_status(state.get(uid, IDLE))
    else:
        state[uid] = status


# --------------------------------------------------------------------------- #
# Publishers: what answers the requests
# --------------------------------------------------------------------------- #
# Both kinds give ``handle`` the same face: ``xml``, ``tree_uuid``,
# ``recorder``, ``say``, ``catch_up()`` (run before any request is answered),
# ``status()`` and ``blackboard(frames)`` (reply payloads), plus ``start()``,
# which ``main`` calls once the port is bound.
class ScriptedPublisher:
    """A built-in tree's mission, one tick per STATUS poll.

    ``switch_every`` > 0 swaps to the next tree every that many polls, as a
    robot loading a new mission does: a new publisher, with a fresh UUID and a
    recorder that isn't recording. ``say`` prints what a person watching the
    console wants to know (a swap, recording on or off).
    """

    def __init__(self, tree, switch_every=0, truth=None, say=print,
                 clock=time.monotonic, wall_clock=time.time):
        self._switch_every = switch_every
        self._truth = truth
        self._new_recorder = lambda: TransitionRecorder(
            clock=clock, wall_clock=wall_clock, truth=truth)
        self.say = say
        self._become(tree)

    def _become(self, tree):
        self.tree, self.tick = tree, 0
        # Drawn per publisher, like the CreateRandomUUID() at the top of
        # Groot2Publisher::serverLoop. A constant here would make two runs of
        # the mock indistinguishable on the wire, so restarting it onto a
        # different tree would look to a client exactly like the tree never
        # changing — which is the one thing this mock exists to let you test.
        self.tree_uuid = os.urandom(TREE_UUID_SIZE)
        self.recorder = self._new_recorder()

    def start(self):
        """Come up: the truth log's publisher line, then the tree, all IDLE,
        enters its first frame at once; those transitions are as real as any
        later one (the truth log wants them)."""
        if self._truth:
            self._truth.publisher(self.tree.name, self.tree_uuid, self.recorder.now_us())
        self.recorder.record({}, _frame_at(0, self.tree)[0], self.tree.uids)

    @property
    def xml(self):
        return self.tree.xml

    def catch_up(self):
        """Nothing to do: the mission only moves on STATUS polls."""

    def status(self):
        """This tick's STATUS buffer; then the mission steps a tick, and every
        ``switch_every`` ticks the tree swaps."""
        buffer = build_status_buffer(self.tick, self.tree)
        before = _frame_at(self.tick, self.tree)[0]
        self.tick += 1
        self.recorder.record(before, _frame_at(self.tick, self.tree)[0], self.tree.uids)
        if self._switch_every and self.tick % self._switch_every == 0:
            # Swapped *after* this reply's header is built, so the next reply
            # of any type is the first to carry the new UUID — exactly what a
            # restarted publisher looks like from the client's side.
            self._become(_next_tree(self.tree))
            self.start()
            self.say(f"[mock_robot] swapped to the {self.tree.name} tree "
                     f"({len(self.tree.uids)} nodes, new publisher UUID)")
        return buffer

    def blackboard(self, request_frames):
        return build_blackboard_reply(request_frames, self.tick, self.tree)


class ReplayPublisher:
    """``--replay``: publish a recorded ``.btlog`` as if its tree were running now.

    The file's transitions are re-emitted in order at their recorded times,
    looping, each stamped on the recorder's clock. STATUS answers with the
    state they leave behind, so ``S`` and ``t`` always agree. Time only
    advances when a request arrives — ``catch_up()`` — which is invisible
    from the client's side. Raises ValueError for a file it can't replay.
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
        self.t0 = self.recorder.now_us()    # where the file's offset 0 lands on the first lap
        self.period = self._records[-1][0] + self.LOOP_GAP_USEC
        self._next = 0          # index into the endless looped record stream
        self.state = {uid: IDLE for uid in self.uids}

    def start(self):
        """Come up: the truth log's publisher line."""
        if self._truth:
            self._truth.publisher("replay", self.tree_uuid, self.t0)

    def catch_up(self):
        """Apply (and hand to the recorder) every transition that is now due."""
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
        """A file carries no blackboard: the answer of a publisher asked for
        boards it does not have (msgpack nil)."""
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


# A fixed UUID for the unit tests, which want reply framing to be reproducible.
# A *running* mock never uses it — see ScriptedPublisher, which draws a random
# one per publisher exactly as Groot2Publisher::serverLoop does.
DEFAULT_TREE_UUID = bytes(range(TREE_UUID_SIZE))


def reply_header(request_first_frame, tree_uuid=DEFAULT_TREE_UUID):
    """Build the reply header: the request's header echoed back, then the tree UUID.

    ``ScriptedPublisher`` draws a *fresh random* UUID on every switch rather
    than keeping one per tree — swapping back to the first tree is a new
    publisher too, and klein must still detect it. See docs/protocol.md for why
    that is the signal.
    """
    # request frame is protocol(u8) type(u8) unique_id(u32); echo it back.
    if len(request_first_frame) >= REQUEST_HEADER_SIZE:
        _proto, req_type, unique_id = struct.unpack(
            HEADER_FORMAT, request_first_frame[:REQUEST_HEADER_SIZE])
    else:
        req_type, unique_id = 0, 0
    return struct.pack(HEADER_FORMAT, PROTOCOL_ID, req_type, unique_id) + tree_uuid


def _request_type(frames):
    """The request type byte of a request's header frame, 0 if it has none."""
    header = frames[0] if frames else b""
    return header[1] if len(header) >= 2 else 0


def handle(publisher, frames):
    """Answer one request: its frames in, the reply frames out, no socket.

    ``publisher`` is a ``ScriptedPublisher`` or a ``ReplayPublisher``. Like
    the real publisher, a request it doesn't serve, or TOGGLE_RECORDING
    without its argument, gets an error reply (``b"error"`` and a reason).
    """
    req_type = _request_type(frames)
    publisher.catch_up()        # before answering, whatever the request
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
                    help="swap between crossdoor and patrol every N status polls, publishing "
                         "a fresh tree UUID — what a robot loading a different "
                         "tree looks like on the wire. A tick is one STATUS "
                         "request, so at klein's 10 Hz poll N=200 is about 20s. "
                         "Ticks only advance while a dashboard is connected, "
                         "since klein idles its pollers otherwise. 0 = never "
                         "(default).")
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
    if args.replay and args.switch_every:
        ap.error("--replay and --switch-every cannot be combined")
    return ap, args


def _publisher(ap, args, truth):
    """The publisher the flags ask for. A ``--replay`` file that can't be
    replayed is a usage error."""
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
    publisher = _publisher(ap, args, truth)     # a bad --replay file stops us before the bind
    ctx = zmq.Context()
    sock = ctx.socket(zmq.REP)
    endpoint = f"tcp://{args.host}:{args.port}"
    sock.bind(endpoint)
    # Only now is the port ours: a launch that lost it to another process
    # leaves nothing in the truth log.
    publisher.start()
    _announce(args, endpoint, publisher)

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
