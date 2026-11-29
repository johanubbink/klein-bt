"""klein.recording — the in-memory recording of a robot's transitions.

Pure data model: no asyncio, no ZeroMQ. The recorder (klein/recorder.py)
feeds it from a robot, and ``load_btlog`` from a file; everything that shows
a past moment reads it back. See docs/architecture.md, "Recording model".

State is a ``bytearray`` indexed by uid, in the STATUS byte encoding: 0–4 is a
live status, ``10 + X`` is "IDLE after X". Replaying transitions through
``apply_transition`` therefore gives bytes identical to a STATUS reply, and
``decode_state`` gives the ``{uid: {status, from}}`` shape the dashboard paints.

Times are absolute robot µs. A sequence number counts records applied within a
segment, so the state at seq ``n`` is the state after the segment's first
``n`` records.
"""

import array
import bisect
import json

from .groot2_protocol import IDLE_TRANSITION, NodeStatus, decode_status

CHUNK_SIZE = 1024
_IDLE = int(NodeStatus.IDLE)
_MIB = 1024 * 1024
_RECORD_BYTES = 11          # array storage per record: q (8) + H (2) + B (1)


# --------------------------------------------------------------------------- #
# State encoding
# --------------------------------------------------------------------------- #
def apply_transition(state, uid, status):
    """Apply one live-status transition — the publisher's callback rule
    (groot2_publisher.cpp :: callback): IDLE is stored as ``10 + previous``.

    An IDLE on a node that is already idle (0 or ``10 + X``) changes nothing.
    A robot sends one only after a change klein missed (an overflow, or a
    publisher created mid-tick; the node then keeps its stale value), but
    arming replays the records between ``r start`` and the baseline ``S`` on
    top of that baseline, which already holds them; with this rule the replay
    ends on the baseline's bytes (every other status is idempotent).

    Returns False for such an ignored IDLE, else True."""
    if status == _IDLE:
        current = state[uid]
        if not 0 < current < IDLE_TRANSITION:
            return False
        state[uid] = IDLE_TRANSITION + current
    else:
        state[uid] = status
    return True


def decode_state(state, uids):
    """``{uid: {"status", "from"}}`` for ``uids`` — what ``parse_status`` returns."""
    out = {}
    for uid in uids:
        status, transitioned_from = decode_status(state[uid])
        out[uid] = {"status": status, "from": transitioned_from}
    return out


def equivalent(a, b):
    """True when two states show the same thing. A plain 0 exists only before a
    node's first run, and transitions can never produce it, so it matches any
    ``10 + X``."""
    return len(a) == len(b) and all(
        x == y or (x == 0 and y >= IDLE_TRANSITION) or (y == 0 and x >= IDLE_TRANSITION)
        for x, y in zip(a, b))


def diff_to_transitions(current, target):
    """``[(uid, status)]`` that, applied to ``current``, give a state
    ``equivalent`` to ``target``."""
    out = []
    for uid, (have, want) in enumerate(zip(current, target)):
        if have == want or (want == 0 and have >= IDLE_TRANSITION):
            continue
        if want < IDLE_TRANSITION:
            out.append((uid, want))         # a plain 0 here goes to 10 + have, equivalent
            continue
        live = have if have < IDLE_TRANSITION else 0
        if live != want - IDLE_TRANSITION:
            out.append((uid, want - IDLE_TRANSITION))
        out.append((uid, _IDLE))
    return out


# --------------------------------------------------------------------------- #
# Segments and chunks
# --------------------------------------------------------------------------- #
class Chunk:
    """Up to ``CHUNK_SIZE`` records, plus the state before its first one."""

    __slots__ = ("seq0", "keyframe", "ts", "uid", "status")

    def __init__(self, seq0, keyframe):
        self.seq0 = seq0
        self.keyframe = keyframe
        self.ts = array.array("q")
        self.uid = array.array("H")
        self.status = array.array("B")

    def __len__(self):
        return len(self.ts)

    @property
    def full(self):
        """A full chunk never changes again."""
        return len(self.ts) == CHUNK_SIZE

    def copy(self):
        """The records so far, apart from later appends."""
        chunk = Chunk(self.seq0, self.keyframe)
        chunk.ts, chunk.uid, chunk.status = self.ts[:], self.uid[:], self.status[:]
        return chunk

    @property
    def nbytes(self):
        return _RECORD_BYTES * len(self.ts) + len(self.keyframe)


