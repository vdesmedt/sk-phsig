import json
import os
import threading
import time
import uuid
from datetime import datetime

from flask import Flask, Response, jsonify, request, send_from_directory

import sicp

app = Flask(__name__, static_folder="static")

DATA_FILE = os.path.join(os.path.dirname(__file__), "data.json")
_file_lock = threading.Lock()


# ─── Storage ──────────────────────────────────────────────────────────────────

def _load() -> dict:
    if not os.path.exists(DATA_FILE):
        return {"groups": [], "presets": []}
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ─── Groups ───────────────────────────────────────────────────────────────────

@app.get("/api/groups")
def list_groups():
    with _file_lock:
        return jsonify(_load()["groups"])


@app.post("/api/groups")
def create_group():
    body = request.json
    group = {"id": str(uuid.uuid4()), "name": body["name"], "ips": body.get("ips", [])}
    with _file_lock:
        data = _load()
        data["groups"].append(group)
        _save(data)
    return jsonify(group), 201


@app.put("/api/groups/<gid>")
def update_group(gid):
    body = request.json
    with _file_lock:
        data = _load()
        for g in data["groups"]:
            if g["id"] == gid:
                g["name"] = body.get("name", g["name"])
                g["ips"] = body.get("ips", g["ips"])
                _save(data)
                return jsonify(g)
    return jsonify({"error": "not found"}), 404


@app.delete("/api/groups/<gid>")
def delete_group(gid):
    with _file_lock:
        data = _load()
        data["groups"] = [g for g in data["groups"] if g["id"] != gid]
        _save(data)
    return "", 204


# ─── Presets ──────────────────────────────────────────────────────────────────

@app.get("/api/presets")
def list_presets():
    with _file_lock:
        return jsonify(_load()["presets"])


@app.post("/api/presets")
def create_preset():
    body = request.json
    preset = {
        "id": str(uuid.uuid4()),
        "name": body["name"],
        "created": datetime.now().isoformat(timespec="seconds"),
        "settings": body.get("settings", {}),
    }
    with _file_lock:
        data = _load()
        data["presets"].append(preset)
        _save(data)
    return jsonify(preset), 201


@app.put("/api/presets/<pid>")
def update_preset(pid):
    body = request.json
    with _file_lock:
        data = _load()
        for p in data["presets"]:
            if p["id"] == pid:
                p["name"] = body.get("name", p["name"])
                if "settings" in body:
                    p["settings"] = body["settings"]
                _save(data)
                return jsonify(p)
    return jsonify({"error": "not found"}), 404


@app.delete("/api/presets/<pid>")
def delete_preset(pid):
    with _file_lock:
        data = _load()
        data["presets"] = [p for p in data["presets"] if p["id"] != pid]
        _save(data)
    return "", 204


# ─── SICP actions ─────────────────────────────────────────────────────────────

@app.get("/api/settings-schema")
def settings_schema():
    return jsonify(sicp.SETTINGS)


@app.post("/api/read")
def read_monitor():
    ip = (request.json or {}).get("ip", "").strip()
    if not ip:
        return jsonify({"error": "ip required"}), 400
    try:
        values = sicp.read_all(ip)
        return jsonify({"ip": ip, "values": values})
    except Exception as e:
        return jsonify({"error": str(e)}), 502


@app.post("/api/apply")
def apply_preset():
    body = request.json or {}
    with _file_lock:
        data = _load()
    preset = next((p for p in data["presets"] if p["id"] == body.get("preset_id")), None)
    group = next((g for g in data["groups"] if g["id"] == body.get("group_id")), None)
    if not preset:
        return jsonify({"error": "preset not found"}), 404
    if not group:
        return jsonify({"error": "group not found"}), 404

    results = {}
    for ip in group["ips"]:
        try:
            details = sicp.apply_all(ip, preset["settings"])
            ok = all(v == "ok" for v in details.values())
            results[ip] = {"status": "ok" if ok else "partial", "details": details}
        except Exception as e:
            results[ip] = {"status": "error", "error": str(e)}
    return jsonify(results)


# ─── Mirror mode ──────────────────────────────────────────────────────────────

_mirror: dict = {
    "active": False,
    "source_ip": None,
    "group_id": None,
    "interval": 5,
    "thread": None,
    "log": [],
    "log_lock": threading.Lock(),
}


def _log(msg: str) -> None:
    with _mirror["log_lock"]:
        _mirror["log"].append(msg)
        if len(_mirror["log"]) > 1000:
            _mirror["log"] = _mirror["log"][-1000:]


def _mirror_worker() -> None:
    while _mirror["active"]:
        ts = datetime.now().strftime("%H:%M:%S")
        try:
            values = sicp.read_all(_mirror["source_ip"])
            errors = values.pop("_errors", {})
            _log(f"[{ts}] Read {len(values)} settings from {_mirror['source_ip']}"
                 + (f" ({len(errors)} read errors)" if errors else ""))

            with _file_lock:
                data = _load()
            group = next((g for g in data["groups"] if g["id"] == _mirror["group_id"]), None)

            if group:
                for ip in group["ips"]:
                    try:
                        res = sicp.apply_all(ip, values)
                        bad = [k for k, v in res.items() if v != "ok"]
                        if bad:
                            _log(f"[{ts}] ~ {ip}: applied with errors on {bad}")
                        else:
                            _log(f"[{ts}] ✓ {ip}: all settings applied")
                    except Exception as e:
                        _log(f"[{ts}] ✗ {ip}: {e}")
        except Exception as e:
            _log(f"[{ts}] ERROR reading source {_mirror['source_ip']}: {e}")

        # Interruptible sleep
        deadline = time.monotonic() + _mirror["interval"]
        while _mirror["active"] and time.monotonic() < deadline:
            time.sleep(0.1)


@app.post("/api/mirror/start")
def mirror_start():
    if _mirror["active"]:
        return jsonify({"error": "mirror already running"}), 409
    body = request.json or {}
    _mirror["source_ip"] = body.get("source_ip", "").strip()
    _mirror["group_id"] = body.get("group_id")
    _mirror["interval"] = max(1, int(body.get("interval", 5)))
    _mirror["active"] = True
    _mirror["log"] = []
    t = threading.Thread(target=_mirror_worker, daemon=True, name="mirror")
    _mirror["thread"] = t
    t.start()
    return jsonify({"status": "started"})


@app.post("/api/mirror/stop")
def mirror_stop():
    _mirror["active"] = False
    return jsonify({"status": "stopped"})


@app.get("/api/mirror/status")
def mirror_status():
    return jsonify({
        "active": _mirror["active"],
        "source_ip": _mirror["source_ip"],
        "group_id": _mirror["group_id"],
        "interval": _mirror["interval"],
    })


@app.get("/api/mirror/stream")
def mirror_stream():
    """Server-Sent Events stream of mirror log lines."""
    def generate():
        cursor = 0
        while True:
            with _mirror["log_lock"]:
                log = _mirror["log"]
                new_lines = log[cursor:]
                cursor = len(log)
            for line in new_lines:
                yield f"data: {json.dumps(line)}\n\n"
            if not _mirror["active"] and cursor >= len(_mirror["log"]):
                yield "data: __DONE__\n\n"
                return
            time.sleep(0.4)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── Static ───────────────────────────────────────────────────────────────────

@app.get("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    print("PhSig starting on http://localhost:5001")
    app.run(host="0.0.0.0", port=5001, debug=False, threaded=True)
