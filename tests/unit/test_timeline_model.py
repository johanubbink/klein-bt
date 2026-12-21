"""The Timeline tab's pure helpers in ``static/recording.js``, under gjs.

* ``intervalsAll`` (every node's intervals in one pass) equals ``intervals``
  per uid, as ``tests/make_vectors/`` writes it from the Python model, over
  windows across a same-tree restart, a tree swap, evicted chunks, before the
  retained start and past the head;
* ``timelineMarks`` turns those intervals into bars, caps, single marks,
  failures and changes by the rule in docs/architecture.md, written again
  here;
* ``timelineSections`` lists a shown tree (``focus.js``'s ``shown``, built
  again here) as sections per subtree, with folds, pills and filters, and
  blackboard keys under the node opening their board, as written again
  here in a different shape (a flat walk, then grouping by owning
  section): a pill is a row of its own (its count, names and uids), a
  folded row's +N is the shown tree's ``below`` (a pill counted once), and
  a filter lists no pill;
* ``keyLane`` gives a key's value at a window's start and its changes in
  it, against ``Model.bb_at`` and ``Model.bb_change``, whole and evicted;
* ``runNumber`` counts the root's runs over everything the store saw of the
  segment's tree run, earlier segments and evicted runs included, at every
  kept record;
* ``timelineWindow`` (``static/view.js``) gives a window's transition count,
  its marks per uid over every segment of the drawn tree (joined across a
  restart), the bands of other trees (another tree, or a new run of the
  same one) and gaps, and the recording's start edge, from each tree's side:
  windows over everything, the evicted start, the start edge at either end,
  across the restart, the gap and the new run, between and just touching
  segments, the open tail past the head and past it, and too many records.

Skips without gjs.
"""
import unittest
from unittest import mock

from klein import recording
from klein.recording import Recording
from tests.harness.js import assert_vectors_pass
from tests.harness.model import Model, name_filter
from tests.make_vectors.blackboard import BB_KEYS, bb_times, bb_track_cases
from tests.make_vectors.scenarios import STATIC, build_named, dump
from tests.make_vectors.store import intervals, store_cases

RUNNING, SUCCESS, FAILURE, SKIPPED = 1, 2, 3, 4
OUTCOMES = (SUCCESS, FAILURE, SKIPPED)
MAX_RECORDS = 20_000                # timeline.js's MAX_WINDOW_RECORDS


def marks(ivs):
    """The Timeline's shapes for one node's intervals."""
    out = {"bars": [], "marks": [], "failures": [], "changes": []}
    for i, iv in enumerate(ivs):
        after = ivs[i + 1]["status"] if i + 1 < len(ivs) else None
        if iv["status"] == RUNNING:
            out["bars"].append({"t0": iv["t0"], "t1": iv["t1"],
                                "end": after if after in OUTCOMES else None})
        if i == 0:
            continue                    # set before the window: not a change
        out["changes"].append(iv["t0"])
        if iv["status"] == FAILURE:
            out["failures"].append(iv["t0"])
        if iv["status"] in OUTCOMES and ivs[i - 1]["status"] != RUNNING:
            out["marks"].append({"t": iv["t0"], "status": iv["status"]})
    return out


def node(id, uid, name, kind, children=(), subtree=False):
    n = {"id": id, "uid": uid, "name": name, "type": name if kind != "SubTree" else "SubTree",
         "category": kind, "children": list(children)}
    if subtree:
        n["is_subtree_root"] = True
        n["board"] = f"{name}::{uid}"
    return n


# Two levels of subtree (tints 1 and 2), a main-tree row after a nested
# section, and a node without a uid.
TREE = {**node("a", 1, "Sequence", "Control", [
    node("b", 2, "Script", "Action"),
    node("c", 3, "Fallback", "Control", [
        node("d", 4, "Inverter", "Decorator", [node("e", 5, "IsDoorClosed", "Condition")]),
        node("f", 6, "DoorClosed", "SubTree", [
            node("g", 7, "tryOpen", "Control", [
                node("h", 8, "OpenDoor", "Action"),
                node("i", 9, "Unlock", "SubTree", [
                    node("j", 10, "PickLock", "Action"), node("k", None, "Wait", "Action")],
                    subtree=True)])], subtree=True)]),
    node("l", 11, "PassThroughDoor", "Action")]), "root_tree_id": "MainTree", "board": "MainTree"}
# Blackboard keys by board: the root's, the nested Unlock's, and a board no
# node opens.
KEYS = {"MainTree": ["door", "goal"], "Unlock::9": ["tries"], "Gone": ["x"]}

