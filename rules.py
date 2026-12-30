"""Boundary validation. Semantic checks happen after the replay lookup."""

import re

from events import RULES

MAX = 2**53 - 1


class Error(Exception):
    def __init__(self, status=400, code="invalid_request", message="Invalid request"):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def check(ok, message="Invalid fields or value outside allowed range"):
    if not ok:
        raise Error(message=message)


def number(n, low=0, high=MAX):
    check(type(n) is int and low <= n <= high, f"Expected integer in {low}..{high}")
    return n


def fields(obj, required, optional=""):
    keys = set(required.split())
    check(
        isinstance(obj, dict) and keys <= obj.keys() <= keys.union(optional.split()),
        "Required fields " + required + ". Optional fields " + optional,
    )
    check(isinstance(obj.get("extensions", {}), dict))


def pattern(s, regex):
    check(isinstance(s, str) and re.fullmatch(regex, s))


def config(c):
    fields(
        c,
        "name seed initialPopulation initialTreasuryCents taxRateBasisPoints randomEvents",
        "extensions",
    )
    check(isinstance(c["name"], str) and 1 <= len(c["name"]) <= 80)
    number(c["seed"], 0, 2**32 - 1)
    number(c["initialPopulation"], 1, 10**6)
    number(c["initialTreasuryCents"], 0, 10**15)
    number(c["taxRateBasisPoints"], 0, 5000)
    check(type(c["randomEvents"]) is bool)


def event_value(value, spec):
    """Validate the supported subset of locally defined event fields."""
    kind = spec["type"]
    if kind == "integer":
        number(value, spec.get("minimum", 0), spec.get("maximum", MAX))
    elif kind == "boolean":
        check(type(value) is bool)
    elif kind == "string":
        check(isinstance(value, str))
        if "pattern" in spec:
            pattern(value, spec["pattern"])
        check(spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", MAX))
    elif kind == "object":
        props = spec["properties"]
        check(
            isinstance(value, dict)
            and set(spec.get("required", ())) <= value.keys() <= props.keys()
        )
        for key, v in value.items():
            event_value(v, props[key])
    elif kind == "array":
        check(
            isinstance(value, list)
            and spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", MAX)
        )
        for item in value:
            event_value(item, spec["items"])
    else:
        raise Error(message="Unsupported event field type")
    if "enum" in spec:
        check(
            any(
                type(value) is type(choice) and value == choice
                for choice in spec["enum"]
            )
        )


def command(b, event):
    key = "eventId" if event else "actionId"
    fields(
        b,
        key + " type params",
        "extensions startTick durationTicks" if event else "extensions",
    )
    pattern(b[key], r"[A-Za-z0-9._:-]{1,64}")
    t, p = b["type"], b["params"]
    pattern(t, "[a-z][a-z0-9_]{0,63}")
    check(isinstance(p, dict))
    if event:
        number(b.get("startTick", 1), 1)
        rule = RULES.get(t)
        number(b.get("durationTicks", 1), 1, rule.duration if rule else 10000)
        if rule:
            event_value(p, rule.catalog(t)["paramsSchema"])
    elif t in ("build", "upgrade", "build_batch"):
        if t == "build":
            fields(p, "buildingType", "location")
        else:
            fields(
                p,
                (
                    "buildingType quantity location"
                    if t == "upgrade"
                    else "buildingType quantity"
                ),
                "location",
            )
            number(p["quantity"], 1, 100)
        check(isinstance(p["buildingType"], str))
        if "location" in p:
            fields(p["location"], "x y")
            for v in p["location"].values():
                number(v)
    elif t == "open_line":
        fields(p, "fromDistrict toDistrict")
        for v in p.values():
            number(v, 0, 3)
    elif t == "set_tax_rate":
        fields(p, "taxRateBasisPoints")
        number(p["taxRateBasisPoints"], 0, 5000)
    elif t in ("conservation", "relief"):
        fields(p, "enabled")
        check(type(p["enabled"]) is bool)
    elif t == "set_reserve":
        fields(p, "targetBasisPoints")
        number(p["targetBasisPoints"], 0, 10000)
    return b[key]
