"""klein's recording read from the outside: the gateway's ``GET /debug/state``
dump, and the dashboard's wording, both written out here from their rules.

``Model(dump)`` re-derives from the dump alone what each segment holds at any
seq or time, the blackboard at a time, a node's intervals, the tree runs,
and (given each segment's layout) the Log's rows. The UI tests compare the browser with it,
the integration tests a saved file. Like the rest of the harness it imports
nothing from klein.
"""
import json
import math
import time
from decimal import ROUND_HALF_UP, Decimal

STATUS = ["IDLE", "RUNNING", "SUCCESS", "FAILURE", "SKIPPED"]
IDLE_TRANSITION = 10

# The blackboard panel's change marks (µs): fresh within one 2 Hz sample,
# streaming at BB_STREAMING changes within BB_RECENT.
BB_SAMPLE = 500_000
BB_RECENT = 3_000_000
BB_STREAMING = 4


def apply(state, uid, status):
    """One recorded transition on a STATUS-encoded state, as klein replays its
    records: IDLE after a live status X is ``10 + X``, and an IDLE on a node
    that is already idle (0 or ``10 + X``: an arm's overlap, replayed)
    changes nothing."""
    if status:
        state[uid] = status
    elif 0 < state[uid] < IDLE_TRANSITION:
        state[uid] += IDLE_TRANSITION


def decode(value):
    """A STATUS byte as ``{"status", "from"}``: ``10 + X`` is IDLE, was X."""
    if value >= IDLE_TRANSITION:
        return {"status": "IDLE", "from": STATUS[value - IDLE_TRANSITION]}
    return {"status": STATUS[value], "from": None}


def card_label(value):
    """What a card's status cap says for a STATUS byte: "Running", or "was
    Success" (an IDLE node that was SUCCESS)."""
    word = lambda status: status.capitalize()          # noqa: E731
    return (f"was {word(STATUS[value - IDLE_TRANSITION])}" if value >= IDLE_TRANSITION
            else word(STATUS[value]))


def names(tree):
    """uid -> (name, subtree) for an unrolled layout: a node belongs to the
    nearest subtree root above it (itself included), else the main tree."""
    out = {}

    def walk(node, subtree):
        if node.get("is_subtree_root"):
            subtree = node["name"]
        out[node["uid"]] = (node.get("name", ""), subtree)
        for child in node["children"]:
            walk(child, subtree)
    walk(tree, tree.get("root_tree_id", ""))
    return out


# --------------------------------------------------------------------------- #
# The search field's filter (search.js), written out from its rules
# --------------------------------------------------------------------------- #
_SEPARATORS = set(" \t_-:/{}=.>")


def _bonus(text, j):
    if j == 0:
        return 0.9
    p, c = text[j - 1], text[j]
    if p in _SEPARATORS:
        return 0.8
    return 0.7 if p == p.lower() and c != c.lower() else 0


def fuzzy_score(query, text):
    """The best score of ``query`` as a subsequence of ``text`` (fzy's model:
    bonuses at word starts, separators and humps, 1.0 for each consecutive
    match, -0.02 a gap, -0.005 a character before the first match), or
    ``None`` when it is no match: not a subsequence, or below 0.3 per
    character. Smart case: an upper-case letter in the query matches case."""
    n, m = len(query), len(text)
    if not n or n > m:
        return None
    s = text if query != query.lower() else text.lower()
    if s == query:
        return 2.0 * n
    best = ends = [None] * m    # q[:i] matched within s[:j+1]; q[i-1] matched at s[j]
    for i in range(n):
        new_best, new_ends, run = [None] * m, [None] * m, None
        for j in range(i, m):
            if s[j] == query[i]:
                new_ends[j] = _match_score(i, j, text, best, ends)
            options = [x for x in (new_ends[j], None if run is None else run - 0.02) if x is not None]
            run = new_best[j] = max(options) if options else None
        best, ends = new_best, new_ends
    score = best[m - 1]
    return score if score is not None and score >= 0.3 * n else None


def _match_score(i, j, text, best, ends):
    if i == 0:
        return j * -0.005 + _bonus(text, j)
    options = [x for x in (best[j - 1] is not None and best[j - 1] + _bonus(text, j),
                           ends[j - 1] is not None and ends[j - 1] + 1.0) if x is not False]
    return max(options) if options else None


def name_filter(query):
    """The Timeline view's filter: ``(name, subtree) -> kept`` when every
    word of ``query`` (``is:`` words aside) matches the name, or every one
    the subtree name; ``None`` with no word (nothing filtered)."""
    terms = [w for w in query.split() if not w.lower().startswith("is:")]
    if not terms:
        return None
    return lambda name, subtree: any(all(fuzzy_score(t, text) is not None for t in terms)
                                     for text in (name, subtree))


