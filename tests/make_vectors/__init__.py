"""The browser model's vectors, built from the Python model at test time.

A seeded Python ``Recording`` is streamed through ``klein.streaming``, and the
vectors feed the frames into a ``KleinRecording.createStore()`` under gjs
(``tests/js/run.js``) and expect, for each call, what the Python model, the
reference ``Model`` or a table written out by hand answers. One module per area
of the dashboard's DOM-free modules, each with the ``*_vectors()`` that
``tests/unit/test_js_model.py`` runs:

- ``reference``: the browser-only logic written out from its rules, read
  from a debug dump (``Model``), with no import from klein.
- ``scenarios``: the recordings the others are built on (``build``,
  ``build_named``), read by the reference ``Model`` through ``debug_dump()``.
- ``store``: frames into a store (``store_cases``), ``recording.js`` and
  ``cursor.js`` against the Python model.
- ``window``: the Timeline's window and the long strip (``window.js``).
- ``history``: tree runs, a node's changes, failures and counts.
- ``replay``: ``vectors()``, the four above on one recording.
- ``blackboard``: ``bbChange``, ``keyChange`` and the rows' marks.
- ``frames``: what one render shows (``KleinView.frame``, ``panel``).
- ``stream``: a stream file written by ``klein.streaming.encode_stream``
  and read by ``replay.js``.
- ``views``: saved views (``focus.js``), name paths (``namepath.js``) and
  what of the views strip gives way (``view.js``), hand tables.
- ``rows``: the Log's rows (``view.js``) against the Python records.
- ``timeline``: the Timeline's helpers and lanes against references
  written out there.
- ``canvas``, ``inspector``, ``keys``, ``search``, ``words``: hand tables for
  ``view.js``, ``selection.js``, ``facts.js``, ``keys.js``, ``search.js``,
  ``format.js`` and ``words.js``.

The parts build on each other one way: ``scenarios``, then ``store``, then
``window``, then ``history``; the rest take from those. A leading underscore
is private to the package, not to a module.

    python -m tests.make_vectors FILE.json   # write the replay vectors out, e.g. to read a failure
"""
