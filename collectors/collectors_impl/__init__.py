"""Pure transform logic for each collector.

Every module here exposes:

- ``GRAPH_URL`` / ``build_request`` — where the data comes from.
- ``TABLE_STREAM`` — the DCR stream name to write to (``Custom-<Table>_CL``).
- ``transform(raw_items, now=...) -> list[dict]`` — a pure function mapping
  raw Graph JSON items to Log Analytics row dicts. No I/O, no SDK calls, so
  these are trivially unit testable with canned fixtures.

The Azure Function entry points in ``function_app.py`` are thin: acquire a
token, page through Graph, call ``transform``, dedup/watermark, write.
"""