class Segment:
    """One continuous arm: everything recorded between one ``r start`` and the
    next arm, swap or outage.

    ``layout`` is the tree it was recorded under, a ``klein.layout.TreeLayout``
    (``generation``, ``xml``, ``tree``, ``uids``); segments of the same XML
    share one object. ``t_start`` is the earliest time ``state_at`` can answer:
    ``t_begin``, or once chunks are evicted, the last evicted record's time.
    """

    def __init__(self, id, layout, t_begin, baseline):
        self.id = id
        self.layout = layout
        self.t_begin = t_begin
        self.t_end = None
        self.t_start = t_begin
        self.baseline = bytes(baseline)
        self.state = bytearray(baseline)    # the state at the head
        self.head_seq = 0
        self.last_ts = t_begin              # time of the newest record, or t_begin
        self.chunks = []
        self._chunk_t0 = []                 # each chunk's first ts, for bisect
        self.transition_bytes = 0           # the chunks' nbytes, kept as they change
        self.blackboard = BlackboardTrack()

    @property
    def start_seq(self):
        """The first retained seq (state_at_seq answers from here to head_seq)."""
        return self.chunks[0].seq0 if self.chunks else self.head_seq

    def append(self, records):
        """Append ``(abs_us, uid, status)`` records, in order."""
        state = self.state
        chunk = self.chunks[-1] if self.chunks else None
        for ts, uid, status in records:
            if chunk is None or chunk.full:
                chunk = Chunk(self.head_seq, bytes(state))
                self.chunks.append(chunk)
                self._chunk_t0.append(ts)
                self.transition_bytes += len(chunk.keyframe)
            chunk.ts.append(ts)
            chunk.uid.append(uid)
            chunk.status.append(status)
            apply_transition(state, uid, status)
            self.head_seq += 1
            self.last_ts = ts
            self.transition_bytes += _RECORD_BYTES

    def state_at_seq(self, seq):
        """The state after the first ``seq`` records, or None if evicted."""
        if seq < self.start_seq:
            return None
        if seq == self.head_seq:
            return bytes(self.state)
        chunk = self.chunks[(seq - self.start_seq) // CHUNK_SIZE]
        state = bytearray(chunk.keyframe)
        for i in range(seq - chunk.seq0):
            apply_transition(state, chunk.uid[i], chunk.status[i])
        return bytes(state)

    def seq_at_time(self, t):
        """The number of records with ``ts <= t`` (meaningful for ``t >= t_start``)."""
        i = bisect.bisect_right(self._chunk_t0, t)
        if i == 0:
            return self.start_seq
        chunk = self.chunks[i - 1]
        return chunk.seq0 + bisect.bisect_right(chunk.ts, t)

    def state_at(self, t):
        """The state once every record with ``ts <= t`` applied, or None if evicted."""
        if t < self.t_start:
            return None
        return self.state_at_seq(self.seq_at_time(t))

    def iter_records(self, seq_from, seq_to):
        """Yield ``(seq, ts, uid, status)`` for retained seqs in ``[seq_from, seq_to)``."""
        for chunk in self.chunks:
            lo = max(seq_from, chunk.seq0) - chunk.seq0
            hi = min(seq_to, chunk.seq0 + len(chunk)) - chunk.seq0
            for i in range(lo, hi):
                yield chunk.seq0 + i, chunk.ts[i], chunk.uid[i], chunk.status[i]

    def snapshot(self):
        """A copy that later appends, evictions and blackboard samples leave
        as it is: the full chunks are shared, a partial last one is copied."""
        copy = object.__new__(Segment)
        copy.__dict__.update(self.__dict__)
        copy.chunks = [c if c.full else c.copy() for c in self.chunks]
        copy._chunk_t0 = list(self._chunk_t0)
        copy.state = bytearray(self.state)
        copy.blackboard = self.blackboard.snapshot()
        return copy

    def _drop_first_chunk(self):
        chunk = self.chunks.pop(0)
        del self._chunk_t0[0]
        self.t_start = chunk.ts[-1]
        self.transition_bytes -= chunk.nbytes


# --------------------------------------------------------------------------- #
# Blackboard history
# --------------------------------------------------------------------------- #
class BlackboardDiff:
    """The newest value of every key, to diff whole ``{board: {key: value}}``
    samples against: the recording's track and the gateway's live frames."""

    def __init__(self):
        self.current = {}           # board -> {key: json with sorted keys}

    def update(self, boards):
        """Take one sample. Returns its changes as ``[(board, key, json_or_None)]``:
        keys set or changed, and (None) keys gone from a board in the sample.
        A board missing from the sample keeps its keys."""
        changes = []
        for board, entries in boards.items():
            current = self.current.setdefault(board, {})
            for key, value in entries.items():
                # Compared with sorted keys, stored as sent: the panel shows
                # an object's fields in the robot's order.
                same = json.dumps(value, sort_keys=True)
                if current.get(key) != same:
                    current[key] = same
                    changes.append((board, key, json.dumps(value)))
            for key in [key for key in current if key not in entries]:
                del current[key]
                changes.append((board, key, None))
        return changes

    def copy(self):
        copy = BlackboardDiff()
        copy.current = {board: dict(entries) for board, entries in self.current.items()}
        return copy


class BlackboardTrack:
    """Per-key blackboard changes of one segment.

    Each ``(board, key)`` keeps parallel lists of change times and JSON strings
    (``None`` marks a removal). Unchanged values are not stored again.
    """

    def __init__(self):
        self.t_start = None         # the first sample, moved up by eviction
        self.t_last = None          # the newest sample
        self.nbytes = 0
        self._boards = {}           # board -> time first seen, in tree order
        self._current = BlackboardDiff()    # the values as of the newest sample
        self._ts = {}               # (board, key) -> [ts]
        self._values = {}           # (board, key) -> [json or None]

    @property
    def boards(self):
        """``{board: time first seen}``, in first-seen order."""
        return self._boards

    def add(self, t, boards):
        """Record one ``{board: {key: value}}`` sample. Returns the changes as
        ``[(board, key, json_or_None)]``."""
        if self.t_start is None:
            self.t_start = t
        self.t_last = t
        for board in boards:
            self._boards.setdefault(board, t)
        changes = self._current.update(boards)
        for board, key, text in changes:
            self._ts.setdefault((board, key), []).append(t)
            self._values.setdefault((board, key), []).append(text)
            self.nbytes += len(text or "")
        return changes

    def changes(self):
        """Every retained change as ``(t, board, key, json_or_None)``, in time order."""
        return sorted((t, board, key, text)
                      for (board, key), times in self._ts.items()
                      for t, text in zip(times, self._values[(board, key)]))

    def at(self, t):
        """``{board: {key: value}}`` as of time ``t``, or None before ``t_start``."""
        if self.t_start is None or t < self.t_start:
            return None
        out = {board: {} for board, seen in self._boards.items() if seen <= t}
        for (board, key), times in self._ts.items():
            i = bisect.bisect_right(times, t) - 1
            if i >= 0 and self._values[(board, key)][i] is not None:
                out[board][key] = json.loads(self._values[(board, key)][i])
        return out

    def evict_before(self, t):
        """Drop changes older than ``t``, keeping per key the latest one at or
        before ``t`` so ``at`` stays correct from ``t`` on. True if any went."""
        if self.t_start is None or t < self.t_start:
            return False
        self.t_start = t
        dropped = False
        for name in list(self._ts):
            times, values = self._ts[name], self._values[name]
            i = bisect.bisect_right(times, t) - 1
            if i >= 0 and values[i] is None:
                i += 1                      # a removal as the base: the key is just absent
            if i > 0:
                self.nbytes -= sum(len(text or "") for text in values[:i])
                del times[:i], values[:i]
                dropped = True
            if not times:
                del self._ts[name], self._values[name]
        return dropped

    def evict_oldest(self):
        """Drop the oldest change that isn't some key's base. False if none
        went (none is left), so a caller looping on it always ends."""
        nexts = [times[1] for times in self._ts.values() if len(times) > 1]
        return bool(nexts) and self.evict_before(min(nexts))

    def snapshot(self):
        """A copy that later samples and evictions leave as it is."""
        copy = BlackboardTrack()
        copy.t_start, copy.t_last, copy.nbytes = self.t_start, self.t_last, self.nbytes
        copy._boards = dict(self._boards)
        copy._current = self._current.copy()
        copy._ts = {name: list(times) for name, times in self._ts.items()}
        copy._values = {name: list(values) for name, values in self._values.items()}
        return copy

    def clear(self):
        self.__init__()


# --------------------------------------------------------------------------- #
# Recording
# --------------------------------------------------------------------------- #
class Recording:
    """Segments in time order, gaps between or inside them, and the limits.

    ``gaps`` are ``(t_from, t_to, kind)`` with kind ``"outage"`` or ``"overflow"``.
    """

    def __init__(self, keep_us=600_000_000, max_bytes=200 * _MIB, bb_max_bytes=64 * _MIB):
        self.keep_us = keep_us
        self.max_bytes = max_bytes
        self.bb_max_bytes = bb_max_bytes
        self.segments = []
        self.gaps = []
        self.head = None
        # The session's start: the first segment's t_begin. Eviction never
        # moves it, so the dashboard's elapsed times hold still; a new klein
        # process is a new session (an opened file: the file's start).
        self.t_origin = None
        self._next_id = 0
        # True while a size cap, not the time window, decides how far back
        # that history reaches (shown by the rail's recorder).
        self.transitions_capped = False
        self.blackboard_capped = False
        # Called as listener(event, *args) after each change, for streaming to
        # dashboards (klein/streaming.py). Events: ("segment", segment),
        # ("segment_end", segment), ("append", segment, first_seq), ("head",),
        # ("gap", gap), ("bb", segment, t, changes, new_boards), and ("evict",)
        # when eviction changed the extent().
        self.listener = None

    def _notify(self, *event):
        if self.listener is not None:
            self.listener(*event)

    @property
    def open_segment(self):
        if self.segments and self.segments[-1].t_end is None:
            return self.segments[-1]
        return None

    @property
    def t_min(self):
        """The earliest retained time, or None when nothing is recorded."""
        return self.segments[0].t_start if self.segments else None

    @property
    def ended_at(self):
        """When the newest segment ended: None while it is open, or with none."""
        return self.segments[-1].t_end if self.segments else None

    def extent(self):
        """What eviction can change: the earliest time, and per retained segment
        ``[seg, start_seq, t_start, blackboard t_start]``."""
        return (self.t_min,
                [[s.id, s.start_seq, s.t_start, s.blackboard.t_start] for s in self.segments])

    def begin_segment(self, layout, t_begin, baseline):
        if self.open_segment is not None:
            self.end_segment(t_begin)
        segment = Segment(self._next_id, layout, t_begin, baseline)
        if self.t_origin is None:
            self.t_origin = t_begin
        self._next_id += 1
        self.segments.append(segment)
        self._notify("segment", segment)
        return segment

    def end_segment(self, t_end):
        segment = self.open_segment
        segment.t_end = t_end
        self._notify("segment_end", segment)

    def end_at_head(self):
        """End the open segment, if any, when klein last heard from the robot:
        at the head or at its newest blackboard sample, whichever is later (a
        ``B`` answered after the last drain), and never before its begin."""
        segment = self.open_segment
        if segment is not None:
            heard = [t for t in (self.head, segment.blackboard.t_last) if t is not None]
            self.end_segment(max(heard + [segment.t_begin]))

    def append(self, records):
        segment = self.open_segment
        first_seq = segment.head_seq
        segment.append(records)
        if segment.head_seq > first_seq:
            self._notify("append", segment, first_seq)

    def append_after_overflow(self, records):
        """Append records the robot dropped others before (its buffer
        overflowed): an ``overflow`` gap from the newest record to their first."""
        self.add_gap(self.open_segment.last_ts, records[0][0], "overflow")
        self.append(records)

    def advance_head(self, t):
        self.head = t
        self._notify("head")

    def add_gap(self, t_from, t_to, kind):
        self.gaps.append((t_from, t_to, kind))
        self._notify("gap", self.gaps[-1])

    def add_blackboard(self, t, boards):
        segment = self.open_segment
        track = segment.blackboard
        first = track.t_start is None
        new_boards = [board for board in boards if board not in track.boards]
        changes = track.add(t, boards)
        if first or new_boards or changes:
            self._notify("bb", segment, t, changes, new_boards)
        return changes

    def bytes_used(self):
        """``(transition_bytes, blackboard_bytes)``, an estimate of storage."""
        return (sum(s.transition_bytes for s in self.segments),
                sum(s.blackboard.nbytes for s in self.segments))

    def debug_dump(self):
        """Everything retained, as JSON-able data, for ``GET /debug/state``:
        the segments, runs, gaps, every record, the head state, the
        blackboard history and the bytes used."""
        segment = self.open_segment
        return {
            "head": self.head,
            "t_min": self.t_min,
            "t_origin": self.t_origin,
            "segments": [{"id": s.id, "t_begin": s.t_begin, "t_end": s.t_end,
                          "start_seq": s.start_seq, "head_seq": s.head_seq,
                          "start_state": list(s.state_at_seq(s.start_seq)),
                          "layout_id": s.layout.generation} for s in self.segments],
            "runs": [[s.id for s in run] for run in self.runs()],
            "gaps": [list(gap) for gap in self.gaps],
            "records": [[ts, uid, status] for s in self.segments
                        for _seq, ts, uid, status in s.iter_records(s.start_seq, s.head_seq)],
            "state": (decode_state(segment.state, segment.layout.uids)
                      if segment is not None else None),
            "blackboard": [{"seg": s.id, "t_start": s.blackboard.t_start,
                            "boards": dict(s.blackboard.boards),
                            "changes": [list(c) for c in s.blackboard.changes()]}
                           for s in self.segments],
            "bytes": list(self.bytes_used()),
        }

    def runs(self):
        """The retained segments grouped into tree runs: maximal consecutive
        segments sharing one layout object (a same-XML restart stays in its
        run, a swap starts a new one). One ``.btlog`` is saved per run."""
        runs = []
        for segment in self.segments:
            if runs and runs[-1][-1].layout is segment.layout:
                runs[-1].append(segment)
            else:
                runs.append([segment])
        return runs

    def evict(self, now):
        """Apply the keep window, the blackboard sub-cap and the total cap, in
        that order, then drop what is left empty and say which limit binds."""
        before, cutoff = self.extent(), now - self.keep_us
        self._evict_window(cutoff)
        bb_cut = self._cap_blackboard()
        transitions_cut = self._cap_total()
        self._drop_dead(cutoff)
        self._update_capped(cutoff, bb_cut, transitions_cut)
        if self.extent() != before:
            self._notify("evict")

    def _evict_window(self, cutoff):
        """The keep window: sealed chunks wholly before ``cutoff``, and the
        blackboard before it (all of an ended segment's that ended before it)."""
        while (segment := self._oldest_sealed()) and segment.chunks[0].ts[-1] < cutoff:
            segment._drop_first_chunk()
        for segment in self.segments:
            if _ended_before(segment, cutoff):
                segment.blackboard.clear()
            else:
                segment.blackboard.evict_before(cutoff)

    def _cap_blackboard(self):
        """The blackboard sub-cap: the oldest changes go while over it. True
        if it cut any."""
        cut = False
        while self.bytes_used()[1] > self.bb_max_bytes and self._evict_oldest_blackboard():
            cut = True
        return cut

    def _cap_total(self):
        """The total cap: the oldest sealed chunks go while over it. True if it
        cut any. Applied after the sub-cap, so the blackboard can't push out
        transitions that fit beside it."""
        cut = False
        total = sum(self.bytes_used())
        while total > self.max_bytes and (segment := self._oldest_sealed()):
            total -= segment.chunks[0].nbytes
            segment._drop_first_chunk()
            cut = True
        return cut

    def _drop_dead(self, cutoff):
        """An ended segment wholly before the window has nothing left to show,
        nor a gap that ends before the earliest retained time."""
        self.segments = [s for s in self.segments if not _ended_before(s, cutoff)]
        self.gaps = [gap for gap in self.gaps if self.t_min is not None and gap[1] >= self.t_min]

    def _update_capped(self, cutoff, bb_cut, transitions_cut):
        """Set the capped flags: a cap's cut stays the binding limit until the
        window's cutoff passes it."""
        bb_start = min((s.blackboard.t_start for s in self.segments
                        if s.blackboard.t_start is not None), default=None)
        self.transitions_capped = _still_capped(
            transitions_cut, self.transitions_capped, self.t_min, cutoff)
        self.blackboard_capped = _still_capped(
            bb_cut, self.blackboard_capped, bb_start, cutoff)

    def _oldest_sealed(self):
        """The segment holding the oldest chunk that can no longer grow, if any."""
        for segment in self.segments:
            if segment.chunks:
                sealed = segment.chunks[0].full or segment.t_end is not None
                return segment if sealed else None
        return None

    def _evict_oldest_blackboard(self):
        for segment in self.segments:
            if segment.blackboard.nbytes == 0:
                continue
            if segment.blackboard.evict_oldest():
                return True
            if segment.t_end is not None:   # an ended segment's bases can go too
                segment.blackboard.clear()
                return True
            return False
        return False


def _ended_before(segment, t):
    """Whether ``segment`` ended before ``t`` (an open one hasn't)."""
    return segment.t_end is not None and segment.t_end < t


def _still_capped(cut, capped, start, cutoff):
    """Whether a size cap binds a history that starts at ``start``: it cut
    now, or it had and the window's ``cutoff`` hasn't passed the cut yet."""
    return cut or (capped and start is not None and start > cutoff)


def snapshot_run(run):
    """A tree run (``Recording.runs()``) as segment snapshots, to export
    outside the event loop while the recording goes on."""
    return [segment.snapshot() for segment in run]