# --------------------------------------------------------------------------- #
# The dashboard's wording
# --------------------------------------------------------------------------- #
def fmt_time(t):
    """The Log's time column: local time of day to the µs (a narrow space
    between the ms and the µs digits)."""
    us = f"{t % 1_000_000:06d}"
    return time.strftime("%H:%M:%S", time.localtime(t // 1_000_000)) + f".{us[:3]}\u202f{us[3:]}"


def _to_fixed(x, digits):
    """JS ``x.toFixed(digits)`` for x >= 0: the exact double, ties rounded up
    (Python's format rounds ties to even: 1.25 -> "1.2" where JS says "1.3")."""
    return str(Decimal(x).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP))


def fmt_delta(us):
    """The Log's Δ column."""
    if us < 1e3:
        return f"{us} µs"
    if us < 1e4:
        return f"{_to_fixed(us / 1e3, 1)} ms"
    if us < 1e6:
        return f"{math.floor(us / 1e3 + 0.5)} ms"      # JS Math.round: ties up
    if us < 6e7:
        return f"{_to_fixed(us / 1e6, 2 if us < 1e7 else 1)} s"
    return f"{_to_fixed(us / 6e7, 1)} min"


def _tenths(tenths):
    """Tenths of a second as m:ss.t, from an hour h:mm:ss.t."""
    h, rest = divmod(tenths, 36_000)
    m, rest = divmod(rest, 600)
    s, t = divmod(rest, 10)
    return (f"{h}:{m:02d}" if h else f"{m}") + f":{s:02d}.{t}"


def fmt_rel(dt):
    """The bar's clock ``dt`` µs (≤ 0) from now (docs/ui-rules.md §7.1):
    "now" within half a tenth, one decimal below a minute, then m:ss.t."""
    tenths = math.floor(max(0, -dt) / 1e5 + 0.5)        # JS Math.round: ties up
    if tenths == 0:
        return "now"
    return "\u2212" + (f"{tenths // 10}.{tenths % 10} s" if tenths < 600 else _tenths(tenths))


def fmt_range(a, b):
    """A strip's tooltip stretch [a, b] µs (≤ 0) from now: tenths, the unit
    once at the end, under a minute; else each end as the clock writes it."""
    ta, tb = (math.floor(max(0, -t) / 1e5 + 0.5) for t in (a, b))
    if ta < 600:
        plain = lambda n: ("\u2212" if n else "") + f"{n // 10}.{n % 10}"     # noqa: E731
        return f"{plain(ta)} – {plain(tb)} s"
    return f"{fmt_rel(a)} – {fmt_rel(b)}"


def transitions(n):
    """A count of transitions in words: "1 transition", "49 transitions"."""
    return f"{n} transition{'' if n == 1 else 's'}"


def fmt_abs(t):
    """Absolute wall time, local, to a tenth, then the date (§7.2): the
    bar's clock's tooltip."""
    s = time.localtime(t // 1_000_000)
    return (time.strftime("%H:%M:%S", s) + f".{t % 1_000_000 // 100_000} · "
            + time.strftime("%Y-%m-%d", s))


def fmt_file(us):
    """An opened file's position from its start, or its length (§7.3)."""
    return _tenths(math.floor(max(0, us) / 1e5 + 0.5))


def fmt_hms(us):
    """A length in full, whole seconds: m:ss, from an hour h:mm:ss."""
    h, rest = divmod(int(max(0, us) // 1_000_000), 3600)
    m, s = divmod(rest, 60)
    return (f"{h}:{m:02d}" if h else f"{m}") + f":{s:02d}"


def fmt_span(us):
    """A kept span, as the size-limit and dropped-history notes word it: whole
    seconds under a minute, then minutes, then hours and minutes."""
    seconds = us / 1e6
    if seconds < 60:
        return f"{int(seconds)} s"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")


def _leaves(tree):
    """The uids of a layout tree's nodes without children."""
    if not tree["children"]:
        return {tree["uid"]}
    return set().union(*map(_leaves, tree["children"]))


# --------------------------------------------------------------------------- #
# The debug dump
# --------------------------------------------------------------------------- #
class Model:
    """A ``/debug/state`` dump, segment by segment. ``segments`` maps each id
    to ``(segment, its records)``: the dump lists every segment's kept records
    in segment order, ``head_seq - start_seq`` of them each. ``layouts``
    (``{str(id): layout}``) names each segment's nodes, for ``rows``."""

    def __init__(self, dump, layouts=None):
        self.state = dump
        self.segments = {}
        self.names = {}             # id -> {uid: (name, subtree)}, with layouts
        self.layouts = {}           # id -> its layout tree, with layouts
        at = 0
        for s in dump["segments"]:
            n = s["head_seq"] - s["start_seq"]
            self.segments[s["id"]] = (s, [tuple(r) for r in dump["records"][at:at + n]])
            at += n
            if layouts is not None and str(s["id"]) in layouts:
                self.layouts[s["id"]] = layouts[str(s["id"])]
                self.names[s["id"]] = names(self.layouts[s["id"]])

    def head_time(self):
        """The newest moment live shows: the head, or the newest sample of the
        newest segment's blackboard (its start, a board first seen or a
        change), whichever is later. The overview and the Timeline end there."""
        newest = max(self.segments)
        e = next((b for b in self.state["blackboard"] if b["seg"] == newest), None)
        times = [self.state["head"]]
        if e and e["t_start"] is not None:
            times += [e["t_start"], *e["boards"].values(), *(c[0] for c in e["changes"])]
        return max(times)

    def records(self, seg):
        return self.segments[seg][1]

    def record(self, seg, seq):
        s, records = self.segments[seg]
        return records[seq - s["start_seq"]]

    def state_at_seq(self, seg, seq):
        """``Segment.state_at_seq``: the start state with the records before seq applied."""
        s, records = self.segments[seg]
        state = bytearray(s["start_state"])
        for _ts, uid, status in records[:seq - s["start_seq"]]:
            apply(state, uid, status)
        return state

    def seq_at(self, t):
        """``(seg, seq)`` at time t: the latest segment begun by then, with
        every record up to t applied."""
        seg = max(s["id"] for s in self.state["segments"] if s["t_begin"] <= t)
        s, records = self.segments[seg]
        return seg, s["start_seq"] + sum(1 for r in records if r[0] <= t)

    def labels(self, seg, seq, uids):
        """The cards' labels for ``uids`` at (seg, seq)."""
        state = self.state_at_seq(seg, seq)
        return {uid: card_label(state[uid]) for uid in uids}

    def decoded(self, seg, seq, uids):
        """``{uid: {"status", "from"}}`` for ``uids`` (ints or their strings) at (seg, seq)."""
        state = self.state_at_seq(seg, seq)
        return {uid: decode(state[int(uid)]) for uid in uids}

    def rows(self, needle=""):
        """((seg, seq), [time, Δ, subtree, node, from, to], t, uid) of each Log
        row the search field's filter keeps for ``needle`` (``name_filter``:
        its node or subtree name matches); Δ is to the row above as listed,
        or "new tree" / "resumed" at a segment's first."""
        keep = name_filter(needle)
        out, prev = [], None
        for seg, (s, records) in self.segments.items():
            table = self.names[seg]
            st = bytearray(s["start_state"])
            for seq, (ts, uid, status) in enumerate(records, s["start_seq"]):
                before = decode(st[uid])["status"]
                apply(st, uid, status)
                name, sub = table[uid]
                if keep and not keep(name, sub):
                    continue
                if prev is None:
                    delta = ""
                elif prev[0]["id"] != s["id"]:
                    delta = "new tree" if prev[0]["layout_id"] != s["layout_id"] else "resumed"
                else:
                    delta = fmt_delta(ts - prev[1])
                out.append(((s["id"], seq), [fmt_time(ts), delta, sub, name, before, STATUS[status]],
                            ts, uid))
                prev = (s, ts)
        return out

    def bb_at(self, seg, t):
        """``BlackboardTrack.at``: ``None`` before the segment's first sample,
        else every board seen by t with each key's latest value."""
        e = next(b for b in self.state["blackboard"] if b["seg"] == seg)
        if e["t_start"] is None or t < e["t_start"]:
            return None
        out = {b: {} for b, seen in e["boards"].items() if seen <= t}
        last = {}
        for ts, board, key, text in e["changes"]:
            if ts <= t:
                last[(board, key)] = text
        for (board, key), text in last.items():
            if text is not None:
                out[board][key] = json.loads(text)
        return out

    def bb_change(self, seg, board, key, t):
        """``bbChange``: ``(t_change, recent)`` of one key as of t. A change
        is a kept change after the blackboard's start (the first sample, and
        the base eviction keeps, are where the history begins); ``t_change``
        is the last at or before t, else None. ``recent`` counts the changes
        in (t - 3 s, t]."""
        e = next(b for b in self.state["blackboard"] if b["seg"] == seg)
        mine = [ts for ts, b, k, _text in e["changes"] if (b, k) == (board, key) and ts <= t]
        if not mine or e["t_start"] is None or mine[-1] <= e["t_start"]:
            return None, 0
        recent = sum(1 for ts in mine if ts > max(t - BB_RECENT, e["t_start"]))
        return mine[-1], recent

    def key_change(self, seg, board, key, t, direction):
        """``keyChange``: the time of one key's last change before t
        (``direction`` < 0) or its first after t (> 0), by ``bb_change``;
        None with no change that way."""
        if direction < 0:
            return self.bb_change(seg, board, key, t - 1)[0]
        e = next(b for b in self.state["blackboard"] if b["seg"] == seg)
        later = sorted({ts for ts, b, k, _text in e["changes"] if (b, k) == (board, key) and ts > t})
        return next((ts for ts in later if self.bb_change(seg, board, key, ts)[0] == ts), None)

    def bb_fresh(self, seg, t):
        """The ``(board, key)``s the panel marks at t: changed within one
        sample (0.5 s) and not streaming (4+ changes in 3 s). A key unset
        at t has no row to mark."""
        shown = self.bb_at(seg, t) or {}
        out = set()
        for board, key in {(b, k) for b, keys in shown.items() for k in keys}:
            t_change, recent = self.bb_change(seg, board, key, t)
            if t_change is not None and t - t_change < BB_SAMPLE and recent < BB_STREAMING:
                out.add((board, key))
        return out

    def count_in(self, a, b):
        """The kept records of every segment with ``a < ts <= b`` (``countIn``
        gives this for each two neighbouring edges)."""
        return sum(1 for _s, records in self.segments.values() for r in records if a < r[0] <= b)

    def busiest_column(self, d):
        """``busiestColumn``: the most kept records in one column
        ``(k·d, (k + 1)·d]`` of the grid."""
        cols = {-(-r[0] // d) for _s, records in self.segments.values() for r in records}
        return max(self.count_in((c - 1) * d, c * d) for c in cols)

    def runs(self):
        """``treeRuns``: the segment ids, grouped where the tree changes."""
        out = []
        for s, _records in self.segments.values():
            if out and self.segments[out[-1][-1]][0]["layout_id"] == s["layout_id"]:
                out[-1].append(s["id"])
            else:
                out.append([s["id"]])
        return out

    def changes(self, seg, uid):
        """The cursor seqs just past each kept record of ``seg`` that changed
        ``uid``'s state, oldest first: where ``[`` and ``]`` stop."""
        s, records = self.segments[seg]
        state = bytearray(s["start_state"])
        out = []
        for i, (_ts, u, status) in enumerate(records):
            before = state[u]
            apply(state, u, status)
            if u == uid and state[u] != before:
                out.append(s["start_seq"] + i + 1)
        return out

    def intervals(self, seg, uid, t0, t1):
        """``[(start, end, byte)]`` of uid over [t0, t1], each run of one
        state, from the segment's kept records."""
        s, records = self.segments[seg]
        state = bytearray(s["start_state"])
        i = 0
        while i < len(records) and records[i][0] <= t0:
            apply(state, records[i][1], records[i][2])
            i += 1
        out, start, value = [], t0, state[uid]
        for ts, u, status in records[i:]:
            if ts > t1:
                break
            apply(state, u, status)
            if u == uid and state[uid] != value:
                out.append((start, ts, value))
                start, value = ts, state[uid]
        out.append((start, t1, value))
        return out

    def failures(self):
        """``failures``: ``(seg, seq, t, uid)`` per kept record of a
        segment's root node going to FAILURE, oldest first; seq is the cursor
        just past it. uid is the node to pin: of the root's run (the records
        after the root's previous record, up to and including its
        FAILURE), the last node without children that went to FAILURE, else
        the first node that did (a decorator failing on its own). Over the
        segments ``layouts`` names."""
        out = []
        for seg, (s, records) in self.segments.items():
            tree = self.layouts.get(seg)
            if tree is None:
                continue
            leaves = _leaves(tree)
            leaf = first = None
            for seq, (ts, uid, status) in enumerate(records, s["start_seq"] + 1):
                if status == 3:
                    leaf = uid if uid in leaves else leaf
                    first = uid if first is None else first
                if uid == tree["uid"]:
                    if status == 3:
                        out.append((seg, seq, ts, leaf if leaf is not None else first))
                    leaf = first = None
        return out

    def ran_in(self, seg, t0, t1):
        """``ranIn``: the uids not IDLE at some point of [t0, t1] in ``seg``:
        in its state at t0 (its kept start's, for a t0 before it), or set
        to a status other than IDLE by a kept record in (t0, t1]. None
        before the segment begins."""
        s, records = self.segments[seg]
        if t1 < s["t_begin"]:
            return set()
        state = bytearray(s["start_state"])
        i = 0
        while i < len(records) and records[i][0] <= t0:
            apply(state, records[i][1], records[i][2])
            i += 1
        out = {uid for uid, value in enumerate(state) if 0 < value < IDLE_TRANSITION}
        out.update(uid for ts, uid, status in records[i:] if ts <= t1 and status)
        return out