# Filters as the search field matches (search.js's nameFilter): "pl" a
# subsequence, "Unlock" and "UNLOCK" smart case, "open door" two words.
CASES = [((), ""), (("d",), ""), (("f",), ""), (("c",), ""), (("a",), ""), (("d", "i"), ""),
         ((), "door"), ((), "pick"), (("f",), "pick"), ((), "Unlock"), ((), "UNLOCK"), ((), "zzz"),
         ((), "maintree"), (("c",), "script"), ((), "pl"), ((), "open door")]
# With keys: open, under a folded section and its parent, the root folded,
# and filtered by a key's name or a node's.
KEY_CASES = [((), ""), (("i",), ""), (("f",), ""), (("a",), ""), ((), "tries"), ((), "door"),
             ((), "goal")]
# With hidden nodes (folded, hidden, filter): the root's first child, a
# folded node over a pill, a whole section's nodes in one pill, a node
# hidden with its subtree, and under a filter.
HIDDEN_CASES = [((), ("b",), ""), (("g",), ("h",), ""), ((), ("d", "f"), ""), ((), ("c",), ""),
                ((), ("b",), "door"), (("c",), ("e",), "")]


def shown(tree, folded=(), hidden=()):
    """``Focus.shown`` again: the layout with ``folded`` and ``below`` on
    every node, each run of hidden siblings one pill keyed by its place."""
    def uids(n):
        return ([n["uid"]] if n["uid"] is not None else []) + [u for c in n["children"] for u in uids(c)]

    def size(n):
        return 1 + sum(size(c) for c in n["children"])

    def pill(parent, before, run):
        return {"id": f"pill:{parent}:{before}", "pill": True, "members": run,
                "uids": [u for m in run for u in uids(m)], "names": [m["name"] for m in run],
                "count": sum(size(m) for m in run), "children": [], "below": 0, "folded": False}

    children, run, before = [], [], "first"
    for child in tree["children"]:
        if child["id"] in hidden:
            run.append(child)
            continue
        if run:
            children.append(pill(tree["id"], before, run))
        run = []
        children.append(shown(child, folded, hidden))
        before = child["id"]
    if run:
        children.append(pill(tree["id"], before, run))
    return {**tree, "children": children, "below": sum(1 + c["below"] for c in children),
            "folded": bool(children) and tree["id"] in folded}


def sections(tree, folded, needle, keys=None, hidden=()):
    """``timelineSections`` of ``tree`` shown with ``folded`` and ``hidden``,
    from its definition: walk the whole shown tree once, decide which nodes
    (and keys, under the node opening their board) are listed, then group
    them under their sections."""
    keep = name_filter(needle)
    flat = []

    def walk(n, depth, tint, subtree, shown, owner):
        if n.get("pill"):
            flat.append({"n": n, "depth": depth, "tint": min(tint, 3), "shown": shown,
                         "owner": owner, "section": False, "below": [], "keys": [], "folded": False})
            return
        section = depth == 0 or bool(n.get("is_subtree_root"))
        if n.get("is_subtree_root"):
            subtree, tint = n["name"], tint + 1
        info = {"n": n, "depth": depth, "tint": min(tint, 3), "subtree": subtree,
                "shown": shown, "owner": owner, "section": section, "below": []}
        flat.append(info)
        is_folded = n["folded"]
        info["keys"] = [{"id": f"{n['id']}#{key}", "key": key, "board": n["board"],
                         "depth": depth + 1, "tint": min(tint, 3), "uid": None,
                         "context": False, "items": []}
                        for key in (keys or {}).get(n.get("board"), [])
                        if (keep(key, "") if keep else shown and not is_folded)]
        start = len(flat)
        for child in n["children"]:
            walk(child, depth + 1, tint, subtree, shown and not is_folded,
                 n["id"] if section else owner)
        info["below"] = flat[start:]
        info["folded"] = is_folded
    walk(shown(tree, folded, hidden), 0, 0, tree.get("root_tree_id") or tree["name"], True, None)

    by_id = {i["n"]["id"]: i for i in flat}
    def is_listed(i):
        if i["n"].get("pill"):          # a filter lists no pill
            return i["shown"] and not keep
        return (i["shown"] or keep) and (not keep or keep(i["n"]["name"], i["subtree"]))

    listed = {i["n"]["id"] for i in flat if is_listed(i)}
    context = set()
    for nid in list(listed) + [i["n"]["id"] for i in flat if i["keys"]]:
        if nid not in listed:           # a section listed only for its keys
            context.add(nid)
        owner = by_id[nid]["owner"]
        while owner is not None:
            if owner not in listed:
                context.add(owner)
            owner = by_id[owner]["owner"]
    if tree["id"] not in listed | context:
        return None

    def uids(b):
        n = b["n"]
        return n["uids"] if n.get("pill") else [n["uid"]] if n["uid"] is not None else []

    def item(i):
        n, below = i["n"], i["below"]
        if n.get("pill"):
            return {"id": n["id"], "pill": True, "uid": None, "names": n["names"], "depth": i["depth"],
                    "tint": i["tint"], "section": False, "count": 0, "expandable": False,
                    "folded": False, "hidden": n["count"], "inner": n["uids"], "context": False,
                    "items": []}
        out = {"id": n["id"], "uid": n["uid"], "name": n["name"], "type": n["type"],
               "category": n["category"], "depth": i["depth"], "tint": i["tint"],
               "section": i["section"],
               "count": len(below), "expandable": bool(n["children"]), "folded": i["folded"],
               "hidden": n["below"] if i["folded"] else 0,
               "inner": [u for b in below for u in uids(b)],
               "context": n["id"] in context, "items": []}
        if i["section"]:
            out["items"] = i["keys"] + [item(j) for j in flat
                                        if j["owner"] == n["id"] and j["n"]["id"] in listed | context]
        return out
    return item(by_id[tree["id"]])


