"""What a recording's history answers (``recording.js``): tree runs, a node's
changes, failures and ``ranIn``, and the overview's counts, expected from the
reference Model.
"""
from klein import mock_robot
from klein.groot2_protocol import decode_transitions
from klein.layout import parse_layout
from klein.recording import Recording
from klein.streaming import Streamer
from tests.make_vectors.reference import Model, children
from tests.helpers import layout
from tests.make_vectors.scenarios import (T0, _failures, _layout, _layouts, _node, _visited_recording,
                                          build_named)
from tests.make_vectors.store import _arg, _head_pos, store_cases
from tests.make_vectors.window import _paused_at, _window, _window_call


# --------------------------------------------------------------------------- #
# Tree runs and counts, expected from the reference Model
# --------------------------------------------------------------------------- #
def _tree_run_cases(name, rec):
    return [{"name": f"{name}: treeRuns", "call": "KleinRecording.treeRuns",
             "args": [{"$ref": f"{name}_rec"}], "expect": Model(rec.debug_dump()).runs()}]


def _visited_scenario():
    """Failures and ``ranIn`` where they tell nodes apart: a tree run twice
    around a swap. In its first segment uid 2 starts "was SUCCESS" (it
    ran), uid 3 starts at the 10 + IDLE a publisher writes for an IDLE on
    an idle node (it never ran), uid 1 runs and idles, uid 4 is SKIPPED,
    uid 5 only gets an IDLE; the other tree runs uid 6; and the tree's
    second segment runs uid 6, which its first never did."""
    rec, frames = _visited_recording()
    cases = store_cases("visited", frames)
    cases += [{"name": f"visited_s{s.id}: get", "call": "$visited_rec.segment", "args": [s.id],
               "save": f"visited_s{s.id}"} for s in rec.segments]
    # A leaf failing (uid 6 in the last segment) while the root doesn't is
    # no failure; in the first segment "was SUCCESS" is not running, a
    # SKIPPED record is.
    cases = cases + _failure_and_ran_cases("visited", rec)
    assert next(c for c in cases if c["name"] == "visited: failures")["expect"] == []
    return cases


def _node_change_cases():
    """``nodeChange(seg, uid, seq, dir)`` (and ``nodeChanges``, both ways, and
    ``KleinCursor.changeSteps``, the clocks they give [ and ]) on ``build_named`` (eviction, a
    restart, a swap, duplicate timestamps), from every cursor seq of every
    segment, for every uid, both ways: the cursor seq just past the next
    (dir 1) or previous (dir -1) record that changed uid's state, or null.
    Expected from the reference Model (``changes``, its replay of the dump),
    and those changes' times checked against ``Model.intervals``."""
    rec, frames = build_named()
    model = Model(rec.debug_dump())
    cases = store_cases("named", frames)
    for s in rec.segments:
        seg, records = model.segments[s.id]
        changes = {uid: model.changes(s.id, uid) for uid in s.layout.uids}
        ref = f"named_s{s.id}"
        cases.append({"name": f"{ref}: get", "call": "$named_rec.segment", "args": [s.id],
                      "save": ref})
        first = min(ts for ts, _u, _s in records) - 1
        for uid, seqs in changes.items():
            starts = [t0 for t0, _t1, _v in model.intervals(s.id, uid, first, rec.head)[1:]]
            assert [model.record(s.id, q - 1)[0] for q in seqs] == starts, (s.id, uid)
            for seq in range(seg["start_seq"], seg["head_seq"] + 1):
                nxt = next((q for q in seqs if q > seq), None)
                prev = next((q for q in reversed(seqs) if q < seq), None)
                for direction, want in ((1, nxt), (-1, prev)):
                    cases.append({"name": f"{ref}: nodeChange uid {uid} from {seq} dir {direction}",
                                  "call": "KleinRecording.nodeChange",
                                  "args": [{"$ref": ref}, uid, seq, direction], "expect": want})
                # Both at once, asked twice (the second answer kept).
                cases += [{"name": f"{ref}: nodeChanges uid {uid} from {seq} ({ask})",
                           "call": "KleinRecording.nodeChanges", "args": [{"$ref": ref}, uid, seq],
                           "expect": [prev, nxt]} for ask in ("asked", "again")]
                # [ and ] on the selected node: the cursor paused just past each.
                cases.append({"name": f"{ref}: changeSteps node {uid} from {seq}",
                              "call": "KleinCursor.changeSteps",
                              "args": [{"$ref": "named_rec"}, {"kind": "node", "uid": uid},
                                       {"seg": s.id, "seq": seq, "t": 0, "live": False}],
                              "expect": [None if q is None else {"mode": "paused", "seg": s.id, "seq": q}
                                         for q in (prev, nxt)]})
    some = {"seg": rec.segments[0].id, "seq": rec.segments[0].start_seq, "t": 0, "live": False}
    cases += [{"name": f"changeSteps with {what}", "call": "KleinCursor.changeSteps",
               "args": [{"$ref": "named_rec"}, sel, pos], "expect": [None, None]}
              for what, sel, pos in (("no selection", None, some),
                                     ("no position", {"kind": "node", "uid": 1}, None))]
    return cases


