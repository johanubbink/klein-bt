"""The recordings the vectors are built on, and what the harness Model reads
of them.

``build`` is the replay scenario (three segments: a tree swap and a same-tree
restart after an outage, chunks with duplicate timestamps, early chunks
evicted, blackboard changes and removals), streamed to a client subscribed
from the start and to one that joins at the end. ``build_named`` is a second
one, on trees with named nodes and subtrees, for the Log's and the Timeline's
helpers. Chunks are 8 records here (``CHUNK_SIZE``), not 1024, so the vectors
stay small: the browser takes chunk boundaries from the frames and never
assumes a size.
"""
import random
from pathlib import Path

from klein.recording import Recording
from klein.streaming import Streamer
from tests.helpers import layout

STATIC = Path(__file__).resolve().parents[2] / "klein" / "static"
CHUNK_SIZE = 8
T0 = 1_759_300_000_000_000          # absolute robot µs, as the gateway records them


def _layout(generation, uids):
    tree = {"id": f"{generation}:1", "uid": uids[0], "name": f"Tree{generation}",
            "children": [{"id": f"{generation}:{u}", "uid": u, "children": []}
                         for u in uids[1:]]}
    return layout(tree=tree, uids=uids, generation=generation)


def build():
    """``(recording, live frames, late frames)``, built under the small chunk size."""
    rng = random.Random(20261001)
    rec = Recording(keep_us=3_000)
    frames = {"live": [], "late": []}
    streamer = Streamer(rec, lambda clients, f: [frames[c].append(f) for c in clients])
    streamer.subscribe("live")
    t = T0
    live = set()                    # uids last seen in a live (non-IDLE) status

    def begin(layout, baseline):
        live.clear()
        live.update(uid for uid, value in enumerate(baseline) if 0 < value < 10)
        rec.begin_segment(layout, t, baseline)

    def drains(layout, count, bb_every=3):
        nonlocal t
        for i in range(count):
            records = []
            for _ in range(rng.randint(1, 6)):
                t += rng.choice((0, 0, 1, 7, 40))       # duplicates on purpose
                uid, status = rng.choice(layout.uids), rng.choice((0, 1, 1, 2, 3))
                if status == 0 and uid not in live:     # a robot never idles an idle node
                    status = 1
                (live.add if status else live.discard)(uid)
                records.append((t, uid, status))
            rec.append(records)
            t += 50
            if i % bb_every == 0:
                boards = {"Main": {"n": i, "pose": {"x": i % 4, "y": [1, 2]}}}
                if i % 2:
                    boards["Main"]["flag"] = True       # removed again next time
                if layout.generation == 2:
                    boards["Sub"] = {} if i % 4 else {"goal": "door"}
                rec.add_blackboard(t, boards)
            rec.advance_head(t)
            rec.evict(t)

    a, b = _layout(1, [1, 2, 3, 4, 5]), _layout(2, [1, 2, 3, 4, 5, 6, 7])
    begin(a, bytearray([0, 0, 0, 12, 0, 0]))
    drains(a, 14)
    t += 100
    begin(b, bytearray(b.size))          # a swap: ends segment 0
    drains(b, 9)
    end = t
    rec.end_segment(end)                                # an outage
    t += 900
    rec.add_gap(end, t, "outage")
    begin(b, bytearray([0, 1, 1, 0, 0, 0, 0, 0]))   # same tree: layout shared
    # The arm overlap: records from before the baseline S, which already holds
    # them, replayed on top. An IDLE on an idle node (here 0 and "was
    # SUCCESS") changes nothing.
    rec.append([(t, 3, 0), (t, 4, 2), (t, 4, 0), (t, 4, 0)])
    drains(b, 10)
    streamer.subscribe("late")
    return rec, frames["live"], frames["late"]


def _node(uid, name, children=(), subtree=False):
    node = {"id": f"n{uid}", "uid": uid, "name": name, "children": list(children)}
    if subtree:
        node["is_subtree_root"] = True
    return node


# Two trees with named nodes and a subtree each, for the Log's and the
# Timeline's helpers (which show names).
CROSS = layout(tree={**_node(1, "Sequence", [
    _node(2, "PickLock"), _node(3, "IsDoorOpen"),
    _node(4, "DoorClosed", [_node(5, "tryOpen", [_node(6, "OpenDoor")])], subtree=True)]),
    "root_tree_id": "MainTree"}, uids=[1, 2, 3, 4, 5, 6], generation=1)