def key_lane(model, seg, board, key, t0, t1):
    """``keyLane``, from ``Model.bb_at`` and ``Model.bb_change``: the key's
    value from t0, or from the blackboard's start when the window opens
    before it (the first sample's value is drawn, not counted as a change),
    and each change in (t0, t1] (a time ``bb_change`` calls its last change)
    with its value then; unset is None."""
    value = lambda t: ((model.bb_at(seg, t) or {}).get(board) or {}).get(key)    # noqa: E731
    e = next(b for b in model.state["blackboard"] if b["seg"] == seg)
    times = sorted({ts for ts, b, k, _text in e["changes"] if (b, k) == (board, key) and t0 < ts <= t1})
    start = e["t_start"]
    begin = start if start is not None and t0 < start <= t1 else t0
    return {"start": value(begin), "from": begin,
            "changes": [{"t": ts, "value": value(ts)} for ts in times
                        if model.bb_change(seg, board, key, ts)[0] == ts]}


def lane_cases(name, evict_before=None):
    """``keyLane`` for every key over windows between the BB_SAMPLES
    times: each pair of neighbours, every third onward, and all of it."""
    cases, model, seg = bb_track_cases(name, evict_before)
    times = bb_times()
    windows = list(zip(times, times[1:])) + list(zip(times, times[3:])) + [(times[0] - 1, times[-1])]
    for t0, t1 in windows:
        for board, key in BB_KEYS:
            cases.append({"name": f"{name}: keyLane {board}/{key} ({t0}, {t1}]",
                          "call": "KleinRecording.keyLane",
                          "args": [{"$ref": f"{name}_track"}, board, key, t0, t1],
                          "expect": key_lane(model, seg, board, key, t0, t1)})
    return cases


def build_with_history():
    """``build_named``, and every record it appended per segment id, the
    evicted ones included, each segment's preceded by those of the earlier
    segments of its tree run (consecutive segments of one layout); a
    ``(None, root, status)`` entry marks where each segment begins, with its
    baseline's root status."""
    history, layouts = {}, {}
    append = Recording.append

    def spy(rec, records):
        segment = rec.segments[-1]
        if segment.id not in history:
            previous = list(history)[-1] if history else None
            same = previous is not None and layouts[previous] is segment.layout
            history[segment.id] = list(history[previous]) if same else []
            # Where the segment begins: its baseline's root status.
            history[segment.id].append((None, segment.layout.tree["uid"],
                                        segment.baseline[segment.layout.tree["uid"]]))
            layouts[segment.id] = segment.layout
        history[segment.id].extend(records)
        return append(rec, records)
    with mock.patch.object(Recording, "append", spy):
        rec, frames = build_named()
    return rec, frames, history


def run_number(history, root, t):
    """``runNumber``: the root's runs started by t (each a root record
    entering RUNNING) over the whole history of the segment's tree run: a
    same-tree restart or resume goes on counting."""
    count, last = 0, None
    for ts, uid, status in history:
        if ts is None:                  # a segment begins from its baseline
            last = status
        elif uid == root and ts <= t:
            count += status == RUNNING and last != RUNNING
            last = status
    return count


def tree_name(layout):
    return layout.tree.get("root_tree_id") or layout.tree["name"]


