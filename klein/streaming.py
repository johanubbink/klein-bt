"""klein.streaming — the recording, streamed to dashboards over the WebSocket.

Fills the browser's mirror (``static/recording.js``): a backfill, then the
incremental stream. See docs/protocol.md, "Streaming the recording".
"""

import json
import secrets
import struct

from .groot2_protocol import encode_transition

# The binary records frame: docs/protocol.md.
RECORDS_CHUNK_START = 1
RECORDS_APPEND = 2
RECORDS_HEADER_FORMAT = "<BIIIqH"
RECORDS_HEADER_SIZE = struct.calcsize(RECORDS_HEADER_FORMAT)


def encode_records(kind, seg, seq0, first_seq, keyframe, ts, uids, statuses):
    """One binary records frame."""
    base = min(ts)
    out = bytearray(struct.pack(RECORDS_HEADER_FORMAT, kind, seg, seq0, first_seq,
                                base, len(keyframe)))
    out += keyframe
    out += struct.pack("<I", len(ts))
    for t, uid, status in zip(ts, uids, statuses):
        out += encode_transition(t - base, uid, status)
    return bytes(out)


def records_frames(segment, first_seq):
    """The records frames for ``segment``'s seqs from ``first_seq`` to its head:
    an append to the chunk ``first_seq`` falls in, unless it starts there, then
    one chunk start per later chunk. Each is encoded as it is taken."""
    chunks = segment.chunks
    first = len(chunks)                     # a drain touches the last chunk or two
    while first > 0 and chunks[first - 1].seq0 + len(chunks[first - 1]) > first_seq:
        first -= 1
    for chunk in chunks[first:]:
        lo = max(first_seq, chunk.seq0) - chunk.seq0
        yield encode_records(
            RECORDS_CHUNK_START if lo == 0 else RECORDS_APPEND, segment.id, chunk.seq0,
            chunk.seq0 + lo, chunk.keyframe if lo == 0 else b"",
            chunk.ts[lo:], chunk.uid[lo:], chunk.status[lo:])


def _text(frame_type, **fields):
    return json.dumps({"type": frame_type, **fields})


def rec_frame(source, name, recording, session=None):
    """``session`` names the streamer: a restarted gateway numbers its
    segments and seqs afresh."""
    return _text("rec", source=source, name=name, keep_us=recording.keep_us,
                 t_origin=recording.t_origin, session=session)


def segment_frame(segment, previous):
    """``state`` is the state at ``start_seq``, the first retained seq: the
    baseline for a new segment. ``layout`` is left out when ``previous``, the
    segment before it, has the same one (the browser then shares that one's)."""
    fields = {"seg": segment.id, "layout_id": segment.layout.generation,
              "t_begin": segment.t_begin, "max_uid": len(segment.baseline) - 1,
              "uids": segment.layout.uids, "start_seq": segment.start_seq,
              "state": list(segment.state_at_seq(segment.start_seq))}
    if previous is None or previous.layout is not segment.layout:
        fields["layout"] = segment.layout.tree
    return _text("segment", **fields)


def segment_end_frame(segment):
    return _text("segment_end", seg=segment.id, t_end=segment.t_end)


def gap_frame(gap):
    t_from, t_to, kind = gap
    return _text("gap", t_from=t_from, t_to=t_to, kind=kind)


def bb_frame(segment, t, changes, boards):
    """``changes`` are ``(board, key, json_or_None)``; None is a removal.
    The values' JSON text goes in as it is stored."""
    head = _text("bb", seg=segment.id, t=t,
                 removed=[[b, k] for b, k, v in changes if v is None], boards=list(boards))
    values = ", ".join(f"[{json.dumps(b)}, {json.dumps(k)}, {v}]"
                       for b, k, v in changes if v is not None)
    return f'{head[:-1]}, "changes": [{values}]}}'


def head_frame(recording):
    capped = [name for name, cut in (("transitions", recording.transitions_capped),
                                     ("blackboard", recording.blackboard_capped)) if cut]
    return _text("head", seg=recording.segments[-1].id, t=recording.head,
                 bytes=list(recording.bytes_used()), capped=capped)


def evict_frame(recording):
    t_min, segments = recording.extent()
    return _text("evict", t_min=t_min, segments=segments)


