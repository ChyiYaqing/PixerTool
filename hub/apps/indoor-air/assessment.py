"""Compare the displayed readings with the references documented in README.md."""

from __future__ import annotations

import http.client
import json

from openiot import UNITS

# Inclusive limits at screen precision. UBA's <1000 ppm ends at 999 whole ppm.
# WHO's 24-hour values are comparison lines only. The TVOC arrow uses the original ppb.
BANDS = {
    "co2": (None, 999), "temperature": (18, 24), "humidity": (30, 50),
    "pm25": (None, 15), "pm10": (None, 45), "tvoc": (None, 300),
}

# Arrows compare against BANDS. Labels use the user's five-level table, best match first.
LEVELS = ("Excellent", "Good", "Moderate", "Poor", "Severe")
RANGES = {
    "co2": ((None, 599), (None, 800), (None, 1000), (None, 1500)),
    "temperature": ((20, 24), (18, 26), (16, 28), (12, 32)),
    "humidity": ((40, 55), (35, 60), (30, 65), (20, 75)),
    "pm25": ((None, 12), (None, 35), (None, 55), (None, 150)),
    "pm10": ((None, 15), (None, 45), (None, 120), (None, 195)),
    "tvoc": ((None, 300), (None, 500), (None, 1000), (None, 3000)),
}


def tvoc_mass(ppb):
    """Estimated µg/m³ using the user's indoor mixture assumption for this dashboard."""
    return ppb * 4.5


def ranges(name):
    return dict(zip(LEVELS, RANGES[name] + ((None, None),)))


PROMPT = (
    "For each reading, choose the FIRST matching label in ranges, in the listed order. "
    "Each pair is [inclusive minimum, inclusive maximum]. Null means unbounded on that side. "
    "Do not assess health or exposure. Return only a JSON object with one label per supplied key."
)


def classify(host, model, values):
    """Send screen readings, converting G2 ppb to the same mass estimate as the local check."""
    samples = {
        name: {"value": value, "unit": UNITS[name], "ranges": ranges(name)}
        for name, value in values.items()
    }
    if "tvoc" in values:
        samples["tvoc"].update(value=tvoc_mass(values["tvoc"]), unit="µg/m³")
    schema = {
        "type": "object", "additionalProperties": False, "required": list(samples),
        "properties": {name: {"type": "string", "enum": list(sample["ranges"])} for name, sample in samples.items()},
    }
    body = {
        "model": model, "temperature": 0, "reasoning_effort": "none", "max_tokens": 128,
        "response_format": {"type": "json_schema", "json_schema": {"name": "readings", "schema": schema}},
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": json.dumps(samples)}],
    }
    conn = http.client.HTTPConnection(host, 8080, timeout=15)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        raw = response.read(16385)
        if len(raw) > 16384:
            raise ValueError("oversized model response")
        reply = json.loads(raw)
        return json.loads(reply["choices"][0]["message"]["content"])
    finally:
        conn.close()


def assess(values, host, model):
    """Use a checked model result or explicitly identify the local fallback."""
    reference = {}
    for name, value in values.items():
        if name == "tvoc":
            value = tvoc_mass(value)
        for label, (low, high) in ranges(name).items():
            if (low is None or value >= low) and (high is None or value <= high):
                reference[name] = label
                break
    if host and values:
        try:
            result = classify(host, model, values)
            if result == reference:
                return result, True
        except (OSError, http.client.HTTPException, ValueError, TypeError, IndexError, KeyError, RecursionError):
            pass
    return reference, False