def window(rec, seg, t0, t1, most):
    """``timelineWindow``, from its definition: the transitions in the window
    (counted by the harness Model); each segment in it, to its end (else the
    next one's begin, else the head's time), as its marks per uid when it ran
    seg's layout and the window holds at most ``most`` (the root's bars
    also as runs, with their segment), else as a band; the gaps it
    overlaps; the recording's start when inside it."""
    model = Model(dump(rec))
    count = model.count_in(t0, t1)
    per, runs, bands = {}, [], []
    for i, s in enumerate(rec.segments):
        later = rec.segments[i + 1:]
        end = s.t_end if s.t_end is not None else later[0].t_begin if later else model.head_time()
        if end < t0 or s.t_begin > t1:
            continue
        if s.layout.generation != seg.layout.generation:
            name = tree_name(s.layout)
            title = (f"Earlier run of {name}" if name == tree_name(seg.layout)
                     else f"The robot ran another tree: {name}")
            bands.append({"from": s.t_begin, "to": end, "kind": "tree", "label": f"tree: {name}",
                          "title": title})
        elif count <= most:
            for uid in s.layout.uids:
                for kind, shapes in marks(intervals(s, uid, t0, min(t1, end))).items():
                    per.setdefault(uid, {}).setdefault(kind, []).extend(shapes)
                    if uid == s.layout.tree["uid"] and kind == "bars":
                        runs += [{"t0": b["t0"], "t1": b["t1"], "seg": s.id} for b in shapes]
    bands += [{"from": a, "to": b, "kind": "gap", "label": kind, "title": f"Not recorded ({kind})"}
              for a, b, kind in rec.gaps if b >= t0 and a <= t1]
    return {"count": count, "tooMany": count > most, "per": [[u, m] for u, m in sorted(per.items())],
            "runs": runs, "bands": bands, "edge": rec.t_min if t0 <= rec.t_min <= t1 else None}


def window_cases(rec):
    """``timelineWindow`` over a table of windows, from the side of each
    tree (the cursor's segment saved as ``seg<id>``)."""
    s0, s1, s2, s3 = rec.segments
    t_min, head = rec.t_min, Model(dump(rec)).head_time()
    windows = {
        "everything": (t_min - 1000, head + 1000),
        "the evicted start": (s0.t_begin, t_min - 1),
        "the start edge at t0": (t_min, t_min + 2000),
        "the start edge at t1": (t_min - 2000, t_min),
        "across the restart": (s0.t_end - 3000, s1.t_begin + 3000),
        "between two segments": (s0.t_end + 1, s1.t_begin - 1),
        "touching both": (s0.t_end, s1.t_begin),
        "across the gap and the new run": (s2.t_end - 2000, s3.t_begin + 2000),
        "the open tail": (s3.t_begin + 1000, head + 500),
        "past the head's time": (head + 10, head + 1000),
    }
    cases = []
    for what, (t0, t1) in windows.items():
        for s in (s0, s2, s3):
            cases.append({"name": f"timelineWindow {what}, seg {s.id}",
                          "call": "KleinView.timelineWindow",
                          "args": [{"$ref": "s_rec"}, {"$ref": f"seg{s.id}"}, t0, t1, MAX_RECORDS],
                          "expect": window(rec, s, t0, t1, MAX_RECORDS)})
    t0, t1 = windows["everything"]
    count = Model(dump(rec)).count_in(t0, t1)
    for most in (count - 1, count):
        cases.append({"name": f"timelineWindow everything, at most {most}",
                      "call": "KleinView.timelineWindow",
                      "args": [{"$ref": "s_rec"}, {"$ref": f"seg{s0.id}"}, t0, t1, most],
                      "expect": window(rec, s0, t0, t1, most)})
    return cases