PATROL = layout(tree={**_node(1, "ReactiveSequence", [
    _node(2, "VisitWaypoints", [_node(3, "MoveTo"), _node(4, "Dwell")], subtree=True)]),
    "root_tree_id": "PatrolTree"}, uids=[1, 2, 3, 4], generation=2)
# CROSS's XML loaded again: a new layout of a tree of the same name.
CROSS_AGAIN = layout(tree=CROSS.tree, uids=CROSS.uids, generation=3)


def build_named():
    """``(recording, frames)`` on ``CROSS`` and ``PATROL``: a same-tree
    restart, then a tree swap, then after an outage ``CROSS_AGAIN``, left
    open with a blackboard sample after the head; the oldest chunks evicted.
    ``frames`` is every frame a dashboard subscribed from the start got.
    Build it under a small chunk size."""
    rng = random.Random(8)
    rec = Recording(keep_us=40_000)
    frames = []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("x")
    t = T0
    for tree, count in ((CROSS, 40), (CROSS, 15), (PATROL, 20), (CROSS_AGAIN, 10)):
        if tree is CROSS_AGAIN:
            rec.add_gap(t - 500, t, "outage")
        live = set()
        rec.begin_segment(tree, t, bytes(tree.size))
        for _ in range(count):
            records = []
            for _ in range(rng.randint(1, 5)):
                t += rng.choice((0, 3, 40, 900))
                uid, status = rng.choice(tree.uids), rng.choice((0, 1, 1, 2, 3))
                if status == 0 and uid not in live:
                    status = 1
                (live.add if status else live.discard)(uid)
                records.append((t, uid, status))
            rec.append(records)
            rec.advance_head(t)
            rec.evict(t)
            t += 30
        if tree is CROSS_AGAIN:
            break
        rec.end_segment(t)
        t += 500
    rec.add_blackboard(t, {"Main": {"door": "open"}})
    return rec, frames


def dump(rec):
    """What ``GET /debug/state`` dumps of rec's segments, records, head and
    blackboards: all the Model needs for tree runs, counts and the head's
    time."""
    return {"segments": [{"id": s.id, "t_begin": s.t_begin, "start_seq": s.start_seq,
                          "head_seq": s.head_seq, "start_state": list(s.state_at_seq(s.start_seq)),
                          "layout_id": s.layout.generation} for s in rec.segments],
            "records": [[ts, uid, status] for s in rec.segments
                        for _seq, ts, uid, status in s.iter_records(s.start_seq, s.head_seq)],
            "head": rec.head,
            "t_origin": rec.t_origin,
            "blackboard": [{"seg": s.id, "t_start": s.blackboard.t_start,
                            "boards": dict(s.blackboard.boards),
                            "changes": [list(c) for c in s.blackboard.changes()]}
                           for s in rec.segments]}


def _visited_recording():
    """``(recording, frames)``: a tree run twice around a swap, kept whole
    (``_visited_scenario``)."""
    a, b = _layout(1, [1, 2, 3, 4, 5, 6]), _layout(2, [1, 2, 6])
    rec = Recording(keep_us=10**9)
    frames = []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("x")
    t = T0
    for tree, baseline, records in ((a, [0, 0, 12, 10, 0, 0, 0], [(1, 1), (1, 0), (4, 4), (5, 0)]),
                                    (b, [0] * 7, [(6, 1)]),
                                    (a, [0] * 7, [(6, 3)])):
        rec.begin_segment(tree, t, bytearray(baseline))
        rec.append([(t + i, uid, status) for i, (uid, status) in enumerate(records)])
        t += 100
        rec.advance_head(t)
    return rec, frames


def _layouts(rec):
    """Each segment's layout tree, as ``Model(dump, layouts)`` takes them."""
    return {str(s.id): s.layout.tree for s in rec.segments}


def _failures(model):
    """``Model.failures`` as ``KleinRecording.failures`` returns them."""
    return [{"segId": seg, "seq": seq, "t": t, "uid": uid} for seg, seq, t, uid in model.failures()]
