"""``python -m tests.make_vectors FILE.json``: write the replay vectors out."""
import sys
from pathlib import Path

from tests.make_vectors.replay import render, vectors

Path(sys.argv[1]).write_text(render())
print(f"wrote {sys.argv[1]} ({len(vectors()['cases'])} cases)")
