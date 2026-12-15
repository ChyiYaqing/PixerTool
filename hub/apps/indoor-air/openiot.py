"""Read the Daikin G2's local OpenIoT status without third-party protocol libraries."""

from __future__ import annotations

import http.client
import ipaddress
import math
import re
import struct
import uuid
from io import BytesIO

LIMIT = 32768
UNITS = {"co2": "ppm", "temperature": "°C", "humidity": "%", "pm25": "µg/m³", "pm10": "µg/m³", "tvoc": "ppb"}


def local_host(host: str, field: str) -> str:
    host = host.lower()
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local", host):
        return host
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        address = None
    if address and any(address in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        return str(address)
    raise ValueError(f"{field} must be a .local hostname or a private IPv4 address")


def unpack(raw: bytes):
    """The MessagePack subset used by status.get. Bound both the body and nesting."""
    if len(raw) > LIMIT:
        raise ValueError("oversized status")
    stream = BytesIO(raw)

    def take(n):
        data = stream.read(n)
        if len(data) != n:
            raise ValueError("truncated status")
        return data

    def unsigned(n):
        return int.from_bytes(take(n), "big")

    def item(depth):
        if depth > 16:
            raise ValueError("status nested too deeply")
        tag = unsigned(1)
        if tag < 0x80:
            return tag
        if tag >= 0xe0:
            return tag - 256
        if tag in (0xc0, 0xc2, 0xc3):
            return None if tag == 0xc0 else tag == 0xc3
        if tag in (0xca, 0xcb):
            return struct.unpack(">f" if tag == 0xca else ">d", take(4 if tag == 0xca else 8))[0]
        if 0xcc <= tag <= 0xd3:
            size = (1, 2, 4, 8)[(tag - 0xcc) % 4]
            return int.from_bytes(take(size), "big", signed=tag >= 0xd0)
        if 0xa0 <= tag <= 0xbf or 0xd9 <= tag <= 0xdb:
            size = tag - 0xa0 if tag <= 0xbf else unsigned(1 << (tag - 0xd9))
            return take(size).decode("utf-8")
        if 0x90 <= tag <= 0x9f or tag in (0xdc, 0xdd):
            size = tag - 0x90 if tag <= 0x9f else unsigned(2 if tag == 0xdc else 4)
            return [item(depth + 1) for _ in range(size)]
        if 0x80 <= tag <= 0x8f or tag in (0xde, 0xdf):
            size = tag - 0x80 if tag <= 0x8f else unsigned(2 if tag == 0xde else 4)
            result = {}
            for _ in range(size):
                key = item(depth + 1)
                if not isinstance(key, (str, int)) or key in result:
                    raise ValueError("invalid status key")
                result[key] = item(depth + 1)
            return result
        raise ValueError("unsupported status type")

    obj = item(0)
    if stream.read(1):
        raise ValueError("trailing status data")
    return obj


def readings(data: dict) -> dict:
    """Apply the firmware UI's freshness rules to each sensor separately."""
    sensors = data.get("sensors")
    if not isinstance(sensors, dict):
        raise ValueError("missing sensors")
    result = {}
    for name, unit in UNITS.items():
        sample = sensors.get(name)
        if not isinstance(sample, dict) or sample.get("valid") is not True or sample.get("unit") != unit:
            continue
        age, value = sample.get("age_ms"), sample.get("value")
        limit = sample.get("max_age_ms", 20000) if name in ("pm25", "pm10") else 20000
        if type(limit) is not int or not 0 < limit <= 3600000 or type(age) is not int or not 0 <= age < limit:
            continue
        if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 65535:
            continue
        if (value < 0 and name != "temperature") or (name == "humidity" and value > 100):
            continue
        if name in ("co2", "tvoc") and data.get(name + "_warmup_seconds_remaining"):
            continue
        result[name] = value
    return result


def fetch(host: str) -> dict:
    # A fixed MessagePack map: action=status.get, request_id=<32 hex digits>, params={}.
    request_id = uuid.uuid4().hex
    body = (b"\x83\xa6action\xaastatus.get\xaarequest_id\xd9\x20" + request_id.encode("ascii") + b"\xa6params\x80")
    conn = http.client.HTTPConnection(host, 80, timeout=6)
    try:
        conn.request("POST", "/api/v1/command", body, {
            "Content-Type": "application/msgpack", "Accept": "application/msgpack", "Connection": "close",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        doc = unpack(response.read(LIMIT + 1))
    finally:
        conn.close()
    if (not isinstance(doc, dict) or doc.get("request_id") != request_id or doc.get("code") != "ok"
            or not isinstance(doc.get("data"), dict)):
        raise ValueError("invalid OpenIoT response")
    return readings(doc["data"])
