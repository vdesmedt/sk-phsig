# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Running the app

```bash
pip install -r requirements.txt
python app.py
# UI at http://localhost:5001
```

Flask serves static files from `static/` directly from disk — no restart needed for frontend changes. Restart `app.py` for any backend change.

## Architecture

Three-layer design: browser SPA → Flask REST API → SICP TCP sockets.

**`sicp.py`** — all Philips SICP protocol logic. The `SETTINGS` dict is the single source of truth for every image-quality parameter (label, command bytes, value range, UI type). Adding a new setting means adding one entry here; the API and UI pick it up automatically.

**`app.py`** — Flask server. Owns file I/O (`data.json`), REST routes, and mirror-mode threading. The mirror worker runs in a daemon thread; log lines are pushed to the browser via a Server-Sent Events stream (`/api/mirror/stream`).

**`static/index.html`** — single-file SPA (HTML + CSS + JS, no build step, no framework). All UI state lives in module-level JS variables (`groups`, `presets`, `schema`, `chipIps`, etc.). The `schema` object is fetched from `/api/settings-schema` at startup and drives the settings editor and display everywhere.

**`data.json`** — auto-created on first run; contains `groups` (name + IP list) and `presets` (name + creation timestamp + settings values). This file is the only thing that needs to be copied to move configuration between machines.

## SICP protocol notes

- TCP port 5000, timeout 3 s per command.
- Packet: `[LEN][0x00][GROUP][CMD][VALUE?]` — LEN includes itself.
- GET = packet without VALUE byte; response byte `[5]` is the current value.
- SET = packet with VALUE byte; response byte `[4]` must be `0x00` for success.
- Command bytes in `sicp.py` are for Philips D/B-Line displays and **must be verified against the SICP documentation for the actual model series**.