def vectors():
    """Called with CHUNK_SIZE patched to 8, as ``build_named`` wants."""
    rec, frames = build_named()
    cases = store_cases("s", frames)
    for k, seg in enumerate(rec.segments):
        cases.append({"name": f"segment {seg.id}", "call": "$s_rec.segments.at", "args": [k],
                      "save": f"seg{seg.id}"})
        times = [ts for _seq, ts, _uid, _status in seg.iter_records(seg.start_seq, seg.head_seq)]
        lo, hi, mid = times[0], times[-1], times[len(times) // 2]
        windows = [(seg.t_start - 500, hi + 500), (lo, mid), (mid, mid), (mid - 30, mid + 30),
                   (seg.t_begin - 900, seg.t_start - 1), (hi + 10, hi + 400)]
        uids = seg.layout.uids
        for t0, t1 in windows:
            name = f"seg {seg.id} [{t0 - lo}, {t1 - lo}]"
            expect = {str(uid): intervals(seg, uid, t0, t1) for uid in uids}
            cases.append({"name": f"{name} intervalsAll", "call": "KleinRecording.intervalsAll",
                          "args": [{"$ref": f"seg{seg.id}"}, uids, t0, t1], "expect": expect})
            for uid in uids:
                ivs = expect[str(uid)]
                cases.append({"name": f"{name} uid {uid} timelineMarks",
                              "call": "KleinRecording.timelineMarks", "args": [ivs],
                              "expect": marks(ivs)})
    # Shapes the random recording may not hold: zero-length RUNNING, a node
    # finishing in its first tick, halted to IDLE, skipped, still running.
    hand = [{"t0": 0, "t1": 5, "status": 0}, {"t0": 5, "t1": 5, "status": RUNNING},
            {"t0": 5, "t1": 9, "status": FAILURE}, {"t0": 9, "t1": 12, "status": 13},
            {"t0": 12, "t1": 12, "status": SUCCESS}, {"t0": 12, "t1": 20, "status": RUNNING},
            {"t0": 20, "t1": 21, "status": 11}, {"t0": 21, "t1": 22, "status": SKIPPED},
            {"t0": 22, "t1": 30, "status": RUNNING}]
    cases.append({"name": "hand-made timelineMarks", "call": "KleinRecording.timelineMarks",
                  "args": [hand], "expect": marks(hand)})
    for folded, needle in CASES:
        cases.append({"name": f"sections folded={folded} filter={needle!r}",
                      "call": "KleinRecording.timelineSections",
                      "args": [shown(TREE, folded), needle],
                      "expect": sections(TREE, set(folded), needle)})
    for folded, needle in KEY_CASES:
        cases.append({"name": f"sections with keys folded={folded} filter={needle!r}",
                      "call": "KleinRecording.timelineSections",
                      "args": [shown(TREE, folded), needle, KEYS],
                      "expect": sections(TREE, set(folded), needle, KEYS)})
    for folded, hidden, needle in HIDDEN_CASES:
        cases.append({"name": f"sections with keys folded={folded} hidden={hidden} filter={needle!r}",
                      "call": "KleinRecording.timelineSections",
                      "args": [shown(TREE, folded, hidden), needle, KEYS],
                      "expect": sections(TREE, set(folded), needle, KEYS, hidden)})
    cases += window_cases(rec)
    cases += lane_cases("bb") + lane_cases("bb_evicted", evict_before=5.2)
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinView": str(STATIC / "view.js")}, "cases": cases}, rec


def run_vectors():
    """``runNumber`` at every kept record of each segment of a store that
    saw ``build_named`` from its start, its oldest chunks evicted; and only
    the kept runs' starts kept (eviction bounds them)."""
    rec, frames, history = build_with_history()
    cases = store_cases("h", frames)
    for k, seg in enumerate(rec.segments):
        cases.append({"name": f"segment {seg.id}", "call": "$h_rec.segments.at", "args": [k],
                      "save": f"seg{seg.id}"})
        root = seg.layout.tree["uid"]
        kept = [ts for _seq, ts, _uid, _status in seg.iter_records(seg.start_seq, seg.head_seq)]
        # The evicted runs are counted, not kept: only the kept ones' starts stay.
        cases.append({"name": f"seg {seg.id} keeps the starts of its kept runs only",
                      "get": f"$seg{seg.id}.runStarts.length",
                      "expect": run_number(history[seg.id], root, kept[-1])
                      - run_number(history[seg.id], root, kept[0] - 1)})
        for _seq, ts, _uid, _status in seg.iter_records(seg.start_seq, seg.head_seq):
            cases.append({"name": f"seg {seg.id} runNumber at {ts}", "call": "KleinRecording.runNumber",
                          "args": [{"$ref": f"seg{seg.id}"}, ts],
                          "expect": run_number(history[seg.id], root, ts)})
    return {"modules": {"KleinRecording": str(STATIC / "recording.js")}, "cases": cases}, rec, history


def _shape(kind, cls, left, width=None, status=None):
    """One shape of a node's track, as lanes.js writes it."""
    data = f'data-shape="{kind}"' + ("" if status is None else f' data-status="{status}"')
    size = "" if width is None else f";width:{width}px"
    return f'<i class="{cls}" {data} style="left:{left}px{size}"></i>'


def lane_shape_vectors():
    """``lanes.js`` by hand: a node's track (a bar ended by Success and its
    cap, an open bar at its 2 px least, a single Failure mark, two changes
    below it in one pixel drawn once, a failure inside it; nothing at all),
    and a key's lane on a BlackboardTrack: numbers as levels with a removal
    (a hollow dot, no line), a string flat with its value written beside
    its dot (escaped) where there is room, and no dots once there are more
    than one per 4 px; and the overview's curve as d3 drew it."""
    own = {"bars": [{"t0": 1000, "t1": 1500, "end": 2}, {"t0": 1200, "t1": 1210, "end": None}],
           "marks": [{"t": 1300, "status": 3}], "failures": [], "changes": []}
    node = [
        ({"own": own, "kids": [1400, 1401], "fails": [1600]},
         _shape("bar", "tl-bar s-2", "0.00", "50.00", 2) + _shape("cap", "tl-cap s-2", "47.00", status=2)
         + _shape("bar", "tl-bar s-1", "20.00", "2.00", 1) + _shape("mark", "tl-mark s-3", "28.50", status=3)
         + _shape("kid", "tl-sub kid", "39.00") + _shape("fail", "tl-sub s-3", "59.00", status=3)),
        ({"own": None, "kids": [], "fails": []}, ""),
    ]
    cases = [{"name": f"nodeTrack {i}", "call": "KleinLanes.nodeTrack", "args": [shown, 1000, 0.1],
              "expect": want} for i, (shown, want) in enumerate(node)]
    cases.append({"name": "a track", "call": "KleinRecording.createTrack", "args": [], "save": "track"})
    for t, boards in ((1000, {"B": {"n": 1, "s": "go"}}), (2000, {"B": {"n": 3, "s": "go"}}),
                      (3000, {"B": {"s": "a<b"}})):
        cases.append({"name": f"sample at {t}", "call": "$track.addBoards", "args": [t, boards],
                      "save": "_"})
    svg = '<svg class="tl-steps" width="{}" height="22"><path class="tl-step" d="{}"/>{}</svg>'
    lanes = [
        ("n", 40, svg.format(40, "M0.0 16H8.0M8.0 6H24.0M8.0 16V6",
                             '<circle class="tl-dot" cx="8.0" cy="6" r="2.5"/>'
                             '<circle class="tl-dot unset" cx="24.0" cy="16" r="2.5"/>')),
        ("s", 400, svg.format(400, "M0.0 11H240.0M240.0 11H320.0M240.0 11V11",
                              '<circle class="tl-dot" cx="240.0" cy="11" r="2.5"/>'
                              '<text class="tl-vtext" x="245.0" y="8">a&lt;b</text>')),
        ("n", 4, svg.format(4, "M0.0 16H0.8M0.8 6H2.4M0.8 16V6", "")),
    ]
    cases += [{"name": f"keyTrack {key} {width} px", "call": "KleinLanes.keyTrack",
               "args": [{"$ref": "track"}, "B", key, 1500, 4000, width, 3500], "expect": want}
              for key, width, want in lanes]
    # A window opening before the first sample: the value is drawn from it.
    cases.append({"name": "keyTrack from the first sample", "call": "KleinLanes.keyTrack",
                  "args": [{"$ref": "track"}, "B", "s", 0, 2500, 25, 2500],
                  "expect": svg.format(25, "M10.0 11H25.0", "")})
    # The overview's curve, as d3.area().y0(base).curve(d3.curveBasis) drew it
    # (d3 7.9.0): three points, rounded to 1/1000 px, and five.
    areas = [
        ([[0, 9], [5.0004, 1.33333], [10.12345, 9]], 9,
         "M0,9L0.833,7.722C1.667,6.444,3.334,3.889,5.021,3.889C6.708,3.889,8.416,6.444,9.27,7.722"
         "L10.123,9L10.123,9L9.27,9C8.416,9,6.708,9,5.021,9C3.334,9,1.667,9,0.833,9L0,9Z"),
        ([[2.5, 47.5], [10.25, 30.1], [30.75, 4], [51.25, 20.333], [60, 47.5]], 47.5,
         "M2.5,47.5L3.792,44.6C5.083,41.7,7.667,35.9,12.375,28.65C17.083,21.4,23.917,12.7,30.75,"
         "11.072C37.583,9.444,44.417,14.889,49.292,22.139C54.167,29.389,57.083,38.444,58.542,42.972"
         "L60,47.5L60,47.5L58.542,47.5C57.083,47.5,54.167,47.5,49.292,47.5C44.417,47.5,37.583,47.5,"
         "30.75,47.5C23.917,47.5,17.083,47.5,12.375,47.5C7.667,47.5,5.083,47.5,3.792,47.5L2.5,47.5Z"),
    ]
    cases += [{"name": f"basisArea {len(points)} points", "call": "KleinLanes.basisArea",
               "args": [points, base], "expect": want} for points, base, want in areas]
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinLanes": str(STATIC / "lanes.js")}, "cases": cases + strip_shape_cases()}


def strip_shape_cases():
    """The inspector's strips by hand: a node's row with a pin per failure
    (the cursor's current, two in one pixel drawn once unless one is
    current); a number's step sparkline over its area, unset left blank; an
    enum's segments, shaded by first appearance (a value back again keeps
    its shade), the cursor's emphasised, labelled (escaped) only where the
    label fits; an object's ticks on a base line to the head, the last one
    at or before the cursor emphasised."""
    marks = {"bars": [{"t0": 1000, "t1": 1400, "end": 3}], "marks": [{"t": 1600, "status": 3}],
             "failures": [1400, 1600, 1601], "changes": []}
    cases = [{"name": "nodeStrip", "call": "KleinLanes.nodeStrip", "args": [marks, 1000, 0.1, 1600],
              "expect": _shape("bar", "tl-bar s-3", "0.00", "40.00", 3) + _shape("cap", "tl-cap s-3", "37.00", status=3)
              + _shape("mark", "tl-mark s-3", "58.50", status=3)
              + '<i class="ov-pin" data-shape="pin" style="left:40.00px"></i>'
              + '<i class="ov-pin current" data-shape="pin" data-current style="left:60.00px"></i>'
              + '<i class="ov-pin" data-shape="pin" style="left:60.10px"></i>'},
             {"name": "nodeStrip with no marks", "call": "KleinLanes.nodeStrip", "args": [None, 1000, 0.1, 1600],
              "expect": ""}]
    svg = '<svg class="ln-strip" width="{}" height="24">{}</svg>'
    seg = ('<rect class="ln-seg v{}{}" data-shape="seg" data-value="{}" x="{}" y="6" width="{}" height="12"'
           ' rx="2"/>')
    label = '<text class="ln-seg-t{}" data-shape="label" x="{}" y="16">{}</text>'
    tick = '<line class="ln-tick{}" data-shape="tick" x1="{x}" x2="{x}" y1="6" y2="18"/>'
    strips = [
        ("a number", {"start": 1, "from": 1500, "changes": [{"t": 2000, "value": 3}, {"t": 3000, "value": None}]}, 40, 2500,
         {"kind": "number", "html": svg.format(40, '<path class="ln-area" data-shape="area" '
                                                   'd="M0.0 24V20.0H8.0V24ZM8.0 24V4.0H24.0V24Z"/>'
                                                   '<path class="ln-spark" data-shape="spark" '
                                                   'd="M0.0 20.0H8.0M8.0 20.0V4.0M8.0 4.0H24.0"/>')}),
        ("a string", {"start": "go", "from": 1500, "changes": [{"t": 3000, "value": "a<b"}, {"t": 3400, "value": "go"}]}, 400,
         3200, {"kind": "enum", "html": svg.format(400, seg.format(0, "", "go", "0.5", "239.0")
                                                   + label.format("", "4.0", "go")
                                                   + seg.format(1, " on", "a&lt;b", "240.5", "63.0")
                                                   + label.format(" on", "244.0", "a&lt;b")
                                                   + seg.format(0, "", "go", "304.5", "15.0"))}),
        ("an object", {"start": {"x": 1}, "from": 1500, "changes": [{"t": 2000, "value": {"x": 2}}, {"t": 3000, "value": {"x": 3}}]},
         40, 2500, {"kind": "object", "html": svg.format(40, '<line class="ln-base" x1="0" x2="32.0" y1="12" y2="12"/>'
                                                         + tick.format(" on", x="8.0") + tick.format("", x="24.0"))}),
    ]
    return cases + [{"name": f"keyStrip: {what}", "call": "KleinLanes.keyStrip",
                     "args": [lane, 1500, 4000, width, 3500, t], "expect": want}
                    for what, lane, width, t, want in strips]


class TimelineModelTest(unittest.TestCase):
    def test_reference_rules_bite(self):
        """The written-out references say what the docstring claims."""
        self.assertEqual(marks([{"t0": 0, "t1": 4, "status": 0}, {"t0": 4, "t1": 4, "status": 2}]),
                         {"bars": [], "marks": [{"t": 4, "status": 2}], "failures": [],
                          "changes": [4]})
        top = sections(TREE, set(), "")
        self.assertEqual([i["name"] for i in top["items"]],
                         ["Script", "Fallback", "Inverter", "IsDoorClosed", "DoorClosed",
                          "PassThroughDoor"])
        door = top["items"][4]
        self.assertEqual([i["name"] for i in door["items"]], ["tryOpen", "OpenDoor", "Unlock"])
        self.assertEqual((door["tint"], door["items"][2]["tint"]), (1, 2))
        self.assertEqual(sections(TREE, {"f"}, "")["items"][4]["items"], [])
        keyed = sections(TREE, set(), "", KEYS)
        self.assertEqual([i.get("key", i.get("name")) for i in keyed["items"][:3]],
                         ["door", "goal", "Script"])
        unlock = keyed["items"][6]["items"][2]
        self.assertEqual([i.get("key") for i in unlock["items"]], ["tries", None, None])
        self.assertTrue(sections(TREE, set(), "tries", KEYS)["items"][0]["context"])
        self.assertEqual(sections(TREE, {"i"}, "", KEYS)["items"][6]["items"][2]["items"], [])
        pick = sections(TREE, set(), "pick")
        self.assertTrue(pick["context"] and pick["items"][0]["context"])
        self.assertIsNone(sections(TREE, set(), "zzz"))
        # A pill is one row where its nodes were; a folded row over one
        # says the shown tree's count (OpenDoor's pill once: 4, not 5).
        hid = sections(TREE, set(), "", hidden={"b"})["items"][0]
        self.assertEqual((hid["pill"], hid["hidden"], hid["names"], hid["inner"]), (True, 1, ["Script"], [2]))
        door = sections(TREE, {"g"}, "", hidden={"h"})["items"][4]
        self.assertEqual((door["items"][0]["hidden"], door["items"][0]["inner"]), (4, [8, 9, 10]))
        two = sections(TREE, set(), "", hidden={"d", "f"})["items"]
        self.assertEqual([(i.get("name"), i.get("names"), i["hidden"]) for i in two],
                         [("Script", None, 0), ("Fallback", None, 0),
                          (None, ["Inverter", "DoorClosed"], 8), ("PassThroughDoor", None, 0)])
        self.assertNotIn("pill", str(sections(TREE, set(), "door", hidden={"b"})))

    @mock.patch.object(recording, "CHUNK_SIZE", 8)
    def test_helpers_equal_the_python_references(self):
        data, rec = vectors()
        self.assertGreater(rec.segments[0].start_seq, 0, "a chunk was evicted")
        # The windows hold each kind of band, the start edge and none, bars
        # and none, and too many records.
        got = [c["expect"] for c in data["cases"] if c["name"].startswith("timelineWindow")]
        self.assertEqual({b["title"] for w in got for b in w["bands"]},
                         {"Earlier run of MainTree", "The robot ran another tree: MainTree",
                          "The robot ran another tree: PatrolTree", "Not recorded (outage)"})
        self.assertEqual({w["edge"] for w in got}, {None, rec.t_min})
        self.assertEqual({bool(w["per"]) for w in got}, {True, False})
        self.assertGreater(len({r["seg"] for w in got for r in w["runs"]}), 1, "runs in two segments")
        self.assertEqual({w["tooMany"] for w in got}, {True, False})
        lanes = [c["expect"] for c in data["cases"] if ": keyLane " in c["name"]]
        self.assertTrue({True, False} == {bool(lane["changes"]) for lane in lanes}
                        and any(lane["start"] is None for lane in lanes)
                        and any(c["value"] is None for lane in lanes for c in lane["changes"]))
        assert_vectors_pass(self, data)

    def test_lane_shapes_by_hand(self):
        assert_vectors_pass(self, lane_shape_vectors())

    @mock.patch.object(recording, "CHUNK_SIZE", 8)
    def test_run_numbers_count_the_evicted_runs(self):
        data, rec, history = run_vectors()
        first = rec.segments[0]
        self.assertGreater(first.start_seq, 0, "a chunk was evicted")
        kept = next(first.iter_records(first.start_seq, first.start_seq + 1))[1]
        self.assertGreater(run_number(history[first.id], first.layout.tree["uid"], kept - 1), 0,
                           "runs were evicted before the oldest kept record")
        restart = rec.segments[1]
        self.assertIs(restart.layout, first.layout, "a same-tree restart")
        start = next(restart.iter_records(restart.start_seq, restart.start_seq + 1))[1]
        self.assertGreater(run_number(history[restart.id], first.layout.tree["uid"], start - 1), 0,
                           "the restart goes on counting the runs before it")
        assert_vectors_pass(self, data)


if __name__ == "__main__":
    unittest.main()
