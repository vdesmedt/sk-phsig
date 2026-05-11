"""
Philips SICP (Serial/IP Control Protocol) over TCP — port 5000.

Packet format (request):
  [LEN] [0x00] [CMD_GROUP] [CMD] [DATA...]
  LEN = total packet length including the LEN byte itself

Response format:
  [LEN] [0x00] [CMD_GROUP] [CMD] [STATUS] [DATA...]
  STATUS: 0x00 = success

GET: send packet without DATA bytes → monitor responds with current value in DATA[0]
SET: send packet with value as DATA[0] → monitor responds STATUS=0x00

NOTE: Verify the group/cmd bytes below against the SICP documentation for your
      specific Philips model series. Values here are for D/B-Line displays.
"""

import socket
from typing import Optional

SICP_PORT = 5000
TIMEOUT = 3.0

# ─── Command table ────────────────────────────────────────────────────────────
# Each entry: group byte, cmd byte, value range, UI type, optional option labels
SETTINGS: dict = {
    "backlight": {
        "label": "Backlight",
        "group": 0x18, "cmd": 0x24,
        "min": 0, "max": 100, "type": "range",
    },
    "brightness": {
        "label": "Brightness",
        "group": 0x18, "cmd": 0x13,
        "min": 0, "max": 100, "type": "range",
    },
    "contrast": {
        "label": "Contrast",
        "group": 0x18, "cmd": 0x12,
        "min": 0, "max": 100, "type": "range",
    },
    "sharpness": {
        "label": "Sharpness",
        "group": 0x18, "cmd": 0x44,
        "min": 0, "max": 100, "type": "range",
    },
    "color_temperature": {
        "label": "Color Temperature",
        "group": 0x18, "cmd": 0x17,
        "min": 0, "max": 6, "type": "select",
        "options": ["3000K", "4000K", "5000K", "6500K", "7500K", "9300K", "Native"],
    },
    "gamma": {
        "label": "Gamma",
        "group": 0x18, "cmd": 0x45,
        "min": 0, "max": 4, "type": "select",
        "options": ["Native", "2.2", "2.4", "S-Gamma", "D-Image"],
    },
    "hue": {
        "label": "Hue",
        "group": 0x18, "cmd": 0x15,
        "min": 0, "max": 100, "type": "range",
    },
    "saturation": {
        "label": "Saturation",
        "group": 0x18, "cmd": 0x16,
        "min": 0, "max": 100, "type": "range",
    },
    "noise_reduction": {
        "label": "Noise Reduction",
        "group": 0x18, "cmd": 0x49,
        "min": 0, "max": 3, "type": "select",
        "options": ["Off", "Low", "Medium", "High"],
    },
}


# ─── Low-level protocol ───────────────────────────────────────────────────────

def _build_packet(*data_bytes) -> bytes:
    payload = bytes(data_bytes)
    length = len(payload) + 1  # +1 for the length byte itself
    return bytes([length]) + payload


def _transact(ip: str, port: int, packet: bytes) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(TIMEOUT)
        try:
            s.connect((ip, port))
        except (ConnectionRefusedError, OSError) as e:
            raise ConnectionError(f"{ip}:{port} unreachable — {e}") from e
        s.sendall(packet)
        header = s.recv(1)
        if not header:
            raise ValueError(f"Empty response from {ip}")
        length = header[0]
        rest = b""
        while len(rest) < length - 1:
            chunk = s.recv(length - 1 - len(rest))
            if not chunk:
                break
            rest += chunk
        return header + rest


# ─── Public API ───────────────────────────────────────────────────────────────

def get_setting(ip: str, key: str, port: int = SICP_PORT) -> int:
    s = SETTINGS[key]
    packet = _build_packet(0x00, s["group"], s["cmd"])
    resp = _transact(ip, port, packet)
    if len(resp) < 6:
        raise ValueError(f"Short response from {ip} for {key}: {resp.hex()}")
    if resp[4] != 0x00:
        raise ValueError(f"{ip} returned error 0x{resp[4]:02X} for GET {key}")
    return resp[5]


def set_setting(ip: str, key: str, value: int, port: int = SICP_PORT) -> None:
    s = SETTINGS[key]
    packet = _build_packet(0x00, s["group"], s["cmd"], value)
    resp = _transact(ip, port, packet)
    if len(resp) < 5:
        raise ValueError(f"Short response from {ip} for SET {key}={value}: {resp.hex()}")
    if resp[4] != 0x00:
        raise ValueError(f"{ip} returned error 0x{resp[4]:02X} for SET {key}={value}")


def read_all(ip: str, port: int = SICP_PORT) -> dict:
    """Read every setting. Returns {key: value, '_errors': {key: msg}}."""
    values: dict = {}
    errors: dict = {}
    for key in SETTINGS:
        try:
            values[key] = get_setting(ip, key, port)
        except Exception as e:
            errors[key] = str(e)
    if errors:
        values["_errors"] = errors
    return values


def apply_all(ip: str, settings: dict, port: int = SICP_PORT) -> dict:
    """Apply a settings dict to one monitor. Returns {key: 'ok'|error_string}."""
    results: dict = {}
    for key, value in settings.items():
        if key.startswith("_") or key not in SETTINGS:
            continue
        try:
            set_setting(ip, key, int(value), port)
            results[key] = "ok"
        except Exception as e:
            results[key] = str(e)
    return results
