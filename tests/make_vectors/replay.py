"""The replay vectors: the store, the cursor, the history and the window on one
recording (``scenarios.build``), streamed live and as a backfill.
"""
import json
from unittest import mock

from klein import recording
from tests.make_vectors.history import (_barista_failure_cases, _count_cases, _failure_and_ran_cases, _failure_scenario,
                                        _growing_cases, _node_change_cases, _tree_run_cases, _visited_scenario)
from tests.make_vectors.scenarios import CHUNK_SIZE, STATIC, build, build_named
from tests.make_vectors.store import _clock_cases, _cursor_cases, _store_cases
from tests.make_vectors.window import (_file_window_cases, _span_cases, _strip_cases, _swap_window_cases,
                                       _window_cases)


def vectors():
    with mock.patch.object(recording, "CHUNK_SIZE", CHUNK_SIZE):
        rec, live, late = build()
        cases = (_store_cases("live", live, rec) + _store_cases("late", late, rec)
                 + _clock_cases() + _cursor_cases("live", rec) + _cursor_cases("late", rec)
                 + _tree_run_cases("live", rec) + _tree_run_cases("late", rec)
                 + _visited_scenario() + _node_change_cases()
                 + _failure_and_ran_cases("named", build_named()[0]) + _failure_scenario()
                 + _barista_failure_cases()
                 + _count_cases("live", rec) + _count_cases("late", rec)
                 + _window_cases("live", rec) + _growing_cases() + _file_window_cases() + _swap_window_cases()
                 + _span_cases() + _strip_cases())
    return {"modules": {"KleinRecording": str(STATIC / "recording.js"),
                        "KleinCursor": str(STATIC / "cursor.js"),
                        "KleinWindow": str(STATIC / "window.js")},
            "cases": cases}


def render():
    return json.dumps(vectors(), separators=(",", ":"), sort_keys=True) + "\n"
