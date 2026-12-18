"""Probes: read what klein actually did, from the outside.

* ``wire.WireTap`` sits between klein and a robot and decodes every Groot2 message.
* ``gateway.GatewayProbe`` runs klein's gateway as a subprocess and talks HTTP/WS to it.
* ``browser.BrowserProbe`` drives the dashboard in a real browser (Playwright),
  with the page-side JavaScript in ``page``.

None of them import klein's gateway code: a probe that shared klein's decoding
would agree with klein's bugs.
"""