def blackboard_frames(segment):
    """A segment's retained blackboard history as ``bb`` frames, oldest first."""
    track = segment.blackboard
    if track.t_start is None:
        return
    by_time = {}
    for t, board, key, text in track.changes():
        by_time.setdefault(t, []).append((board, key, text))
    times = sorted(set(by_time) | set(track.boards.values()) | {track.t_start})
    for t in times:
        yield bb_frame(segment, t, by_time.get(t, []),
                       [b for b, seen in track.boards.items() if seen == t])


def backfill_frames(source, name, recording, session=None):
    """Everything a newly connected dashboard needs, in stream order, each
    frame made as it is taken: ``recording`` must hold still meanwhile
    (``Recording.snapshot``)."""
    yield rec_frame(source, name, recording, session)
    for gap in recording.gaps:
        yield gap_frame(gap)
    previous = None
    for segment in recording.segments:
        yield segment_frame(segment, previous)
        yield from blackboard_frames(segment)
        yield from records_frames(segment, segment.start_seq)
        if segment.t_end is not None:
            yield segment_end_frame(segment)
        previous = segment
    if recording.head is not None and recording.segments:
        yield head_frame(recording)
    yield evict_frame(recording)
    yield _text("backfill_done")


# A stream file: what one dashboard was sent, and when, for static/replay.js.
# Per frame: u32 ms since connect, u8 kind (0 text, 1 binary), u32 length.
STREAM_MAGIC = b"klein-stream 1\n"
STREAM_FRAME_FORMAT = "<IBI"


def encode_stream(frames):
    """A stream file's bytes for ``frames``: ``[(seconds, frame)]`` in the
    order sent, at ``seconds`` since the dashboard connected."""
    out = bytearray(STREAM_MAGIC)
    for seconds, frame in frames:
        payload = frame.encode("utf-8") if isinstance(frame, str) else frame
        out += struct.pack(STREAM_FRAME_FORMAT, round(seconds * 1000),
                           0 if isinstance(frame, str) else 1, len(payload))
        out += payload
    return bytes(out)


class Streamer:
    """Streams one recording to subscribed clients through ``send(clients, frame)``.
    ``source`` is ``"robot"`` or ``"file"`` (an opened ``.btlog``)."""

    def __init__(self, recording, send, source="robot", name=""):
        self.recording = recording
        self.send = send
        self.source, self.name = source, name
        self.session = secrets.token_hex(8)
        self.clients = set()
        self._held = {}             # client -> the live frames its backfill has yet to send
        recording.listener = self._on_change

    def backfill(self, client):
        """What ``client`` is sent before the live stream, frame by frame: the
        backfill, then the changes made while it was taken. Taking the last
        one subscribes it. See docs/architecture.md, "Recording"."""
        held = self._held[client] = []
        frames = backfill_frames(self.source, self.name, self.recording.snapshot(), self.session)
        return self._catch_up(client, frames, held)

    def _catch_up(self, client, frames, held):
        yield from frames
        while held:
            yield held.pop(0)
        del self._held[client]
        self.clients.add(client)

    def subscribe(self, client):
        """Send ``client`` the backfill and subscribe it, in one step."""
        for frame in self.backfill(client):
            self.send({client}, frame)

    def unsubscribe(self, client):
        self.clients.discard(client)
        self._held.pop(client, None)

    def _on_change(self, event, *args):
        if self.clients or self._held:
            for frame in self._frames(event, *args):
                if self.clients:
                    self.send(self.clients, frame)
                for held in self._held.values():
                    held.append(frame)

    def _frames(self, event, *args):
        recording = self.recording
        if event == "evict":
            return [evict_frame(recording)]
        if event == "append":
            segment, first_seq = args
            return list(records_frames(segment, first_seq))
        if event == "head":
            return [head_frame(recording)]
        if event == "segment":
            (segment,) = args
            previous = recording.segments[-2] if len(recording.segments) > 1 else None
            return [segment_frame(segment, previous)]
        if event == "segment_end":
            return [segment_end_frame(args[0])]
        if event == "gap":
            return [gap_frame(args[0])]
        if event == "bb":
            segment, t, changes, new_boards = args
            return [bb_frame(segment, t, changes, new_boards)]
        raise ValueError(f"unknown recording event {event!r}")