def _failure_and_ran_cases(name, rec):
    """``failures`` and ``ranIn`` on the recording saved as ``name``,
    expected from the reference Model: the failures over every kept segment,
    and per segment what ran in windows before it, round its records, over
    all of it and of no length."""
    ref = {"$ref": f"{name}_rec"}
    model = Model(rec.debug_dump(), _layouts(rec))
    cases = [{"name": f"{name}: failures", "call": "KleinRecording.failures", "args": [ref],
              "expect": _failures(model)}]
    for s in rec.segments:
        end = s.t_end if s.t_end is not None else rec.head
        times = [r[1] for r in s.iter_records(s.start_seq, s.head_seq)]
        mid = times[len(times) // 2]
        windows = [(s.t_begin - 1000, s.t_begin - 1), (s.t_begin - 1000, s.t_begin),
                   (mid - 50, mid + 50), (mid, mid), (s.t_begin, end), (end - 40, end + 1000)]
        for t0, t1 in windows:
            cases.append({"name": f"{name}_s{s.id}: ranIn {t0 - T0}..{t1 - T0}",
                          "call": "KleinRecording.ranIn",
                          "args": [{"$ref": f"{name}_s{s.id}"}, t0, t1],
                          "expect": sorted(model.ran_in(s.id, t0, t1))})
    # ranInTree: per tree drawn, over the segments of that tree that had
    # not ended before the window.
    for tree_id in dict.fromkeys(s.layout.tree["id"] for s in rec.segments):
        mine = [s for s in rec.segments if s.layout.tree["id"] == tree_id]
        for t0, t1 in ((rec.t_min, rec.head), (mine[0].t_begin, mine[0].t_begin + 100),
                       (mine[-1].t_end or rec.head, rec.head + 1000)):
            want = set().union(*(model.ran_in(s.id, t0, t1) for s in mine
                                 if s.t_end is None or s.t_end >= t0))
            cases.append({"name": f"{name}: ranInTree {tree_id} {t0 - T0}..{t1 - T0}",
                          "call": "KleinRecording.ranInTree", "args": [ref, tree_id, t0, t1],
                          "expect": sorted(want)})
    return cases


# A tree to fail in: a Sequence over a Parallel of two leaves and an
# Inverter over a third.
FAIL_TREE = _node(1, "Sequence", [_node(2, "Parallel", [_node(3, "a"), _node(4, "b")]),
                                  _node(5, "Inverter", [_node(6, "c")])])
# And one of decorators: a Fallback over a Sequence of two leaves, a leaf,
# and a Retry over a Repeat over an Inverter over a leaf.
DECOR_TREE = _node(1, "Fallback", [
    _node(2, "Sequence", [_node(3, "a"), _node(4, "b")]), _node(5, "d"),
    _node(6, "Retry", [_node(7, "Repeat", [_node(8, "Inverter", [_node(9, "c")])])])])
R_, S_, F_, I_ = 1, 2, 3, 0                             # RUNNING, SUCCESS, FAILURE, IDLE
GAP_STEP = (100, [(4, R_), (4, S_)])


def _failure_scenario():
    """``failures`` asked as the recording grows and is evicted, each
    answer by hand and from the reference Model: the pin walks down from the
    root to the child whose FAILURE came last in the node's own run, and
    stops at a node none of whose children failed. Run 1: both of the
    Parallel's leaves fail, b last: b. Run 2: a fails, b succeeds: a. Run
    3: no leaf fails, the Inverter does: the Inverter. Run 4: a fails but
    the Parallel succeeds, then the Inverter over a success fails: the
    Inverter, not the last leaf to fail. Run 5: a fails, then its records
    are evicted before the Parallel and the root fail: of what is kept,
    the Parallel. A leaf failing while the root doesn't is no failure.
    On DECOR_TREE: every child of the Fallback fails, the Retry last; in
    its second try the Inverter fails over c's success, though c failed
    in the round before (the Inverter succeeding over it, so the Repeat
    went round again): the Inverter."""
    idle = [(u, I_) for u in (1, 2, 3, 4, 5, 6)]
    filler = [(4, R_), (4, S_)] * 6
    steps = [
        [(1, R_), (2, R_), (3, R_), (4, R_), (3, F_), (4, F_), (2, F_), (1, F_), *idle,
         (1, R_), (2, R_), (3, F_), (4, S_), (2, F_), (1, F_), *idle],
        [(1, R_), (2, R_), (3, S_), (4, S_), (2, S_), (5, R_), (6, S_),
         (5, F_), (1, F_), *idle, (1, R_), (2, R_), (3, F_), (4, S_), (2, S_), (5, R_), (6, S_),
         (5, F_), (1, F_), *idle, (1, R_), (2, R_), (3, F_), *filler],
        [*filler, (2, F_), (1, F_)],                    # the end of run 5
        GAP_STEP,                                       # time passes: its start goes
    ]
    cases = _failure_cases("fail", FAIL_TREE, steps, [[4, 3], [4, 3, 5, 5], [4, 3, 5, 5, 3], [2]], 100)
    decor = [(1, R_), (2, R_), (3, S_), (4, F_), (2, F_), (5, R_), (5, F_), (6, R_),
             (7, R_), (8, R_), (9, S_), (8, F_), (7, F_),                            # the Retry's first try
             (7, R_), (8, R_), (9, F_), (8, S_), (8, R_), (9, S_), (8, F_), (7, F_),  # and its second
             (6, F_), (1, F_)]
    return cases + _failure_cases("decor", DECOR_TREE, [decor], [[8]], 10_000)


def _barista_failure_cases():
    """``failures`` on one lap of the mock's barista, recorded as the mock
    records it: its root fails when the cup regrasp's last try fails too,
    pinned on that GraspCup (uid 28, not the first try's 24), and on
    ShotTimeOk (uid 43)."""
    tree = mock_robot.BARISTA
    lay = parse_layout(tree.xml, 1)
    clock = [0.0]
    recorder = mock_robot.TransitionRecorder(clock=lambda: clock[0], wall_clock=lambda: T0 / 1e6)
    recorder.start()
    before = {}
    for dur, status, _bb in tree.timeline:
        recorder.record(before, status, tree.uids)
        before = status
        clock[0] += dur * 0.01
    records = [(T0 + t, uid, status) for t, uid, status in decode_transitions(recorder.drain())]
    rec, frames = Recording(), []
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("barista")
    rec.begin_segment(lay, T0, bytearray(lay.size))
    rec.append(records)
    rec.advance_head(records[-1][0])
    want = _failures(Model(rec.debug_dump(), _layouts(rec)))
    assert {f["uid"] for f in want} == {28, 43}, want
    return store_cases("barista", frames) + [{"name": "barista: failures", "call": "KleinRecording.failures",
                                              "args": [{"$ref": "barista_rec"}], "expect": want}]


def _failure_cases(name, tree, steps, hand, keep_us):
    """``failures`` on a recording of ``tree`` after each step of records
    (GAP_STEP: time passes, then a few records),
    as ``hand`` lists their pins and as the reference Model has them."""
    uids = sorted(children(tree))
    lay = layout(tree=tree, uids=uids)
    rec, frames, ref = Recording(keep_us=keep_us), [], {"$ref": f"{name}_rec"}
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe(name)
    rec.begin_segment(lay, T0, bytearray(lay.size))
    t = T0
    cases = store_cases(name, frames)
    for i, records in enumerate(steps):
        del frames[:]
        if records is GAP_STEP:
            t, records = t + GAP_STEP[0], GAP_STEP[1]
        rec.append([(t + j + 1, uid, status) for j, (uid, status) in enumerate(records)])
        t += len(records)
        rec.advance_head(t)
        rec.evict(t)
        model = Model(rec.debug_dump(), _layouts(rec))
        want = _failures(model)
        assert [f["uid"] for f in want] == hand[i], (name, i, want)
        cases += [{"name": f"{name}: ingest {i}.{j}", "call": f"${name}.ingest", "args": [_arg(f)],
                   "expect": True} for j, f in enumerate(frames)]
        cases.append({"name": f"{name}: failures after step {i}", "call": "KleinRecording.failures",
                      "args": [ref], "expect": want})
    return cases


def _count_cases(name, rec):
    """``countIn`` between neighbouring edges at every 7th record time, a µs
    either side, each segment's begin and past both ends, and over wider
    spans across segments, the gap and the evicted start; ``busiestColumn``
    at a few column lengths."""
    ref = {"$ref": f"{name}_rec"}
    model = Model(rec.debug_dump())
    times = sorted({r[0] for _s, records in model.segments.values() for r in records})
    edges = sorted({t + e for t in times[::7] for e in (-1, 0, 1)}
                   | {s.t_begin for s in rec.segments} | {rec.t_min - 1, rec.head + 1})
    cases = [{"name": f"{name}: countIn {len(e)} edges from {e[0] - T0}", "call": "KleinRecording.countIn",
              "args": [ref, e], "expect": [model.count_in(a, b) for a, b in zip(e, e[1:])]}
             for e in (edges, edges[::9], [edges[0], edges[-1]], edges[5:6])]
    cases += [{"name": f"{name}: busiestColumn {d}", "call": "KleinRecording.busiestColumn",
               "args": [ref, d], "expect": model.busiest_column(d)} for d in (1, 7, 40, 1000)]
    return cases


def _growing_cases(d=50):
    """``busiestColumn`` (at one column length, as the overview asks it) and
    two windows, asked again as the recording grows: a drain adding to the
    column the last one ended in, then a new segment after a gap. Live, a
    200 µs window follows the head; made 30 s (longer than the recording)
    and paused, it holds still where the pause left it, pans right up to the
    head and left down to that pause point, and follows the head again live.
    Paused from the start, a 30 s one holds still through a scrub, its
    release and the head moving on."""
    rec, frames, ref = Recording(), [], {"$ref": "grow_rec"}
    Streamer(rec, lambda clients, f: frames.append(f)).subscribe("grow")
    a, b = _layout(1, [1, 2, 3]), _layout(2, [1, 2, 3, 4])
    rec.begin_segment(a, T0, bytearray(a.size))
    steps = [lambda: rec.append([(T0 + 10, 1, 1), (T0 + 10, 2, 1), (T0 + 20, 2, 2)]),
             lambda: rec.append([(T0 + 20, 3, 1), (T0 + 30, 1, 2), (T0 + 200, 1, 1)]),
             lambda: (rec.end_segment(T0 + 300), rec.add_gap(T0 + 300, T0 + 400, "outage"),
                      rec.begin_segment(b, T0 + 400, bytearray(b.size)),
                      rec.append([(T0 + 401, 4, 1), (T0 + 420, 4, 2), (T0 + 449, 1, 1)]))]
    # After each step, given the cursor live and paused at T0 + 10: the
    # windows' calls, [(window, call, args, the window expected)]. The heads
    # are T0 + 20, + 200 and + 449.
    wide = lambda t: _window(t, 30_000_000, True)      # 30 s: longer than the recording
    windows = [
        lambda live, paused: [("following", "sync", [ref, live], wide(T0 + 20)),
                              ("following", "set", [T0 + 20, 200], _window(T0 + 20, 200, True)),
                              ("held", "sync", [ref, paused], wide(T0 + 20)),
                              ("held", "hold", [True], wide(T0 + 20))],
        lambda live, paused: [("following", "sync", [ref, live], _window(T0 + 200, 200, True)),
                              ("following", "set", [T0 + 200, 30_000_000], wide(T0 + 200)),
                              ("held", "sync", [ref, paused], wide(T0 + 20)),
                              ("held", "hold", [False], wide(T0 + 20))],
        lambda live, paused: [("following", "sync", [ref, paused], wide(T0 + 200)),
                              ("following", "set", [T0 + 300],
                               _window(T0 + 300, 30_000_000, False)),
                              ("following", "set", [T0 + 10_000],
                               _window(T0 + 449, 30_000_000, False)),
                              ("following", "set", [T0],
                               _window(T0 + 200, 30_000_000, False)),
                              ("following", "sync", [ref, live], wide(T0 + 449)),
                              ("held", "sync", [ref, paused], wide(T0 + 20))]]
    cases = store_cases("grow", frames)
    cases += [{"name": f"grow: a {w} window", "call": "KleinWindow.create", "save": f"grow_{w}"}
              for w in ("following", "held")]
    for i, step in enumerate(steps):
        del frames[:]
        step()
        rec.advance_head(rec.segments[-1].last_ts)
        cases += [{"name": f"grow: ingest {i}.{j}", "call": "$grow.ingest", "args": [_arg(f)],
                   "expect": True} for j, f in enumerate(frames)]
        cases.append({"name": f"grow: busiestColumn {d} after step {i}",
                      "call": "KleinRecording.busiestColumn", "args": [ref, d],
                      "expect": Model(rec.debug_dump()).busiest_column(d)})
        for w, call, args, expect in windows[i](_head_pos(rec), _paused_at(rec, T0 + 10)):
            cases += _window_call(f"grow_{w}", f"grow: the {w} window after step {i}",
                                  call, args, expect)
    return cases
