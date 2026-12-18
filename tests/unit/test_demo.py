"""scripts/make_demo.py: the demo site it writes, built twice."""
import json
import re
import struct
import tempfile
import unittest
from pathlib import Path

from klein.streaming import STREAM_FRAME_FORMAT, STREAM_MAGIC
from tests.helpers import load_script

make_demo = load_script("make_demo")

SECONDS, WARM = 3.0, 2.0


def _files(directory):
    """The site's files by their path in it (``css/styles.css``)."""
    root = Path(directory)
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*") if f.is_file()}


def _frames(stream):
    """A stream file's ``[(ms, text frame parsed or bytes)]``."""
    frames, at = [], len(STREAM_MAGIC)
    while at < len(stream):
        ms, kind, length = struct.unpack_from(STREAM_FRAME_FORMAT, stream, at)
        at += struct.calcsize(STREAM_FRAME_FORMAT)
        payload = stream[at:at + length]
        frames.append((ms, payload if kind else json.loads(payload)))
        at += length
    return frames


class DemoSiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.sites = [Path(cls.tmp.name) / name for name in ("a", "b")]
        for site in cls.sites:
            make_demo.build(site, SECONDS, WARM)
        cls.site = _files(cls.sites[0])

    def test_two_builds_are_the_same_bytes(self):
        self.assertEqual(self.site, _files(self.sites[1]))

    def test_the_site_holds_every_file_its_page_and_modules_load(self):
        """The page's scripts and stylesheets, each module's imports and the
        stream the page names, all by a relative path: the site is served
        under a sub-path."""
        index = self.site["index.html"].decode()
        wanted = set(re.findall(r'<(?:script|link rel="stylesheet")[^>]* (?:src|href)="([^"]+)"',
                                index))
        wanted.add(re.search(r'<meta name="klein-stream" content="([^"]+)">', index).group(1))
        self.assertGreater(len(wanted), 5)
        for name, body in self.site.items():
            if name.endswith(".js") and not name.endswith(".min.js"):
                wanted |= {path.removeprefix("./")
                           for path in re.findall(r'\bfrom "([^"]+)";', body.decode())}
        self.assertEqual(wanted - set(self.site), set())

    def test_the_stream_is_a_backfill_then_the_session_as_it_went(self):
        """What the dashboard gets at once shows history (the warm-up's
        records and blackboard, the tree, the robot recording), and the rest
        comes at the gateway's pace until the length asked for, without the
        ``status`` frames (the bulk of the bytes)."""
        frames = _frames(self.site[make_demo.STREAM_NAME])
        at_once = [f for ms, f in frames if ms == 0]
        types = [f["type"] for f in at_once if isinstance(f, dict)]
        self.assertEqual((types[0], at_once[0]["session"]), ("rec", "demo"))
        for needed in ("segment", "bb", "head", "backfill_done", "layout", "blackboard", "robot"):
            self.assertIn(needed, types)
        self.assertTrue(any(isinstance(f, bytes) for f in at_once), "no records in the backfill")
        self.assertNotIn("status", {f["type"] for _ms, f in frames if isinstance(f, dict)})
        robot = next(f for f in at_once if isinstance(f, dict) and f["type"] == "robot")
        self.assertEqual((robot["connected"], robot["recording"]), (True, "on"))
        # Nothing on the page names a robot or address that isn't there.
        self.assertEqual((robot["detail"], robot["endpoint"]), (make_demo.DEMO_DETAIL, "demo"))
        self.assertIn("<title>klein demo</title>", self.site["index.html"].decode())
        times = [ms for ms, _f in frames]
        self.assertEqual(times, sorted(times))
        self.assertAlmostEqual(times[-1], SECONDS * 1000, delta=200)
        heads = [f["t"] for ms, f in frames if isinstance(f, dict) and f["type"] == "head"]
        # The recording's own clock runs with the stream's: a head per poll.
        self.assertAlmostEqual((heads[-1] - heads[0]) / 1000, times[-1], delta=200)
        self.assertGreater(len(heads), SECONDS * 8)


if __name__ == "__main__":
    unittest.main()
