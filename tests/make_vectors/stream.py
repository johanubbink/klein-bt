"""A stream file (``replay.js``): what ``klein.streaming.encode_stream``
writes, read back by ``parse``, and the frames ``due`` at a time.
"""
import base64
import json

from klein.streaming import encode_stream
from tests.make_vectors.scenarios import STATIC

# (seconds since the dashboard connected, frame): text and binary, two at
# one time, a text whose UTF-8 is longer than its characters, an empty
# binary frame and every byte value.
_FRAMES = [
    (0.0, json.dumps({"type": "rec", "name": "tcp://café:1667 — ☕", "session": "demo"},
                     ensure_ascii=False)),
    (0.0, bytes(range(256))),
    (0.1004, json.dumps({"type": "head", "seg": 1, "t": 1_767_261_600_100_400})),
    (0.25, b""),
    (0.25, json.dumps({"type": "bb", "changes": [["Main", "note", "é"]]}, ensure_ascii=False)),
    (70.0, b"\x02\x00\xff"),
]


_REC = {"type": "rec", "session": "demo"}
_LAPPED = [("the first lap's rec as it is", _REC, 0, _REC),
           ("a later lap's rec in a session of its own", _REC, 2, {**_REC, "session": "demo:2"}),
           ("any other frame as it is", {"type": "head", "seg": 1}, 2, {"type": "head", "seg": 1})]


def stream_vectors():
    """``parse`` gives back every frame ``encode_stream`` was handed, in
    order, its time to the ms; ``due`` is the index past the last frame
    whose time has come, a frame at exactly that time included; ``lapped``
    gives a later lap's ``rec`` frame a session of its own."""
    parsed = [{"t": round(seconds * 1000),
               "data": json.loads(frame) if isinstance(frame, str) else {"$bytes": list(frame)}}
              for seconds, frame in _FRAMES]
    stream = {"$base64": base64.b64encode(encode_stream(_FRAMES)).decode()}
    due = [("before any", 0, -1, 0), ("the two at 0", 0, 0, 2), ("just before the next", 0, 99, 2),
           ("the next, at its ms", 2, 100, 3), ("two more at one time", 3, 250, 5),
           ("none new", 5, 69_999, 5), ("the last", 5, 70_000, 6), ("past the end", 6, 1e9, 6),
           ("a slow timer: all at once", 0, 1e9, 6)]
    return {"modules": {"KleinReplay": str(STATIC / "replay.js")}, "cases": [
        {"name": "parse: the frames as written", "call": "KleinReplay.parse", "args": [stream],
         "expect": parsed, "save": "frames"},
        {"name": "parse: an empty stream", "call": "KleinReplay.parse",
         "args": [{"$base64": base64.b64encode(encode_stream([])).decode()}], "expect": []},
        *({"name": f"due: {what}", "call": "KleinReplay.due",
           "args": [{"$ref": "frames"}, start, t], "expect": want}
          for what, start, t, want in due),
        *({"name": f"lapped: {what}", "call": "KleinReplay.lapped", "args": [frame, lap],
           "expect": want}
          for what, frame, lap, want in _LAPPED)]}
