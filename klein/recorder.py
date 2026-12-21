"""klein.recorder — the recording session: one publisher, recorded into a ``Recording``.

The gateway says when; the Recorder decides what that means for the
recording, and maps klein's monotonic clock onto the robot's µs. See
docs/architecture.md, "Recording", and docs/protocol.md, "How klein records".
"""

import sys
import time

from .groot2_protocol import (
    RECORDING_START,
    REQ_GET_TRANSITIONS,
    REQ_STATUS,
    REQ_TOGGLE_RECORDING,
    TRANSITION_BUFFER_MAX,
    decode_transitions,
    iter_status,
)
from .robot_link import RobotRefused, tree_changed


class Recorder:
    """Records one robot, over ``link``, into ``recording``; ``recording``
    None (``--record-buffer 0``) records nothing."""

    def __init__(self, recording, link, clock=time.monotonic):
        self.recording = recording
        self.armed = False                  # an open segment is taking `t` drains
        self._link = link
        self._clock = clock
        self._cannot_record = False         # this publisher answered `r` with an error
        self._timed_out = False             # any request, since the last good status poll
        self._tree = None                   # the layout the armed segment records
        self._uuid = None                   # the publisher it came from: no other's replies
        self._rearm = False                 # the last arm's baseline was refused
        # The last `r start` reply (robot µs) and klein's clock at the midpoint
        # of its round trip, taken to be when the robot read its clock.
        self._start_us = None
        self._mid = None

    @property
    def state(self):
        """``"on"``, ``"unsupported"`` or ``"off"``, for the dashboard."""
        if self.recording is None:
            return "off"
        return "unsupported" if self._cannot_record else "on"

    def _robot_us(self, mono):
        return self._start_us + round((mono - self._mid) * 1e6)

    async def arm(self, tree, uuid=None):
        """Begin a segment of ``tree``: ``r start``, then a STATUS baseline.

        In that order nothing is lost: what ran after ``r start`` is in the
        robot's buffer and the first drain replays it on top of the baseline
        (``apply_transition`` makes that replay end on the baseline).
        ``RobotTimeout``, or another publisher's reply, leaves it unarmed.
        """
        if self.recording is None:
            return
        self.armed = False
        self._cannot_record = False         # a new handshake may be a new publisher
        self._rearm = False
        self._tree, self._uuid = tree, uuid
        sent = self._clock()
        try:
            reply = await self._link.request(REQ_TOGGLE_RECORDING, RECORDING_START.encode())
        except RobotRefused:
            self._unsupported(self._clock())
            return
        received = self._clock()
        if self._swapped(reply):
            return
        start_us = int(reply.body)
        try:
            baseline = await self._baseline(tree)
        except RobotRefused:
            self._baseline_refused()
            return
        if baseline is None:
            return
        self._begin(tree, start_us, (sent + received) / 2, baseline)

    def _unsupported(self, received):
        """The publisher can't record: no ``t`` until the next handshake."""
        self._cannot_record = True
        if self.recording.open_segment is not None:
            self.recording.end_segment(self._robot_us(received))
        print("[klein] robot cannot record transitions (needs BehaviorTree.CPP "
              ">= 4.3.3); not recording.", file=sys.stderr)

    def _baseline_refused(self):
        """``r start`` cleared the robot's buffer but no baseline came: end
        the open segment, and arm again at the next good status poll."""
        self._rearm = True
        self.recording.end_at_head()

    def _swapped(self, reply):
        return tree_changed(self._uuid, reply.tree_uuid)

    async def _baseline(self, tree):
        """A uid-indexed STATUS state, or None when another publisher answered."""
        reply = await self._link.request(REQ_STATUS)
        if self._swapped(reply):
            return None
        baseline = bytearray(tree.size)
        for uid, status in iter_status(reply.body):
            if uid < tree.size:
                baseline[uid] = status
        return baseline

    def _begin(self, tree, start_us, mid, baseline):
        rec = self.recording
        if self._timed_out:
            # A timeout, then a new publisher before any status poll timed out: an outage
            rec.end_at_head()
        self._timed_out = False
        if rec.ended_at is not None:        # ended when the robot went away
            rec.add_gap(rec.ended_at, start_us, "outage")
        self._start_us, self._mid = start_us, mid
        rec.begin_segment(tree, start_us, baseline)
        self.armed = True

    async def drain(self):
        """After every good status poll: one ``t`` drain while armed. A drain
        of exactly the publisher's cap means the oldest were dropped: an
        overflow gap, and a re-arm from a fresh baseline."""
        self._timed_out = False
        if self._rearm:
            await self.arm(self._tree, self._uuid)
            return
        if not self.armed:
            return
        try:
            reply = await self._link.request(REQ_GET_TRANSITIONS)
        except RobotRefused:
            return
        if self._swapped(reply):
            # The robot restarted: these uids index another tree.
            self.armed = False
            return
        records = [(self._start_us + offset, uid, status)
                   for offset, uid, status in decode_transitions(reply.body)]
        if len(records) == TRANSITION_BUFFER_MAX:
            self.recording.append_after_overflow(records)
            await self.arm(self._tree, self._uuid)
        else:
            self.recording.append(records)
        now = self._robot_us(self._clock())
        self.recording.evict(now)           # first, so the head frame has its sizes
        self.recording.advance_head(now)

    def add_blackboard(self, received, boards):
        """Add a sample received at klein's clock ``received``. Evicted at once,
        not at the next drain, so a dashboard connecting in between gets sizes
        within the caps."""
        if not self.armed:
            return
        now = self._robot_us(received)
        self.recording.add_blackboard(now, boards)
        self.recording.evict(now)

    def note_timeout(self):
        """A request timed out; an ``arm`` before the next good poll is an outage."""
        self._timed_out = True

    def robot_lost(self):
        """A status poll timed out: end the open segment at the head."""
        self.armed = False
        if self.recording is not None:
            self.recording.end_at_head()
