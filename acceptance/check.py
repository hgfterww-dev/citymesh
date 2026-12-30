#!/usr/bin/env python3
"""CityMesh public acceptance check.

Black-box HTTP checks of a running CityMesh product against REQUIREMENTS.md,
contracts/openapi.yaml and contracts/world-state.md. Python 3.10+, standard library
only. Every check creates its own worlds and does not depend on another check.

    python acceptance/check.py --base-url http://127.0.0.1:8080
    python acceptance/check.py --manage        # starts the "start" command of citymesh.json
    python acceptance/check.py --list
    python acceptance/check.py --only C02-ADVANCE,C06-BUILD --json result.json

Output: one `PASS`, `FAIL` or `NOT RUN` line per check, then a summary. Exit code 0 only
when every selected check passed.
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse

MAXI = 2**53 - 1
REQUIRED = ("electricity", "water", "goods")
FIG_KEYS = (
    "tick", "population", "labourForce", "employed", "jobs", "businesses",
    "housingCapacity", "happinessBasisPoints", "taxRateBasisPoints", "treasuryCents",
    "debtCents", "resources",
)
FLOWS = ("produced", "imported", "exported", "demand", "served")
INCOME = {"initial_endowment", "tax", "export", "loan", "grant", "other_income"}
EXPENSE = {"construction", "upkeep", "import", "interest", "loan_repayment", "subsidy",
           "other_expense"}
CAT_RE = re.compile(
    r"^(initial_endowment|tax|export|loan|grant|other_income|construction|upkeep|import|"
    r"interest|loan_repayment|subsidy|other_expense|x_[a-z0-9_]{1,40})$")
ERROR_PAIRS = {
    400: {"invalid_request"}, 404: {"not_found"},
    409: {"idempotency_conflict", "tick_conflict"}, 413: {"payload_too_large"},
    422: {"insufficient_funds", "invalid_action", "invalid_event", "unsupported"},
    500: {"internal_error"}, 503: {"not_ready"},
}
SKIP_KEYS = {"extensions", "details", "result", "paramsSchema", "message", "description"}
READY_LIMIT = 60.0   # D-3
STOP_LIMIT = 10.0    # D-4


class Fail(Exception):
    """A check failed."""


class Hung(Fail):
    """The server did not answer in time, or the time budget ran out."""


class Down(Fail):
    """The server could not be reached."""


class Dropped(Fail):
    """The connection was reset or closed without a usable answer."""


class NotRun(Exception):
    """The check cannot run in this mode."""


def trunc(x, n=260):
    s = x if isinstance(x, str) else json.dumps(x, sort_keys=True, default=str)
    return s if len(s) <= n else s[:n] + f"...(+{len(s) - n} chars)"


def strip(x):
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if k != "extensions"}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


def canon(x):
    return json.dumps(strip(x), sort_keys=True, separators=(",", ":"))


def first_diff(a, b, path="$"):
    if type(a) is not type(b):
        return f"{path}: {trunc(a, 80)} != {trunc(b, 80)}"
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f"{path}.{k}: present in only one"
            d = first_diff(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if a == b else f"{path}: {trunc(a, 80)} != {trunc(b, 80)}"


def same(a, b, what):
    if canon(a) != canon(b):
        raise Fail(f"{what} differ: {first_diff(strip(a), strip(b))}")


def eq(actual, expected, what):
    if actual != expected:
        raise Fail(f"{what}: expected {trunc(expected, 100)}, got {trunc(actual, 100)}")


def truth(cond, what, got=None):
    if not cond:
        raise Fail(what if got is None else f"{what}; got {trunc(got, 140)}")


# ---------------------------------------------------------------- schemas (openapi.yaml)

def _int(lo=0, hi=MAXI):
    return {"type": "integer", "minimum": lo, "maximum": hi}


COUNT = _int()
BP = _int(0, 10000)
STR = {"type": "string"}
BOOL = {"type": "boolean"}
KEY = {"type": "string", "pattern": r"^[A-Za-z0-9._:-]{1,64}$"}
WID = {"type": "string", "pattern": r"^[A-Za-z0-9_-]{1,64}$"}
SEQ = {"type": "integer", "minimum": 1}


def obj(required, props, extra=None):
    s = {"type": "object", "required": required.split(), "properties": props}
    if extra is not None:
        s["additionalProperties"] = extra
    return s


RESOURCE = obj(
    "unit storable productionCapacity produced importLimit imported "
    "importPricePer1000Cents exported demand served stockStart stockEnd storageCapacity",
    {"unit": STR, "storable": BOOL, **{k: COUNT for k in (
        "productionCapacity", "produced", "importLimit", "imported",
        "importPricePer1000Cents", "exported", "demand", "served", "stockStart",
        "stockEnd", "storageCapacity")}})
FIGURES = {
    "tick": COUNT, "population": COUNT, "labourForce": COUNT, "employed": COUNT,
    "jobs": COUNT, "businesses": COUNT, "housingCapacity": COUNT,
    "happinessBasisPoints": BP, "taxRateBasisPoints": _int(0, 5000),
    "treasuryCents": COUNT, "debtCents": COUNT,
    "resources": obj("electricity water goods",
                     {r: RESOURCE for r in REQUIRED}, extra=RESOURCE),
}
FIG_REQ = " ".join(FIGURES)
METRIC_POINT = obj(FIG_REQ, FIGURES)
WORLD_STATE = obj(FIG_REQ + " worldId name seed randomEvents buildings activeEvents", {
    **FIGURES, "worldId": WID, "name": STR, "seed": _int(0, 4294967295), "randomEvents": BOOL,
    "buildings": obj("built underConstruction",
                     {"built": {"type": "object", "additionalProperties": COUNT},
                      "underConstruction": {"type": "object", "additionalProperties": COUNT}}),
    "activeEvents": {"type": "array", "items": obj(
        "eventId type source startTick endTick",
        {"eventId": {"type": ["string", "null"]}, "type": STR,
         "source": {"enum": ["api", "random", "simulation"]},
         "startTick": COUNT, "endTick": COUNT})},
})
_BASE = {"seq": SEQ, "tick": COUNT, "kind": {"enum": ["transaction", "action", "event", "notice"]}}
TX_ENTRY = obj("seq tick kind category amountCents", {
    **_BASE, "kind": {"const": "transaction"},
    "category": {"type": "string", "pattern": CAT_RE.pattern},
    "amountCents": {"type": "integer", "minimum": -MAXI, "maximum": MAXI, "nonzero": True}})
HIST_ENTRY = {"oneOfKind": {
    "transaction": TX_ENTRY,
    "action": obj("seq tick kind actionId actionType",
                  {**_BASE, "kind": {"const": "action"}, "actionId": KEY, "actionType": STR}),
    "event": obj("seq tick kind eventId eventType source startTick endTick", {
        **_BASE, "kind": {"const": "event"}, "eventId": {"type": ["string", "null"]},
        "eventType": STR, "source": {"enum": ["api", "random", "simulation"]},
        "startTick": COUNT, "endTick": COUNT}),
    "notice": obj("seq tick kind message", {**_BASE, "kind": {"const": "notice"}, "message": STR}),
}}
SCHEMAS = {
    "list": obj("worlds", {"worlds": {"type": "array", "items": obj(
        "worldId name tick population",
        {"worldId": WID, "name": STR, "tick": COUNT, "population": COUNT})}}),
    "state": WORLD_STATE,
    "catalog": obj("resources buildings actions events", {
        "resources": {"type": "array", "items": obj("resource unit storable", {
            "resource": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,31}$"},
            "unit": STR, "storable": BOOL})},
        "buildings": {"type": "array", "items": obj(
            "buildingType costCents buildTicks upkeepCentsPerTick description", {
                "buildingType": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,31}$"},
                "costCents": _int(1), "buildTicks": _int(0, 30),
                "upkeepCentsPerTick": COUNT, "description": STR})},
        "actions": {"type": "array", "items": obj("actionType description",
                                                  {"actionType": STR, "description": STR})},
        "events": {"type": "array", "items": obj("eventType description",
                                                 {"eventType": STR, "description": STR})},
    }),
    "action": obj("actionId type tick replayed result transactions state", {
        "actionId": KEY, "type": STR, "tick": COUNT, "replayed": BOOL,
        "result": {"type": "object"},
        "transactions": {"type": "array", "items": TX_ENTRY}, "state": WORLD_STATE}),
    "event": obj("eventId type replayed startTick endTick state", {
        "eventId": KEY, "type": STR, "replayed": BOOL, "startTick": COUNT,
        "endTick": COUNT, "state": WORLD_STATE}),
    "metrics": obj("worldId fromTick toTick points", {
        "worldId": STR, "fromTick": COUNT, "toTick": COUNT,
        "points": {"type": "array", "maxItems": 1000, "items": METRIC_POINT}}),
    "history": obj("worldId entries nextAfterSeq", {
        "worldId": STR, "entries": {"type": "array", "maxItems": 1000, "items": HIST_ENTRY},
        "nextAfterSeq": {"type": ["integer", "null"]}}),
}
ERROR_SCHEMA = obj("error", {"error": obj("code message", {
    "code": {"enum": [c for v in ERROR_PAIRS.values() for c in sorted(v)]}, "message": STR})})
ROUTES = [
    ("GET", r"/api/v1/worlds", "list"), ("POST", r"/api/v1/worlds", "state"),
    ("GET", r"/api/v1/worlds/[^/]+", "state"),
    ("GET", r"/api/v1/worlds/[^/]+/catalog", "catalog"),
    ("POST", r"/api/v1/worlds/[^/]+/advance", "state"),
    ("POST", r"/api/v1/worlds/[^/]+/actions", "action"),
    ("POST", r"/api/v1/worlds/[^/]+/events", "event"),
    ("GET", r"/api/v1/worlds/[^/]+/metrics", "metrics"),
    ("GET", r"/api/v1/worlds/[^/]+/history", "history"),
]
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def _is(v, t):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "null":
        return v is None
    return isinstance(v, _TYPES[t]) and not (t != "boolean" and isinstance(v, bool))


def validate(v, s, path="$", out=None):
    """Minimal JSON-schema subset: the keywords the contract schemas above use."""
    out = [] if out is None else out
    if len(out) >= 3:
        return out
    if "oneOfKind" in s:
        k = v.get("kind") if isinstance(v, dict) else None
        if k not in s["oneOfKind"]:
            out.append(f"{path}: unknown entry kind {trunc(k, 30)}")
            return out
        return validate(v, s["oneOfKind"][k], path, out)
    t = s.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_is(v, x) for x in ts):
            out.append(f"{path}: expected {'|'.join(ts)}, got {trunc(v, 50)}")
            return out
    if "const" in s and v != s["const"]:
        out.append(f"{path}: expected {s['const']!r}, got {trunc(v, 50)}")
    if "enum" in s and v not in s["enum"]:
        out.append(f"{path}: {trunc(v, 50)} not in {s['enum']}")
    if isinstance(v, int) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"] or "maximum" in s and v > s["maximum"]:
            out.append(f"{path}: {v} out of range")
        if s.get("nonzero") and v == 0:
            out.append(f"{path}: must not be 0")
    if isinstance(v, str) and "pattern" in s and not re.search(s["pattern"], v):
        out.append(f"{path}: {trunc(v, 50)} does not match {s['pattern']}")
    if isinstance(v, dict):
        for k in s.get("required", []):
            if k not in v:
                out.append(f"{path}: missing {k}")
        props = s.get("properties", {})
        extra = s.get("additionalProperties")
        for k, x in v.items():
            if k in props:
                validate(x, props[k], f"{path}.{k}", out)
            elif isinstance(extra, dict):
                validate(x, extra, f"{path}.{k}", out)
    if isinstance(v, list):
        if "maxItems" in s and len(v) > s["maxItems"]:
            out.append(f"{path}: more than {s['maxItems']} items")
        if "items" in s:
            for i, x in enumerate(v[:2000]):
                validate(x, s["items"], f"{path}[{i}]", out)
    return out


# ---------------------------------------------------------------- HTTP

class Resp:
    def __init__(self, status, headers, text):
        self.status, self.headers, self.text = status, headers, text
        try:
            self.data = json.loads(text)
        except ValueError:
            self.data = None

    @property
    def code(self):
        e = self.data.get("error") if isinstance(self.data, dict) else None
        return e.get("code") if isinstance(e, dict) else None


class Api:
    def __init__(self, base, req_timeout):
        u = urllib.parse.urlsplit(base)
        self.tls = u.scheme == "https"
        self.host = u.hostname
        self.port = u.port or (443 if self.tls else 80)
        self.timeout = req_timeout
        self.deadline = None

    def request(self, method, path, body=None, raw=None, follow=False):
        for _ in range(6):
            left = (self.deadline - time.monotonic()) if self.deadline else 1e9
            if left <= 0:
                raise Hung("time budget for this check is used up")
            cls = http.client.HTTPSConnection if self.tls else http.client.HTTPConnection
            conn = cls(self.host, self.port, timeout=max(0.5, min(self.timeout, left)))
            data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
            headers = {"Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            try:
                try:
                    conn.request(method, path, data, headers)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the server may answer before it has read a large body
                r = conn.getresponse()
                text = r.read().decode("utf-8", "replace")
            except TimeoutError:
                raise Hung(f"{method} {path}: no answer within {self.timeout:g}s") from None
            except ConnectionRefusedError as e:
                raise Down(f"{method} {path}: cannot reach the server ({e})") from None
            except (ConnectionError, http.client.HTTPException) as e:
                raise Dropped(f"{method} {path}: connection closed without an answer ({type(e).__name__}: {e})") from None
            except OSError as e:
                raise Fail(f"{method} {path}: connection error ({type(e).__name__}: {e})") from None
            finally:
                conn.close()
            if follow and r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                u = urllib.parse.urlsplit(urllib.parse.urljoin(f"http://{self.host}:{self.port}{path}",
                                                               r.getheader("Location")))
                loop = {"localhost", "127.0.0.1", "::1"}
                same_host = u.hostname == self.host or (u.hostname in loop and self.host in loop)
                if not same_host or (u.port or self.port) != self.port:
                    raise Fail(f"{method} {path}: redirect leaves the base URL ({trunc(u.geturl(), 80)})")
                path, method, body, raw = (u.path or "/") + (f"?{u.query}" if u.query else ""), "GET", None, None
                continue
            return Resp(r.status, {k.lower(): v for k, v in r.getheaders()}, text)
        raise Fail(f"{method} {path}: too many redirects")


def need(r, status, code=None, what="", json_body=True):
    ok = r.status == status and (code is None or r.code == code)
    if not ok:
        got = r.data if r.data is not None else r.text
        raise Fail(f"{what + ': ' if what else ''}expected HTTP {status}"
                   f"{' ' + code if code else ''}, got HTTP {r.status} {trunc(got)}")
    if status < 300 and json_body and r.data is None:
        raise Fail(f"{what + ': ' if what else ''}HTTP {status} body is not JSON: {trunc(r.text, 80)}")
    return r.data


# ---------------------------------------------------------------- invariants

ACCOUNTING = {"stockStart", "stockEnd", "storageCapacity", "produced", "imported", "exported",
              "served", "demand", "productionCapacity", "importLimit"}


def must_be_int(key):
    """Money (`...Cents`) and resource accounting figures are exact integers (INV-01); other
    numbers, such as population or happiness, are not policed here."""
    return isinstance(key, str) and (key.endswith("Cents") or key in ACCOUNTING)


def scan_ints(x, path, where, key=None):
    if isinstance(x, bool):
        return
    if isinstance(x, (int, float)):
        if must_be_int(key):
            if isinstance(x, float):
                raise Fail(f"{where}: INV-01 {path} is not an integer: {x}")
            if not 0 <= x <= MAXI:
                raise Fail(f"{where}: INV-01 {path} = {x} outside 0..2^53-1")
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in SKIP_KEYS:
                scan_ints(v, f"{path}.{k}", where, k)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            scan_ints(v, f"{path}[{i}]", where, key)


def check_fig(p, where):
    """INV-01, 02, 03, 05, 06 and 09 on one set of city figures."""
    scan_ints(p, "$", where)
    for k in FIG_KEYS:
        if k not in p:
            raise Fail(f"{where}: missing {k}")
    for name, r in p["resources"].items():
        at = f"{where}: resources.{name}"
        truth(r["produced"] <= r["productionCapacity"], f"{at} INV-02 produced > productionCapacity", r)
        truth(r["imported"] <= r["importLimit"], f"{at} INV-02 imported > importLimit", r)
        truth(r["served"] <= r["demand"], f"{at} INV-02 served > demand", r)
        truth(r["stockEnd"] <= r["storageCapacity"], f"{at} INV-02 stockEnd > storageCapacity", r)
        want = r["stockStart"] + r["produced"] + r["imported"] - r["served"] - r["exported"]
        truth(r["stockEnd"] == want, f"{at} INV-03 stockEnd {r['stockEnd']} != {want}")
        if r.get("storable") is False:
            truth(r["storageCapacity"] == r["stockStart"] == r["stockEnd"] == 0,
                  f"{at} INV-05 a non-storable resource must have zero stock", r)
        if name in REQUIRED and p["tick"] >= 1 and p["population"] >= 100:
            truth(r["demand"] > 0, f"{at} INV-06 demand is 0 with population {p['population']}")
    truth(p["employed"] <= p["jobs"], f"{where}: INV-09 employed {p['employed']} > jobs {p['jobs']}")
    truth(p["employed"] <= p["labourForce"] <= p["population"],
          f"{where}: INV-09 employed/labourForce/population = "
          f"{p['employed']}/{p['labourForce']}/{p['population']}")
    truth(p["happinessBasisPoints"] <= 10000 and p["taxRateBasisPoints"] <= 5000,
          f"{where}: INV-09 happiness or tax rate out of range")


def check_link(prev, p, where):
    for name, r in p["resources"].items():
        if name in prev["resources"]:
            truth(r["stockStart"] == prev["resources"][name]["stockEnd"],
                  f"{where}: INV-04 {name} stockStart {r['stockStart']} != previous stockEnd "
                  f"{prev['resources'][name]['stockEnd']}")


def figs(s):
    return {k: s[k] for k in FIG_KEYS}


def res(s, name):
    return s["resources"][name]


def built(s, t):
    return s["buildings"]["built"].get(t, 0)


def under(s, t):
    return s["buildings"]["underConstruction"].get(t, 0)


# ---------------------------------------------------------------- context and helpers

class C:
    """Per-run helpers. Every helper checks the status it expects."""

    def __init__(self, api, root, mgr=None):
        self.api, self.root, self.mgr = api, root, mgr
        self.run = format(int(time.time() * 1000) % 0xFFFFFFF, "x")
        self.n = 0
        self.violations = []
        self.note = ""
        self.fixtures = {}
        self.manifest_error = ""

    # naming
    def uid(self, prefix):
        self.n += 1
        return f"{prefix}-{self.run}-{self.n}"[:64]

    def fixture(self, rel):
        if rel not in self.fixtures:
            p = os.path.join(self.root, "fixtures", rel)
            try:
                with open(p, encoding="utf-8") as f:
                    self.fixtures[rel] = json.load(f)
            except (OSError, ValueError) as e:
                raise Fail(f"cannot read fixtures/{rel}: {e}") from None
        return json.loads(json.dumps(self.fixtures[rel]))

    def cfg(self, which="developing", **ov):
        files = {"small": "small-town-100", "developing": "developing-city-1000",
                 "large": "large-city-10000"}
        cfg = self.fixture(f"worlds/{files[which]}.json")
        cfg.update(ov)
        cfg["name"] = f"chk {self.run} {self.n + 1} {which}"[:80]
        self.n += 1
        return cfg

    # transport
    def call(self, method, path, body=None, raw=None, follow=False):
        r = self.api.request(method, path, body, raw, follow)
        self.observe(method, path, r)
        return r

    def get(self, path, follow=False):
        return self.call("GET", path, follow=follow)

    def post(self, path, body=None, raw=None):
        return self.call("POST", path, body, raw)

    def observe(self, method, path, r):
        p = path.split("?")[0]
        tag = f"{method} {p}"
        if r.status >= 300:
            if r.status < 400:
                return
            if r.data is None:
                self.violations.append(("error", f"{tag} -> {r.status}: body is not JSON"))
                return
            bad = validate(r.data, ERROR_SCHEMA)
            if bad:
                self.violations.append(("error", f"{tag} -> {r.status}: {bad[0]}"))
            elif r.code not in ERROR_PAIRS.get(r.status, ()):
                self.violations.append(("error", f"{tag}: status {r.status} with code {r.code!r} is not a contract pair"))
            return
        if not p.startswith("/api/v1/"):
            return
        for m, rx, name in ROUTES:
            if m == method and re.fullmatch(rx, p):
                bad = validate(r.data, SCHEMAS[name]) if r.data is not None else ["body is not JSON"]
                if bad:
                    self.violations.append(("schema", f"{tag} -> {r.status}: {bad[0]}"))
                return

    def violation_fail(self, kind):
        v = [m for k, m in self.violations if k == kind]
        if v:
            raise Fail(f"{len(v)} {kind} violation(s); first: {v[0]}" + (f"; also: {v[1]}" if len(v) > 1 else ""))

    # worlds
    def create(self, which="developing", **ov):
        r = self.post("/api/v1/worlds", self.cfg(which, **ov))
        return need(r, 201, what=f"create {which} world")

    def pair(self, which="developing", **ov):
        return self.create(which, **ov)["worldId"], self.create(which, **ov)["worldId"]

    def w(self, w, tail=""):
        return f"/api/v1/worlds/{w}{tail}"

    def st(self, w):
        d = need(self.get(self.w(w)), 200, what="GET world")
        eq(d["worldId"], w, "worldId")
        return d

    def adv(self, w, n, expected=None):
        body = {"ticks": n}
        if expected is not None:
            body["expectedTick"] = expected
        return need(self.post(self.w(w, "/advance"), body), 200, what=f"advance {n}")

    def advance_to(self, w, t):
        s = self.st(w)
        while s["tick"] < t:
            s = self.adv(w, min(1000, t - s["tick"]))
        return s

    def action(self, w, key, typ, params, status=201, code=None):
        r = self.post(self.w(w, "/actions"), {"actionId": key, "type": typ, "params": params})
        need(r, status, code, f"{typ} action {key}")
        return r

    def build(self, w, key, btype="power_plant", status=201, code=None):
        return self.action(w, key, "build", {"buildingType": btype}, status, code)

    def tax(self, w, key, bp):
        return self.action(w, key, "set_tax_rate", {"taxRateBasisPoints": bp})

    def event(self, w, key, typ, params, start=None, dur=None, status=201, code=None):
        body = {"eventId": key, "type": typ, "params": params}
        if start is not None:
            body["startTick"] = start
        if dur is not None:
            body["durationTicks"] = dur
        r = self.post(self.w(w, "/events"), body)
        need(r, status, code, f"{typ} event {key}")
        return r

    def shock(self, w, key, resource, prod, imp, start=None, dur=None, status=201, code=None):
        return self.event(w, key, "supply_shock", {
            "resource": resource, "productionFactorBasisPoints": prod,
            "importFactorBasisPoints": imp}, start, dur, status, code)

    def catalog(self, w):
        return need(self.get(self.w(w, "/catalog")), 200, what="GET catalog")

    def cost(self, w, btype="power_plant"):
        for b in self.catalog(w)["buildings"]:
            if b["buildingType"] == btype:
                return b["costCents"], b["buildTicks"]
        raise Fail(f"catalog has no building {btype}")

    def metrics(self, w, a, b):
        pts, lo = [], a
        while lo <= b:
            hi = min(lo + 999, b)
            d = need(self.get(self.w(w, f"/metrics?fromTick={lo}&toTick={hi}")), 200, what="metrics")
            truth(d["fromTick"] == lo and d["toTick"] == hi and len(d["points"]) == hi - lo + 1,
                  f"metrics {lo}..{hi}: wrong range or point count (INV-10)",
                  {"fromTick": d["fromTick"], "toTick": d["toTick"], "points": len(d["points"])})
            for i, p in enumerate(d["points"]):
                eq(p["tick"], lo + i, "metrics point tick (one point per tick, INV-10)")
            pts += d["points"]
            lo = hi + 1
        return pts

    def series(self, w, a, b):
        """Metric points a..b with the per-point invariants; returns {tick: point}."""
        pts, prev = self.metrics(w, a, b), None
        for p in pts:
            where = f"world {w} tick {p['tick']}"
            check_fig(p, where)
            if prev:
                check_link(prev, p, where)
            prev = p
        s = self.st(w)
        if b == s["tick"]:
            same(figs(s), figs(pts[-1]), f"INV-10 state and metrics point {b}")
        return {p["tick"]: p for p in pts}

    def hist(self, w, kind=None, after=0, limit=1000):
        q = f"afterSeq={after}&limit={limit}" + (f"&kind={kind}" if kind else "")
        return need(self.get(self.w(w, f"/history?{q}")), 200, what="history")

    def all_hist(self, w, kind=None):
        out, after = [], 0
        for _ in range(100000):
            d = self.hist(w, kind, after)
            out += d["entries"]
            nxt = d["nextAfterSeq"]
            if nxt is None:
                return out
            truth(nxt > after, "history: nextAfterSeq did not advance", nxt)
            after = nxt
        raise Fail("history paging did not terminate")

    def ledger(self, w):
        """INV-07 and INV-08 plus the transaction rules of world-state.md section 4."""
        txs, s = self.all_hist(w, "transaction"), None
        s = self.st(w)
        total = debt = last = 0
        for e in txs:
            a, cat = e["amountCents"], e["category"]
            truth(isinstance(a, int) and not isinstance(a, bool) and a != 0 and abs(a) <= MAXI,
                  f"transaction seq {e['seq']}: amount must be a non-zero integer", a)
            truth(CAT_RE.match(cat) is not None, f"transaction seq {e['seq']}: bad category {cat!r}")
            if cat in INCOME:
                truth(a > 0, f"transaction seq {e['seq']}: income {cat} must be > 0", a)
            elif cat in EXPENSE:
                truth(a < 0, f"transaction seq {e['seq']}: expense {cat} must be < 0", a)
            truth(e["tick"] >= last, f"transaction seq {e['seq']}: ticks go backwards")
            last = e["tick"]
            total += a
            if cat in ("loan", "loan_repayment"):
                debt += a
        eq(s["treasuryCents"], total, f"INV-07 treasuryCents vs sum of {len(txs)} transactions")
        truth(total >= 0, f"INV-07 treasury {total} is negative")
        eq(s["debtCents"], debt, "INV-08 debtCents vs loan + loan_repayment")
        truth(debt >= 0, f"INV-08 debt {debt} is negative")
        return txs

    def snapshot(self, w):
        s = self.st(w)
        return canon({"s": s, "m": self.metrics(w, 0, s["tick"]), "h": self.all_hist(w)})

    def eq_view(self, w):
        s = self.st(w)
        s.pop("worldId"), s.pop("name")
        tx = [(e["tick"], e["category"], e["amountCents"]) for e in self.all_hist(w, "transaction")]
        return strip({"state": s, "metrics": self.metrics(w, 0, s["tick"]), "tx": tx})

    def equivalent(self, a, b, what="worlds"):
        va, vb = self.eq_view(a), self.eq_view(b)
        if canon(va) != canon(vb):
            raise Fail(f"{what} are not equivalent (INV-13): {first_diff(va, vb)}")

    def unchanged(self, w, before, what):
        after = self.snapshot(w)
        if after != before:
            raise Fail(f"{what}: a rejected request changed the world (INV-11): "
                       f"{first_diff(json.loads(before), json.loads(after))}")

    def restart(self):
        if not self.mgr:
            raise NotRun("needs --manage (restarts the product)")
        self.mgr.stop()
        self.mgr.start()


# ---------------------------------------------------------------- process management

MANIFEST_KEYS = ("setup", "start", "test", "env")


def load_manifest(root):
    """Read and validate citymesh.json; raises Fail with a precise message."""
    path = os.path.join(root, "citymesh.json")
    try:
        with open(path, encoding="utf-8-sig") as f:
            m = json.load(f)
    except OSError as e:
        raise Fail(f"cannot read citymesh.json at the repository root: {e}") from None
    except ValueError as e:
        raise Fail(f"citymesh.json is not valid JSON: {e}") from None
    if not isinstance(m, dict):
        raise Fail("citymesh.json must be a JSON object")
    bad = sorted(set(m) - set(MANIFEST_KEYS))
    if bad:
        raise Fail(f"citymesh.json: unknown key(s) {bad}; allowed: {list(MANIFEST_KEYS)}")
    for k in ("setup", "start", "test"):
        if k not in m:
            raise Fail(f"citymesh.json: missing required key \"{k}\"")
        v = m[k]
        if not isinstance(v, list):
            raise Fail(f"citymesh.json: \"{k}\" must be an argv array such as [\"bun\", \"run\", \"start\"], "
                       f"got {type(v).__name__}")
        if not v or not all(isinstance(x, str) and x for x in v):
            raise Fail(f"citymesh.json: \"{k}\" must be a non-empty array of non-empty strings")
    env = m.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise Fail("citymesh.json: \"env\" must be an object of string values")
    clash = sorted({"PORT", "CITYMESH_DATA_DIR"} & set(env))
    if clash:
        raise Fail(f"citymesh.json: \"env\" must not set {clash} (the runner sets them)")
    return {"setup": m["setup"], "start": m["start"], "test": m["test"], "env": env}


def resolve_argv(argv, root, env):
    """argv[0] to a full path: `python` is this interpreter, paths with / are relative to the
    repo root, bare names are looked up on PATH (with PATHEXT on Windows)."""
    exe = argv[0]
    if exe == "python":  # the interpreter running this checker, whatever the system calls it
        return [sys.executable] + argv[1:]
    if "/" in exe or "\\" in exe:
        full = exe if os.path.isabs(exe) else os.path.join(root, exe)
        found = full if os.path.isfile(full) else shutil.which(full)
    else:
        found = shutil.which(exe, path=env.get("PATH"))
    if not found:
        raise Fail(f"executable not found: {exe!r} (command {argv}); install it or fix citymesh.json")
    return [found] + argv[1:]


def is_windows():
    return os.name == "nt"


class Managed:
    """Runs the manifest's start command in its own process group (POSIX) or job-like
    process group (Windows) with PORT and a temp CITYMESH_DATA_DIR."""

    def __init__(self, root, manifest):
        self.root, self.manifest = root, manifest
        self.tmp = tempfile.mkdtemp(prefix="citymesh-check-")
        self.data = os.path.join(self.tmp, "data")
        os.mkdir(self.data)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.log = os.path.join(self.tmp, "app.log")
        self.proc = None
        self.stops = []
        self.ready_secs = None
        self.tracked = set()

    def env(self):
        return {**os.environ, **self.manifest["env"], "PORT": str(self.port), "CITYMESH_DATA_DIR": self.data}

    def tail(self):
        try:
            with open(self.log, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 600))
                return " | ".join(f.read().decode("utf-8", "replace").strip().splitlines()[-4:])
        except OSError:
            return ""

    def _ready(self):
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
            conn.request("GET", "/health/ready")
            r = conn.getresponse()
            ok = r.status == 200 and json.loads(r.read().decode("utf-8", "replace")).get("status") == "ready"
            conn.close()
            return ok
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            return False

    def _popen(self, argv, env, **kw):
        opts = ({"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
                if is_windows() else {"start_new_session": True})
        return subprocess.Popen(argv, cwd=self.root, env=env, stdin=subprocess.DEVNULL, **opts, **kw)

    def run_setup(self, limit=900):
        env = self.env()
        argv = resolve_argv(self.manifest["setup"], self.root, env)
        try:
            proc = self._popen(argv, env)
        except OSError as e:
            raise Fail(f"cannot run setup {argv}: {e}") from None
        try:
            return proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            self.proc = proc
            self._track()
            self._signal(True)
            self.proc, self.tracked = None, set()
            raise Fail(f"setup did not finish within {limit // 60} minutes (killed)") from None
        except KeyboardInterrupt:
            self.proc = proc
            self._track()
            self._signal(True)
            self.proc, self.tracked = None, set()
            raise

    def start(self):
        env = self.env()
        argv = resolve_argv(self.manifest["start"], self.root, env)
        with open(self.log, "ab") as logf:
            try:
                self.proc = self._popen(argv, env, stdout=logf, stderr=subprocess.STDOUT)
            except OSError as e:
                raise Fail(f"cannot run the start command {argv}: {e}") from None
        t0 = time.monotonic()
        while True:
            if self.proc.poll() is not None:
                raise Fail(f"the start command exited with code {self.proc.returncode} before it was ready: "
                           f"{self.tail()}")
            if self._ready():
                self.ready_secs = time.monotonic() - t0
                return
            if time.monotonic() - t0 > READY_LIMIT:
                self.stop()
                raise Fail(f"GET /health/ready was not 200 {{status: ready}} within "
                           f"{READY_LIMIT:g}s: {self.tail()}")
            time.sleep(0.5)

    def _procs(self):
        """{pid: (ppid, pgid, zombie)} of every process, or None when it cannot be listed."""
        try:
            if is_windows():
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId)\" }"],
                    check=False, capture_output=True, text=True, timeout=20).stdout
                return {int(p[0]): (int(p[1]), -1, False) for p in (ln.split() for ln in out.splitlines()) if len(p) == 2}
            out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid=,stat="], check=False, capture_output=True, text=True,
                                 timeout=20).stdout
            rows = [ln.split() for ln in out.splitlines()]
            return {int(r[0]): (int(r[1]), int(r[2]), r[3].startswith("Z")) for r in rows if len(r) >= 4}
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def _track(self):
        """The leader, its descendants and (POSIX) every member of its process group."""
        procs, pid = self._procs(), self.proc.pid
        self.tracked |= {pid}
        if procs:
            grow = True
            while grow:
                grow = False
                for p, (pp, pg, _) in procs.items():
                    if p not in self.tracked and (pp in self.tracked or pg == pid):
                        self.tracked.add(p)
                        grow = True

    def _alive(self):
        self.proc.poll()
        procs = self._procs()
        if procs is None:  # cannot list processes: fall back to the leader and its group
            if is_windows() or self.proc.returncode is None:
                return self.proc.returncode is None
            try:
                os.killpg(self.proc.pid, 0)
                return True
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
        return any(p in procs and not procs[p][2] for p in self.tracked
                   if not (p == self.proc.pid and self.proc.returncode is not None))

    def _signal(self, hard):
        if is_windows():
            if hard:
                for p in sorted(self.tracked):
                    subprocess.call(["taskkill", "/PID", str(p), "/T", "/F"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                try:
                    self.proc.send_signal(signal.CTRL_BREAK_EVENT)
                except (OSError, ValueError, AttributeError):
                    pass
            return
        try:
            os.killpg(self.proc.pid, signal.SIGKILL if hard else signal.SIGTERM)
        except ProcessLookupError:
            pass
        if hard:
            for p in self.tracked:
                try:
                    os.kill(p, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass

    def stop(self):
        """SIGTERM / CTRL_BREAK, wait up to 10 s for the whole process tree, then kill the rest."""
        if self.proc is None:
            return
        self._track()
        t0, forced = time.monotonic(), False
        self._signal(False)
        while self._alive() and time.monotonic() - t0 < STOP_LIMIT:
            time.sleep(0.1)
        if self._alive():
            forced = True
            self._signal(True)
            for _ in range(50):
                if not self._alive():
                    break
                time.sleep(0.1)
        self.stops.append((time.monotonic() - t0, forced))
        self.proc, self.tracked = None, set()

    def close(self):
        self.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------- checks

CHECKS = []


def check(cid, doc, budget=300, managed=False):
    def deco(fn):
        CHECKS.append({"id": cid, "doc": doc, "budget": budget, "managed": managed, "fn": fn})
        return fn
    return deco


@check("H-MANIFEST", "citymesh.json is present and valid (D-1)", budget=30, managed=True)
def h_manifest(c):
    if c.manifest_error:
        raise Fail(c.manifest_error)
    c.note = "start: " + " ".join(c.mgr.manifest["start"])[:60]


@check("H-READY", "GET /health/ready answers 200 {\"status\":\"ready\"} (D-3)", budget=30)
def h_ready(c):
    d = need(c.get("/health/ready"), 200, what="GET /health/ready")
    truth(isinstance(d, dict) and d.get("status") == "ready", "body must be {\"status\":\"ready\"}", d)
    if c.mgr and c.mgr.ready_secs is not None:
        c.note = f"ready after {c.mgr.ready_secs:.1f}s"


@check("H-ROOT", "GET / answers 200 with HTML, following redirects (D-3, CORE-08)", budget=30)
def h_root(c):
    r = c.get("/", follow=True)
    need(r, 200, what="GET /", json_body=False)
    ct = r.headers.get("content-type", "")
    truth("text/html" in ct.lower(), "Content-Type must contain text/html", ct)


@check("C01-CREATE", "create a world from small-town-100 (CORE-01)")
def c01_create(c):
    cfg = c.cfg("small")
    s = need(c.post("/api/v1/worlds", cfg), 201, what="create")
    eq(s["tick"], 0, "tick")
    eq(s["population"], cfg["initialPopulation"], "population")
    eq(s["treasuryCents"], cfg["initialTreasuryCents"], "treasuryCents")
    eq(s["seed"], cfg["seed"], "seed")
    eq(s["randomEvents"], cfg["randomEvents"], "randomEvents")
    eq(s["name"], cfg["name"], "name")
    eq(s["taxRateBasisPoints"], cfg["taxRateBasisPoints"], "taxRateBasisPoints before any set_tax_rate")
    check_fig(s, "created world")
    for name, r in s["resources"].items():
        truth(all(r[k] == 0 for k in FLOWS), f"tick 0 flows of {name} must be 0 (world-state.md section 3)", r)
        eq(r["stockStart"], r["stockEnd"], f"tick 0 {name} stockStart/stockEnd")
    same(c.st(s["worldId"]), s, "GET world and create response")
    ext = c.cfg("small")
    ext["extensions"] = {"note": "x", "n": [1, {"a": None}]}
    need(c.post("/api/v1/worlds", ext), 201, what="config with extensions")


@check("C01-ENDOW", "exactly one initial_endowment transaction, none for treasury 0 (CORE-01)")
def c01_endow(c):
    s = c.create("small")
    tx = c.all_hist(s["worldId"], "transaction")
    truth(len(tx) == 1, "expected exactly one transaction", tx)
    t = tx[0]
    eq((t["tick"], t["category"], t["amountCents"]), (0, "initial_endowment", s["treasuryCents"]), "endowment")
    s0 = c.create("small", initialTreasuryCents=0)
    eq(s0["treasuryCents"], 0, "treasuryCents")
    tx0 = c.all_hist(s0["worldId"], "transaction")
    truth(tx0 == [], "initialTreasuryCents 0 must record no transaction", tx0)


@check("C01-VIABLE", "a new city can produce, employ and house (CORE-01)")
def c01_viable(c):
    for which in ("small", "developing"):
        s = c.create(which)
        for r in REQUIRED:
            truth(res(s, r)["productionCapacity"] > 0, f"{which}: {r} productionCapacity must be > 0", res(s, r))
        truth(s["jobs"] > 0 and s["businesses"] > 0, f"{which}: jobs and businesses must be > 0", figs(s))
        truth(s["housingCapacity"] >= s["population"], f"{which}: housingCapacity < population",
              [s["housingCapacity"], s["population"]])
        eq(res(s, "electricity")["storable"], False, "electricity storable")


@check("C01-INVALID", "invalid configs give 400 invalid_request and create no world (CORE-01)")
def c01_invalid(c):
    base = c.cfg("small")

    def mut(**kw):
        b = dict(base)
        b.update(kw)
        return b
    no_seed = {k: v for k, v in base.items() if k != "seed"}
    cases = [("malformed JSON", None, b'{"name": "x", '), ("empty object", {}, None),
             ("missing seed", no_seed, None), ("seed as string", mut(seed="1"), None),
             ("seed -1", mut(seed=-1), None), ("seed 2^32", mut(seed=4294967296), None),
             ("population 0", mut(initialPopulation=0), None),
             ("tax rate 5001", mut(taxRateBasisPoints=5001), None),
             ("unknown field foo", mut(foo=1), None),
             ("randomEvents as string", mut(randomEvents="yes"), None),
             ("empty name", mut(name=""), None)]
    n0 = len(need(c.get("/api/v1/worlds"), 200)["worlds"])
    for label, body, raw in cases:
        r = c.post("/api/v1/worlds", body, raw)
        need(r, 400, "invalid_request", label)
    n1 = len(need(c.get("/api/v1/worlds"), 200)["worlds"])
    eq(n1, n0, "number of worlds after the invalid requests")


@check("C10-413", "bodies over 65536 bytes give 413 payload_too_large (CORE-10)")
def c10_413(c):
    cfg = c.cfg("small")
    cfg["extensions"] = {"pad": "x" * 70000}
    n0 = len(need(c.get("/api/v1/worlds"), 200)["worlds"])
    try:
        need(c.post("/api/v1/worlds", cfg), 413, "payload_too_large", "70000-byte config")
    except Dropped:
        # a server may reset the connection while the body is still being sent; the body was still rejected
        c.note = "connection closed while the oversized body was sent (no 413 read)"
    eq(len(need(c.get("/api/v1/worlds"), 200)["worlds"]), n0, "number of worlds")


@check("C10-404", "unknown world or route gives 404 not_found (CORE-10)")
def c10_404(c):
    base = "/api/v1/worlds/does-not-exist"
    for tail in ("", "/catalog", "/metrics", "/history"):
        need(c.get(base + tail), 404, "not_found", f"GET {tail or 'world'}")
    bodies = {"/advance": {"ticks": 1},
              "/actions": {"actionId": "a", "type": "set_tax_rate", "params": {"taxRateBasisPoints": 1}},
              "/events": {"eventId": "e", "type": "population_influx", "params": {"people": 1}}}
    for tail, body in bodies.items():
        need(c.post(base + tail, body), 404, "not_found", f"POST {tail}")
    need(c.get("/api/v1/no-such-route"), 404, "not_found", "unknown route")


@check("C02-ADVANCE", "advance leaves tick + n with a metrics point per tick (CORE-02)")
def c02_advance(c):
    w = c.create("small")["worldId"]
    t = 0
    for n in (1, 10, 100):
        t += n
        s = c.adv(w, n)
        eq(s["tick"], t, f"tick after advance {n}")
    c.series(w, 0, t)


@check("C02-BOUNDS", "advance rejects ticks outside 1..1000 and bad bodies (CORE-02)")
def c02_bounds(c):
    w = c.create("small")["worldId"]
    c.adv(w, 2)
    before = c.snapshot(w)
    for label, body in (("ticks 0", {"ticks": 0}), ("ticks 1001", {"ticks": 1001}),
                        ('ticks "5"', {"ticks": "5"}), ("missing ticks", {}),
                        ("extra field", {"ticks": 1, "foo": 1})):
        need(c.post(c.w(w, "/advance"), body), 400, "invalid_request", label)
    c.unchanged(w, before, "advance bounds")


@check("C02-EXPECTED", "a wrong expectedTick gives 409 tick_conflict and changes nothing (CORE-02)")
def c02_expected(c):
    w = c.create("small")["worldId"]
    c.adv(w, 3)
    before = c.snapshot(w)
    need(c.post(c.w(w, "/advance"), {"ticks": 1, "expectedTick": 2}), 409, "tick_conflict", "wrong expectedTick")
    c.unchanged(w, before, "tick_conflict")
    eq(c.adv(w, 1, expected=3)["tick"], 4, "tick after advance with the right expectedTick")


def det_script(c, w, last):
    c.adv(w, 20)
    c.build(w, "det-build")
    c.tax(w, "det-tax", 1500)
    c.shock(w, "det-shock", "electricity", 0, 0, start=30, dur=5)
    c.adv(w, last)


@check("C02-DET-OFF", "same config and requests give equivalent worlds, randomEvents false (CORE-02, INV-13)")
def c02_det_off(c):
    a, b = c.pair("developing", randomEvents=False)
    for w in (a, b):
        det_script(c, w, 50)
    c.equivalent(a, b)


@check("C02-DET-ON", "same config and requests give equivalent worlds, randomEvents true (CORE-02, INV-13)")
def c02_det_on(c):
    a, b = c.pair("developing", randomEvents=True)
    for w in (a, b):
        det_script(c, w, 200)
    c.equivalent(a, b)


@check("C03-INV", "INV-01..INV-10 hold at every tick of a mixed run (CORE-03)")
def c03_inv(c):
    w = c.create("small", randomEvents=True)["worldId"]
    c.adv(w, 30)
    c.tax(w, "inv-tax", 2000)
    c.event(w, "inv-demand", "demand_shock", {"resource": "water", "demandFactorBasisPoints": 20000}, dur=5)
    c.adv(w, 70)
    c.series(w, 0, 100)


@check("C03-INFLUX", "population_influx raises population at its start tick (CORE-03)")
def c03_influx(c):
    a, b = c.pair("developing", randomEvents=False)
    for w in (a, b):
        c.adv(w, 10)
    d = c.event(a, "influx-1", "population_influx", {"people": 300}).data
    eq((d["startTick"], d["endTick"]), (11, 11), "influx startTick/endTick")
    for w in (a, b):
        c.adv(w, 1)
    pa, pb = c.st(a)["population"], c.st(b)["population"]
    truth(pa > pb, "population at tick 11 must be higher than in the twin", {"influx": pa, "twin": pb})


def blackout(c, resource, pre=10, dur=10, extra=5):
    """Twin worlds; `resource` is fully shocked from tick pre+1 for dur ticks."""
    a, b = c.pair("developing", randomEvents=False)
    for w in (a, b):
        c.adv(w, pre)
    d = c.shock(a, "blackout-1", resource, 0, 0, dur=dur).data
    eq((d["startTick"], d["endTick"]), (pre + 1, pre + dur), "shock startTick/endTick")
    for w in (a, b):
        c.adv(w, dur + extra)
    last = pre + dur + extra
    return c.series(a, 0, last), c.series(b, 0, last)


@check("C04-RES", "resource rules INV-02..INV-06 hold under shocks of every resource (CORE-04)")
def c04_res(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 20)
    c.shock(w, "res-1", "water", 5000, 5000, dur=10)
    c.event(w, "res-2", "demand_shock", {"resource": "electricity", "demandFactorBasisPoints": 20000}, dur=10)
    c.event(w, "res-3", "import_price_shock", {"resource": "goods", "priceFactorBasisPoints": 30000}, dur=10)
    c.adv(w, 100)
    c.series(w, 0, 120)


@check("C04-IMPORT", "every required resource can be imported at tick 1 (CORE-04)")
def c04_import(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    s = c.adv(w, 1)
    for r in REQUIRED:
        truth(res(s, r)["importLimit"] > 0, f"importLimit of {r} at tick 1 must be > 0", res(s, r))


@check("C04-IMPORT-TX", "every tick with imports has an import transaction (CORE-04)")
def c04_import_tx(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 5)
    for i, r in enumerate(REQUIRED):
        c.shock(w, f"imp-{i}", r, 2000, 10000, dur=40)
    c.adv(w, 55)
    pts = c.series(w, 0, 60)
    ticks = {e["tick"] for e in c.ledger(w) if e["category"] == "import"}
    importing = [t for t, p in pts.items() if t >= 1 and any(r["imported"] > 0 for r in p["resources"].values())]
    for t in importing:
        truth(t in ticks, f"tick {t} has imported > 0 but no import transaction stamped {t}")
    c.note = f"{len(importing)} ticks with imports"


@check("C04-IMPORT-COVER", "imports cover an electricity shortage (CORE-04)")
def c04_import_cover(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 10)
    c.shock(w, "cover-1", "electricity", 0, 10000, dur=10)
    c.adv(w, 10)
    pts = c.series(w, 11, 20)
    got = [t for t, p in pts.items() if res(p, "electricity")["imported"] > 0]
    truth(got, "electricity imported must be > 0 in at least one tick of the 10-tick shock (production 0, import 10000)",
          [res(p, "electricity") for p in list(pts.values())[:1]])
    c.ledger(w)


@check("C04-GOODS", "a full electricity shock lowers goods production; INV-16 (CORE-04)")
def c04_goods(c):
    pa, pb = blackout(c, "electricity")
    for t in range(11, 21):
        e = res({"resources": pa[t]["resources"]}, "electricity")
        truth(e["productionCapacity"] == e["importLimit"] == e["produced"] == e["imported"] == e["served"] == 0,
              f"INV-16 tick {t}: electricity must be fully cut", e)
    ga = sum(res(pa[t], "goods")["produced"] for t in range(11, 21))
    gb = sum(res(pb[t], "goods")["produced"] for t in range(11, 21))
    truth(gb > 0, "the twin produced no goods in ticks 11..20, so the shock cannot be compared", gb)
    truth(ga < gb, "goods produced over the shock ticks must be lower than in the twin",
          {"shocked": ga, "twin": gb})


@check("C04-HAPPY-E", "an electricity shortage lowers happiness (CORE-04)")
def c04_happy(c):
    pa, pb = blackout(c, "electricity")
    if not any(res(pa[t], "electricity")["served"] < res(pa[t], "electricity")["demand"] for t in range(11, 21)):
        c.note = "no electricity shortage in ticks 11..20, nothing to compare"
        return
    lower = [t for t in range(11, 26) if pa[t]["happinessBasisPoints"] < pb[t]["happinessBasisPoints"]]
    truth(lower, "happiness must be lower than in the twin in at least one tick of 11..25",
          [(pa[t]["happinessBasisPoints"], pb[t]["happinessBasisPoints"]) for t in (11, 15, 20, 25)])


@check("C05-LEDGER", "money moves only through valid transactions (CORE-05, INV-07, INV-08)")
def c05_ledger(c):
    w = c.create("developing", randomEvents=True)["worldId"]
    c.adv(w, 20)
    c.build(w, "led-build")
    c.tax(w, "led-tax", 2000)
    c.adv(w, 80)
    txs = c.ledger(w)
    truth(len(txs) > 2, "expected more than the endowment and one construction", len(txs))
    seqs = [e["seq"] for e in txs]
    truth(seqs == sorted(set(seqs)), "transaction seq must be strictly increasing")
    c.series(w, 0, 100)


@check("C05-EXPENSE", "the government has a recurring expense (CORE-05)")
def c05_expense(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 30)
    other = {e["category"] for e in c.ledger(w)
             if e["amountCents"] < 0 and e["category"] not in ("construction", "import")}
    truth(other, "expected an expense category other than construction and import within 30 ticks")
    c.note = "expense categories: " + ",".join(sorted(other))


@check("C06-CATALOG", "the catalog lists the required buildings, actions, events, resources (CORE-06, CORE-07)")
def c06_catalog(c):
    cat = c.catalog(c.create("small")["worldId"])
    have = {b["buildingType"]: b for b in cat["buildings"]}
    for t in ("power_plant", "water_works", "factory", "housing"):
        truth(t in have, f"building {t} missing", sorted(have))
        truth(have[t]["costCents"] >= 1 and 0 <= have[t]["buildTicks"] <= 30, f"{t}: bad cost or buildTicks", have[t])
    acts = {a["actionType"] for a in cat["actions"]}
    truth({"build", "set_tax_rate"} <= acts and len(acts) >= 3, "actions need build, set_tax_rate and one more", sorted(acts))
    evs = {e["eventType"] for e in cat["events"]}
    need4 = {"supply_shock", "demand_shock", "import_price_shock", "population_influx"}
    truth(need4 <= evs, "events must include the four standard types", sorted(evs))
    rs = {r["resource"]: r for r in cat["resources"]}
    truth(set(REQUIRED) <= set(rs), "resources must include electricity, water, goods", sorted(rs))
    eq(rs["electricity"]["storable"], False, "electricity storable")


@check("C06-BUILD", "an accepted build deducts exactly the catalog cost (CORE-06)")
def c06_build(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 10)
    cost, _ = c.cost(w)
    before = c.st(w)
    truth(cost <= before["treasuryCents"], "catalog cost exceeds the treasury of the fixture world", [cost, before["treasuryCents"]])
    d = c.build(w, "bld-1").data
    eq(d["replayed"], False, "replayed")
    eq(d["tick"], 10, "tick")
    truth(len(d["transactions"]) == 1, "expected exactly one transaction", d["transactions"])
    t = d["transactions"][0]
    eq((t["tick"], t["category"], t["amountCents"]), (10, "construction", -cost), "transaction")
    eq(d["state"]["treasuryCents"], before["treasuryCents"] - cost, "treasury after build")
    after = c.st(w)
    eq(after["treasuryCents"], before["treasuryCents"] - cost, "GET treasury after build")
    eq(built(after, "power_plant") + under(after, "power_plant"),
       built(before, "power_plant") + under(before, "power_plant") + 1, "power_plant count")
    acts = [e for e in c.all_hist(w, "action") if e["actionId"] == "bld-1"]
    truth(len(acts) == 1, "expected one action history entry for bld-1", acts)
    c.ledger(w)


@check("C06-EFFECT-PP", "a built power_plant counts from t+buildTicks and adds capacity next tick (CORE-06)")
def c06_effect(c):
    a, b = c.pair("developing", randomEvents=False)
    for w in (a, b):
        c.adv(w, 10)
    _, bt = c.cost(a)
    c.build(a, "eff-1")
    if bt >= 1:
        for w in (a, b):
            c.adv(w, bt - 1)
        eq(built(c.st(a), "power_plant"), built(c.st(b), "power_plant"), f"built power_plant at tick {9 + bt} (before completion)")
        for w in (a, b):
            c.adv(w, 1)
    sa, sb = c.st(a), c.st(b)
    eq(sa["tick"], 10 + bt, "tick")
    eq(built(sa, "power_plant"), built(sb, "power_plant") + 1, f"built power_plant at tick {10 + bt}")
    for w in (a, b):
        c.adv(w, 1)
    ca, cb = res(c.st(a), "electricity")["productionCapacity"], res(c.st(b), "electricity")["productionCapacity"]
    truth(ca > cb, f"electricity productionCapacity at tick {11 + bt} must exceed the twin's", {"built": ca, "twin": cb})


@check("C06-FUNDS", "a build the treasury cannot pay gives 422 insufficient_funds (CORE-06)")
def c06_funds(c):
    w = c.create("small", initialTreasuryCents=0)["worldId"]  # tick 0, treasury exactly 0
    before = c.snapshot(w)
    s = c.st(w)
    cost, _ = c.cost(w)
    truth(cost > s["treasuryCents"], "fixture world already has a treasury above the build cost", [cost, s["treasuryCents"]])
    c.build(w, "fund-1", status=422, code="insufficient_funds")
    c.unchanged(w, before, "insufficient_funds")


@check("C06-TAX", "set_tax_rate sets the tax rate and rejects values above 5000 (CORE-06)")
def c06_tax(c):
    w = c.create("small")["worldId"]
    d = c.tax(w, "tax-1", 1500).data
    eq(d["state"]["taxRateBasisPoints"], 1500, "taxRateBasisPoints in the response state")
    eq(c.st(w)["taxRateBasisPoints"], 1500, "taxRateBasisPoints in GET")
    c.action(w, "tax-2", "set_tax_rate", {"taxRateBasisPoints": 5001}, 400, "invalid_request")
    eq(c.st(w)["taxRateBasisPoints"], 1500, "taxRateBasisPoints after the rejected value")


@check("C06-INVALID", "invalid and unsupported actions are rejected and change nothing (CORE-06)")
def c06_invalid(c):
    w = c.create("developing")["worldId"]
    c.adv(w, 3)
    before = c.snapshot(w)
    p = c.w(w, "/actions")
    need(c.post(p, {"actionId": "i-1", "type": "build", "params": {"buildingType": "no_such_building"}}),
         422, "invalid_action", "unknown buildingType")
    need(c.post(p, {"actionId": "i-2", "type": "teleport_city", "params": {}}), 422, "unsupported", "unknown action type")
    bad = [("no params", {"actionId": "i-3", "type": "build"}),
           ("build without buildingType", {"actionId": "i-4", "type": "build", "params": {}}),
           ("extra build param", {"actionId": "i-5", "type": "build", "params": {"buildingType": "housing", "foo": 1}}),
           ("actionId with a space", {"actionId": "a b", "type": "set_tax_rate", "params": {"taxRateBasisPoints": 1}}),
           ("65-character actionId", {"actionId": "a" * 65, "type": "set_tax_rate", "params": {"taxRateBasisPoints": 1}})]
    for label, body in bad:
        need(c.post(p, body), 400, "invalid_request", label)
    c.unchanged(w, before, "invalid actions")


@check("C07-SCHED", "a supply_shock with startTick is active exactly in its window (CORE-07)")
def c07_sched(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 5)
    d = c.shock(w, "sched-1", "electricity", 0, 0, start=8, dur=2).data
    eq((d["startTick"], d["endTick"]), (8, 9), "startTick/endTick")
    truth(any(e["eventId"] == "sched-1" for e in c.st(w)["activeEvents"]), "activeEvents must list the scheduled event")
    for t in range(6, 11):
        s = c.adv(w, 1)
        e = res(s, "electricity")
        if t in (8, 9):
            truth(e["productionCapacity"] == 0 and e["importLimit"] == 0, f"tick {t}: capacity and importLimit must be 0", e)
        else:
            truth(e["productionCapacity"] > 0, f"tick {t}: electricity capacity must be > 0 outside the window", e)
        listed = any(x["eventId"] == "sched-1" for x in s["activeEvents"])
        eq(listed, t <= 8, f"tick {t}: event listed in activeEvents (listed from acceptance until tick endTick-1 = 8)")


@check("C07-PAST", "an event whose startTick is not in the future gives 422 invalid_event (CORE-07)")
def c07_past(c):
    w = c.create("small", randomEvents=False)["worldId"]
    params = {"resource": "water", "productionFactorBasisPoints": 5000, "importFactorBasisPoints": 5000}
    c.event(w, "past-0", "supply_shock", params, start=0, status=400, code="invalid_request")
    c.adv(w, 3)
    before = c.snapshot(w)
    c.event(w, "past-1", "supply_shock", params, start=3, status=422, code="invalid_event")
    c.event(w, "past-2", "supply_shock", params, start=1, status=422, code="invalid_event")
    c.unchanged(w, before, "past events")


@check("C07-BADRES", "an unknown resource gives 422 invalid_event (CORE-07)")
def c07_badres(c):
    w = c.create("small")["worldId"]
    before = c.snapshot(w)
    c.shock(w, "badres-1", "plutonium", 5000, 5000, status=422, code="invalid_event")
    c.unchanged(w, before, "unknown resource")


@check("C07-UNKNOWN", "an unknown event type gives 422 unsupported; an unknown top-level field 400 (CORE-07)")
def c07_unknown(c):
    w = c.create("small")["worldId"]
    before = c.snapshot(w)
    c.event(w, "unk-1", "alien_invasion", {}, status=422, code="unsupported")
    body = {"eventId": "unk-2", "type": "population_influx", "params": {"people": 1}, "foo": 1}
    need(c.post(c.w(w, "/events"), body), 400, "invalid_request", "event with an unknown field")
    c.unchanged(w, before, "unknown event type")


@check("C07-PRICE", "import_price_shock multiplies the import price with floor (CORE-07, world-state.md section 6)")
def c07_price(c):
    a, b = c.pair("developing", randomEvents=False)
    for w in (a, b):
        c.adv(w, 10)
    c.event(a, "price-1", "import_price_shock", {"resource": "goods", "priceFactorBasisPoints": 30000}, dur=2)
    for w in (a, b):
        c.adv(w, 1)
    pa, pb = res(c.st(a), "goods")["importPricePer1000Cents"], res(c.st(b), "goods")["importPricePer1000Cents"]
    eq(pa, pb * 30000 // 10000, f"goods import price at tick 11 (twin price {pb})")


def random_events(c, on):
    w = c.create("developing", randomEvents=on)["worldId"]
    c.adv(w, 365)
    ev = [e for e in c.all_hist(w, "event") if e["source"] == "random"]
    if on:
        truth(ev, "randomEvents true: expected at least one history event with source random in 365 ticks")
    else:
        truth(not ev, "randomEvents false: found events with source random", ev[:2])
    c.note = f"{len(ev)} random events"


@check("C07-RANDOM-OFF", "randomEvents false yields no spontaneous events (CORE-07)")
def c07_random_off(c):
    random_events(c, False)


@check("C09-LIST", "GET /worlds lists every world, oldest first (CORE-09)")
def c09_list(c):
    ids = []
    for i in range(3):
        s = c.create("small", randomEvents=False)
        ids.append(s["worldId"])
        if i:
            c.adv(s["worldId"], i * 3)
    lst = need(c.get("/api/v1/worlds"), 200)["worlds"]
    pos = {e["worldId"]: i for i, e in enumerate(lst)}
    for w in ids:
        truth(w in pos, f"world {w} missing from the list")
    truth(pos[ids[0]] < pos[ids[1]] < pos[ids[2]], "worlds must be listed oldest first", [e["worldId"] for e in lst][-5:])
    for w in ids:
        s, e = c.st(w), lst[pos[w]]
        eq((e["name"], e["tick"], e["population"]), (s["name"], s["tick"], s["population"]), f"list entry of {w}")


@check("C09-ISOLATION", "requests to one world never change another (CORE-09, INV-14)")
def c09_isolation(c):
    a, b = c.pair("developing", randomEvents=False)
    d = c.create("developing", randomEvents=False)["worldId"]
    before = c.snapshot(b)
    c.adv(a, 50)
    c.build(a, "iso-1")
    c.tax(a, "iso-2", 2000)
    c.shock(a, "iso-3", "water", 0, 0, dur=5)
    c.adv(a, 5)
    c.unchanged(b, before, "world B after requests to world A")
    for w in (b, d):
        c.adv(w, 20)
    c.equivalent(b, d, "world B and a fresh twin")


@check("C09-RESTART", "worlds, metrics and history survive a restart (CORE-09, INV-15)", managed=True)
def c09_restart(c):
    ws, replay = [], []
    for i, rnd in enumerate((True, False)):
        w = c.create("developing", randomEvents=rnd)["worldId"]
        c.adv(w, 10)
        r1 = c.build(w, f"rs-b{i}").data
        c.tax(w, f"rs-t{i}", 1700)
        r2 = c.shock(w, f"rs-e{i}", "water", 5000, 5000, start=20, dur=40).data
        c.adv(w, 12)
        ws.append(w)
        replay.append((w, f"rs-b{i}", r1, f"rs-e{i}", r2))
    before = {w: c.snapshot(w) for w in ws}
    c.restart()
    lst = [e["worldId"] for e in need(c.get("/api/v1/worlds"), 200)["worlds"]]
    for w in ws:
        truth(w in lst, f"world {w} is missing after the restart")
        after = c.snapshot(w)
        if after != before[w]:
            raise Fail(f"world {w} changed across the restart: "
                       f"{first_diff(json.loads(before[w]), json.loads(after))}")
    for w, bk, r1, ek, r2 in replay:
        d = need(c.post(c.w(w, "/actions"), {"actionId": bk, "type": "build", "params": {"buildingType": "power_plant"}}),
                 200, what="replay of a pre-restart action")
        truth(d["replayed"] is True, "replayed must be true for a pre-restart actionId")
        same(d["result"], r1["result"], "replayed result")
        same(d["transactions"], r1["transactions"], "replayed transactions")
        d2 = need(c.post(c.w(w, "/events"), {"eventId": ek, "type": "supply_shock", "startTick": 20, "durationTicks": 40,
                                             "params": {"resource": "water", "productionFactorBasisPoints": 5000,
                                                        "importFactorBasisPoints": 5000}}),
                  200, what="replay of a pre-restart event")
        truth(d2["replayed"] is True, "replayed must be true for a pre-restart eventId")
        eq((d2["startTick"], d2["endTick"]), (r2["startTick"], r2["endTick"]), "replayed event window")


@check("C09-RESUME", "a world restored after a restart equals a twin that never restarted (CORE-09)", managed=True)
def c09_resume(c):
    x = c.create("developing", randomEvents=False)["worldId"]
    c.adv(x, 10)
    c.build(x, "res-b")
    c.event(x, "res-e", "supply_shock", {"resource": "goods", "productionFactorBasisPoints": 3000,
                                         "importFactorBasisPoints": 10000}, start=30, dur=20)
    c.restart()
    y = c.create("developing", randomEvents=False)["worldId"]
    c.adv(y, 10)
    c.build(y, "res-b")
    c.event(y, "res-e", "supply_shock", {"resource": "goods", "productionFactorBasisPoints": 3000,
                                         "importFactorBasisPoints": 10000}, start=30, dur=20)
    for w in (x, y):
        c.adv(w, 30)
        c.tax(w, "res-t", 1800)
        c.adv(w, 30)
    c.equivalent(x, y, "the restored world and its twin")


@check("C10-SCHEMA", "every response matches the schemas in openapi.yaml (CORE-10)")
def c10_schema(c):
    w = c.create("developing", randomEvents=True)["worldId"]
    c.get("/api/v1/worlds")
    c.catalog(w)
    c.adv(w, 5)
    c.build(w, "sch-b")
    c.build(w, "sch-b", status=200)
    c.tax(w, "sch-t", 1200)
    c.event(w, "sch-e", "population_influx", {"people": 10})
    c.event(w, "sch-e", "population_influx", {"people": 10}, status=200)
    c.adv(w, 20)
    c.metrics(w, 0, 25)
    c.metrics(w, 20, 25)
    for kind in (None, "transaction", "action", "event", "notice"):
        c.hist(w, kind, limit=50)
    need(c.get(c.w(w, "/metrics")), 200)
    c.violation_fail("schema")


@check("C10-ERRSHAPE", "every error has the error shape and a fixed status/code pair (CORE-10)")
def c10_errshape(c):
    w = c.create("small")["worldId"]
    c.post("/api/v1/worlds", {})
    c.post("/api/v1/worlds", None, b"not json")
    c.get("/api/v1/worlds/nope")
    c.post(c.w(w, "/advance"), {"ticks": 1, "expectedTick": 99})
    c.post(c.w(w, "/advance"), {"ticks": 0})
    c.post(c.w(w, "/actions"), {"actionId": "es-1", "type": "build", "params": {"buildingType": "nope"}})
    c.post(c.w(w, "/actions"), {"actionId": "es-2", "type": "no_such_type", "params": {}})
    c.post(c.w(w, "/events"), {"eventId": "es-3", "type": "alien_invasion", "params": {}})
    c.post(c.w(w, "/events"), {"eventId": "es-4", "type": "population_influx", "startTick": 1, "params": {"people": 1}})
    c.tax(w, "es-5", 100)
    c.post(c.w(w, "/actions"), {"actionId": "es-5", "type": "set_tax_rate", "params": {"taxRateBasisPoints": 200}})
    c.get(c.w(w, "/metrics?fromTick=5&toTick=1"))
    c.get(c.w(w, "/history?limit=0"))
    c.violation_fail("error")


@check("C10-IDEM", "actions and events are idempotent by key (CORE-10, INV-12)")
def c10_idem(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 5)
    body = {"actionId": "idem-b", "type": "build", "params": {"buildingType": "power_plant"}}
    r1 = need(c.post(c.w(w, "/actions"), body), 201, what="first build").copy()
    eq(r1["replayed"], False, "first replayed")
    reordered = {"params": {"buildingType": "power_plant"}, "type": "build", "actionId": "idem-b"}
    for step in ("immediately", "after 1 tick"):
        if step != "immediately":
            c.adv(w, 1)
        before = c.st(w)
        d = need(c.post(c.w(w, "/actions"), reordered), 200, what=f"replay {step}")
        truth(d["replayed"] is True, f"replay {step}: replayed must be true")
        same(d["result"], r1["result"], f"replay {step}: result")
        same(d["transactions"], r1["transactions"], f"replay {step}: transactions")
        eq(d["tick"], r1["tick"], f"replay {step}: tick of acceptance")
        same(d["state"], before, f"replay {step}: state vs current state")
        same(c.st(w), before, f"state after replay {step}")
    eq(len([e for e in c.all_hist(w, "action") if e["actionId"] == "idem-b"]), 1, "action history entries")
    eq(len([e for e in c.all_hist(w, "transaction") if e["category"] == "construction"]), 1, "construction transactions")
    ext = {"actionId": "idem-x", "type": "set_tax_rate", "params": {"taxRateBasisPoints": 1300},
           "extensions": {"note": "a"}}
    need(c.post(c.w(w, "/actions"), ext), 201, what="action with extensions")
    need(c.post(c.w(w, "/actions"), ext), 200, what="replay of an action with extensions")
    need(c.post(c.w(w, "/actions"), dict(ext, extensions={"note": "b"})), 409, "idempotency_conflict",
         "same actionId, different extensions")
    before = c.snapshot(w)
    c.build(w, "idem-b", "housing", status=409, code="idempotency_conflict")
    c.unchanged(w, before, "idempotency_conflict")
    ev = {"eventId": "idem-e", "type": "supply_shock", "startTick": 50, "durationTicks": 3,
          "params": {"resource": "water", "productionFactorBasisPoints": 5000, "importFactorBasisPoints": 5000}}
    e1 = need(c.post(c.w(w, "/events"), ev), 201, what="first event")
    ev2 = {"params": dict(reversed(list(ev["params"].items()))), "durationTicks": 3, "startTick": 50,
           "type": "supply_shock", "eventId": "idem-e"}
    before = c.st(w)
    d = need(c.post(c.w(w, "/events"), ev2), 200, what="event replay")
    truth(d["replayed"] is True, "event replay: replayed must be true")
    eq((d["startTick"], d["endTick"]), (e1["startTick"], e1["endTick"]), "event replay window")
    same(d["state"], before, "event replay: state")
    eq(len([e for e in c.all_hist(w, "event") if e["eventId"] == "idem-e"]), 1, "event history entries")
    ex = {"eventId": "idem-ex", "type": "population_influx", "params": {"people": 3}, "extensions": {"k": 1}}
    need(c.post(c.w(w, "/events"), ex), 201, what="event with extensions")
    need(c.post(c.w(w, "/events"), ex), 200, what="replay of an event with extensions")
    need(c.post(c.w(w, "/events"), dict(ex, extensions={"k": 2})), 409, "idempotency_conflict",
         "same eventId, different extensions")
    before = c.snapshot(w)
    c.event(w, "idem-e", "supply_shock", ev["params"], start=50, dur=4, status=409, code="idempotency_conflict")
    c.unchanged(w, before, "event idempotency_conflict")


@check("C10-IDEM-REJECT", "a rejected request does not consume its key (CORE-10, world-state.md section 8)")
def c10_idem_reject(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 3)
    c.build(w, "rej-1", "no_such_building", status=422, code="invalid_action")
    d = c.build(w, "rej-1").data
    eq(d["replayed"], False, "replayed after a rejected first use of the key")


@check("C10-METRICS-PARAMS", "metrics rejects bad ranges and returns at most 1000 points (openapi)", budget=600)
def c10_metrics_params(c):
    w = c.create("small", randomEvents=False)["worldId"]
    c.adv(w, 1000)
    m = c.w(w, "/metrics")
    d = need(c.get(m), 200, what="default range")
    eq((d["fromTick"], d["toTick"], len(d["points"])), (901, 1000, 100), "default range")
    eq(len(need(c.get(m + "?fromTick=0&toTick=999"), 200)["points"]), 1000, "1000-point range")
    for label, q in (("fromTick > toTick", "?fromTick=10&toTick=5"), ("toTick > tick", "?toTick=1001"),
                     ("1001 points", "?fromTick=0&toTick=1000")):
        need(c.get(m + q), 400, "invalid_request", label)


@check("C10-HISTORY-PAGES", "history pages by afterSeq with contiguous seq (openapi)")
def c10_history_pages(c):
    w = c.create("developing", randomEvents=False)["worldId"]
    c.adv(w, 4)
    c.build(w, "hp-b")
    c.tax(w, "hp-t", 1100)
    c.event(w, "hp-e", "population_influx", {"people": 5})
    c.adv(w, 4)
    full = c.hist(w, limit=1000)
    eq(full["nextAfterSeq"], None, "nextAfterSeq of the full listing")
    last = full["entries"][-1]["seq"]
    exact = c.hist(w, limit=len(full["entries"]))
    eq(exact["nextAfterSeq"], None, "nextAfterSeq when the page is exactly `limit` long and nothing follows")
    pages, after = [], 0
    for _ in range(len(full["entries"]) + 5):
        d = c.hist(w, after=after, limit=1)
        truth(len(d["entries"]) == 1, "limit=1 must return exactly one entry while entries remain", len(d["entries"]))
        pages += d["entries"]
        seq = d["entries"][0]["seq"]
        eq(d["nextAfterSeq"], seq if seq < last else None, f"nextAfterSeq after seq {seq} (last seq {last})")
        if d["nextAfterSeq"] is None:
            break
        after = d["nextAfterSeq"]
    else:
        raise Fail("paging with limit=1 did not end")
    eq([e["seq"] for e in pages], list(range(1, len(pages) + 1)), "seq of paged entries")
    ticks = [e["tick"] for e in pages]
    truth(ticks == sorted(ticks), "history ticks must not decrease")
    same(pages, full["entries"], "paged and full history")


def scale(c, which, rnd):
    w = c.create(which, randomEvents=rnd)["worldId"]
    for i in range(10):
        t0 = time.monotonic()
        s = c.adv(w, 100, expected=i * 100)
        eq(s["tick"], (i + 1) * 100, "tick")
        truth(time.monotonic() - t0 < 120, f"advance {i + 1} took over 120 s")
    c.series(w, 0, 1000)
    c.ledger(w)


@check("S-SCALE-100", "1000 ticks as ten requests of 100, small-town-100, both randomEvents (section 6)", budget=1500)
def s_scale_100(c):
    for rnd in (True, False):
        scale(c, "small", rnd)


@check("S-SCALE-1000", "1000 ticks as ten requests of 100, developing-city-1000 (section 6)", budget=1800)
def s_scale_1000(c):
    scale(c, "developing", True)


@check("SEQ-BASIC", "fixtures/sequences/basic-sequence.json, run literally (15 steps)", budget=600)
def seq_basic(c):
    seq = c.fixture("sequences/basic-sequence.json")
    steps = {s["step"]: s for s in seq["steps"]}
    ids = []
    for run in (1, 2):
        cfg = dict(seq["world"], name=f"chk {c.run} seq {run}")
        s = need(c.post("/api/v1/worlds", cfg), 201, what="step 1")
        w = s["worldId"]
        ids.append(w)
        eq((s["tick"], s["population"], s["treasuryCents"]), (0, 1000, 20000000), "step 1 tick/population/treasury")
        check_fig(s, "step 1")
        for r in REQUIRED:
            truth(res(s, r)["productionCapacity"] > 0, f"step 1: {r} productionCapacity > 0")
        truth(s["jobs"] > 0 and s["businesses"] > 0 and s["housingCapacity"] >= s["population"], "step 1: viability", figs(s))
        tx = c.all_hist(w, "transaction")
        eq([(t["tick"], t["category"], t["amountCents"]) for t in tx], [(0, "initial_endowment", 20000000)], "step 1 transactions")
        eq(c.adv(w, steps[2]["body"]["ticks"], steps[2]["body"]["expectedTick"])["tick"], 10, "step 2 tick")
        c.series(w, 0, 10)
        before = c.snapshot(w)
        need(c.post(c.w(w, "/advance"), steps[3]["body"]), 409, "tick_conflict", "step 3")
        c.unchanged(w, before, "step 3")
        cat = c.catalog(w)
        types = {b["buildingType"]: b for b in cat["buildings"]}
        truth({"power_plant", "water_works", "factory", "housing"} <= set(types), "step 4: buildings", sorted(types))
        truth({"build", "set_tax_rate"} <= {a["actionType"] for a in cat["actions"]} and len(cat["actions"]) >= 3,
              "step 4: actions", cat["actions"])
        truth({"supply_shock", "demand_shock", "import_price_shock", "population_influx"} <= {e["eventType"] for e in cat["events"]},
              "step 4: events")
        pre = c.st(w)
        cost = types["power_plant"]["costCents"]
        before5 = c.snapshot(w)
        r5 = c.post(c.w(w, "/actions"), steps[5]["body"])
        built_ok = r5.status == 201
        if not built_ok:  # a too-expensive build may be refused, with the contract's code
            truth(cost > pre["treasuryCents"], f"step 5: build refused although it costs {cost} and the treasury is "
                  f"{pre['treasuryCents']}", r5.data)
            need(r5, 422, "insufficient_funds", "step 5")
            c.unchanged(w, before5, "step 5 (refused build)")
        else:
            d = need(r5, 201, what="step 5")
            eq(d["replayed"], False, "step 5 replayed")
            eq([(t["tick"], t["category"], t["amountCents"]) for t in d["transactions"]], [(10, "construction", -cost)], "step 5 transactions")
            eq(d["state"]["treasuryCents"], pre["treasuryCents"] - cost, "step 5 treasury")
            eq(built(d["state"], "power_plant") + under(d["state"], "power_plant"),
               built(pre, "power_plant") + under(pre, "power_plant") + 1, "step 5 power_plant count")
            r6 = need(c.post(c.w(w, "/actions"), steps[5]["body"]), 200, what="step 6")
            truth(r6["replayed"] is True, "step 6 replayed")
            same(r6["result"], d["result"], "step 6 result")
            same(r6["transactions"], d["transactions"], "step 6 transactions")
            same(r6["state"], d["state"], "step 6 state")
            need(c.post(c.w(w, "/actions"), steps[7]["body"]), 409, "idempotency_conflict", "step 7")
        need(c.post(c.w(w, "/actions"), steps[8]["body"]), 422, "invalid_action", "step 8")
        d = need(c.post(c.w(w, "/actions"), steps[9]["body"]), 201, what="step 9")
        eq(d["state"]["taxRateBasisPoints"], 1500, "step 9 taxRateBasisPoints")
        d = need(c.post(c.w(w, "/events"), steps[10]["body"]), 201, what="step 10")
        eq((d["startTick"], d["endTick"]), (11, 15), "step 10 window")
        truth(any(e["eventId"] == "seq-blackout-1" for e in d["state"]["activeEvents"]), "step 10: activeEvents")
        c.adv(w, 5, expected=10)
        pts = c.series(w, 0, 15)
        for t in range(11, 16):
            e = res(pts[t], "electricity")
            truth(e["productionCapacity"] == e["importLimit"] == e["produced"] == e["imported"] == e["served"] == 0,
                  f"step 11 tick {t}: INV-16 electricity must be cut", e)
        s = c.adv(w, 20, expected=15)
        truth(not any(e["eventId"] == "seq-blackout-1" for e in s["activeEvents"]), "step 12: event must have ended")
        c.series(w, 0, 35)
        allh = c.all_hist(w)
        eq([e["seq"] for e in allh], list(range(1, len(allh) + 1)), "step 13 seq of all history")
        truth([e["tick"] for e in allh] == sorted(e["tick"] for e in allh), "step 13: history ticks must not decrease")
        if built_ok:
            eq(len([e for e in allh if e["kind"] == "action" and e["actionId"] == "seq-build-1"]), 1, "step 13 action entries")
        c.ledger(w)  # step 14: transactions only, sum == treasuryCents, INV-07, INV-08
    c.equivalent(ids[0], ids[1], "step 15: the two sequence worlds")


@check("H-STOP", "SIGTERM stops the whole process group within 10 s (D-4)", budget=60, managed=True)
def h_stop(c):
    c.mgr.stop()
    truth(c.mgr.stops, "the product was not running")
    slow = [(round(t, 1), f) for t, f in c.mgr.stops if f or t > STOP_LIMIT]
    truth(not slow, f"the process group did not exit within {STOP_LIMIT:g}s of SIGTERM (had to be killed)", slow)
    c.note = f"stopped in {max(t for t, _ in c.mgr.stops):.1f}s"


# ---------------------------------------------------------------- runner

def run(c, api, selected, budget, dead, manage, results):
    t_end, hung = time.monotonic() + budget, False
    for ch in selected:
        t0 = time.monotonic()
        status, why = "PASS", "ok"
        c.note = ""
        left = t_end - t0
        try:
            if ch["managed"] and not manage:
                raise NotRun("needs --manage (runs the citymesh.json commands)")
            if dead and ch["id"] != "H-MANIFEST":
                raise Fail(dead)
            if left <= 0:
                raise Fail("overall time budget used up before this check")
            if hung:
                api.deadline = time.monotonic() + 10
                try:
                    api.request("GET", "/api/v1/worlds")
                except Fail as e:
                    raise Fail(f"server is not answering ({e})") from None
                hung = False
            api.deadline = time.monotonic() + min(ch["budget"], left)
            ch["fn"](c)
            why = c.note or "ok"
        except NotRun as e:
            status, why = "NOT RUN", str(e)
        except Fail as e:
            status, why = "FAIL", str(e)
            hung = isinstance(e, (Hung, Down))
        except (KeyError, TypeError, IndexError, AttributeError, ValueError) as e:
            status, why = "FAIL", f"malformed response ({type(e).__name__}: {e})"
        except Exception as e:  # noqa: BLE001  keep running the remaining checks
            status, why = "FAIL", f"unexpected {type(e).__name__}: {e}"
        finally:
            api.deadline = None
        why = " ".join(str(why).split())
        secs = time.monotonic() - t0
        results.append({"id": ch["id"], "status": status, "reason": why, "seconds": round(secs, 2)})
        print(f"{status} {ch['id']} {trunc(why, 600)}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="CityMesh public acceptance check")
    ap.add_argument("--base-url", help="URL of the running product (default http://127.0.0.1:8080)")
    ap.add_argument("--manage", action="store_true", help="start the manifest's start command itself")
    ap.add_argument("--setup", action="store_true", help="with --manage: run the manifest's setup command first")
    ap.add_argument("--only", action="append", help="comma-separated check ids")
    ap.add_argument("--json", metavar="FILE", help="also write the results as JSON")
    ap.add_argument("--list", action="store_true", help="list the checks and exit")
    ap.add_argument("--request-timeout", type=float, default=120, help="seconds per request (default 120)")
    ap.add_argument("--budget", type=float, default=3600, help="overall seconds for all checks (default 3600)")
    ap.add_argument("--project", metavar="DIR",
                    help="directory with citymesh.json, where its commands run (default: the repository root)")
    ap.add_argument("--allow-remote", action="store_true", help="allow a non-loopback --base-url")
    args = ap.parse_args(argv)
    if args.list:
        for ch in CHECKS:
            print(f"{ch['id']:20} {'[--manage] ' if ch['managed'] else ''}{ch['doc']}")
        return 0
    selected = CHECKS
    if args.only:
        want = [x.strip() for a in args.only for x in a.split(",") if x.strip()]
        bad = [x for x in want if x not in {ch["id"] for ch in CHECKS}]
        if bad:
            print(f"unknown check id(s): {', '.join(bad)} (see --list)", file=sys.stderr)
            return 2
        selected = [ch for ch in CHECKS if ch["id"] in want]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    project = os.path.abspath(args.project) if args.project else root
    mgr, merr, manifest = None, "", None
    if args.manage:
        if args.base_url:
            print("use either --manage or --base-url", file=sys.stderr)
            return 2
        try:
            manifest = load_manifest(project)
            mgr = Managed(project, manifest)
            base = mgr.base
        except Fail as e:
            merr, base = str(e), "http://127.0.0.1:9"
        except OSError as e:
            print(f"--manage: cannot prepare the temporary directory or port: {e}", file=sys.stderr)
            return 2
    else:
        base = args.base_url or "http://127.0.0.1:8080"
        u = urllib.parse.urlsplit(base)
        if u.scheme not in ("http", "https") or not u.hostname:
            print(f"bad --base-url: {base}", file=sys.stderr)
            return 2
        try:
            loop = u.hostname == "localhost" or ipaddress.ip_address(u.hostname).is_loopback
        except ValueError:
            loop = False
        if not loop and not args.allow_remote:
            print(f"{base} is not a loopback address; pass --allow-remote to check it anyway", file=sys.stderr)
            return 2
    api = Api(base, args.request_timeout)
    c = C(api, root, mgr)
    c.manifest_error = merr
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    t0, results, code = time.monotonic(), [], None
    try:
        dead = f"no valid citymesh.json: {merr}" if merr else ""
        if mgr:
            try:
                if args.setup:
                    rc = mgr.run_setup()
                    if rc != 0:
                        raise Fail(f"the setup command exited with code {rc}")
                mgr.start()
            except Fail as e:
                dead = f"the product did not start: {e}"
        run(c, api, selected, args.budget, dead, bool(mgr or c.manifest_error), results)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        code = 130
    finally:
        if mgr:
            mgr.close()
    n = {k: sum(r["status"] == k for r in results) for k in ("PASS", "FAIL", "NOT RUN")}
    print(f"SUMMARY pass={n['PASS']} fail={n['FAIL']} not_run={n['NOT RUN']} total={len(results)} "
          f"seconds={time.monotonic() - t0:.0f}")
    if args.json:
        try:
            with open(args.json, "w", encoding="utf-8") as f:
                json.dump({"baseUrl": base, "interrupted": code == 130,
                           "summary": {"pass": n["PASS"], "fail": n["FAIL"], "notRun": n["NOT RUN"],
                                       "total": len(results)}, "results": results}, f, indent=2)
        except (OSError, ValueError) as e:
            print(f"could not write --json file {args.json}: {e}", file=sys.stderr)
    if code is not None:
        return code
    return 0 if results and n["FAIL"] == 0 and n["NOT RUN"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
