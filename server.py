"""Local HTTP adapter and atomic request store."""

import json
import os
import re
import signal
import sqlite3
import traceback
import uuid
from contextlib import closing
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from city import City, CATALOG, metric
from districts import catalog_entries
from planning import compare, search
from rules import Error, check, fields, number, command

ROOT = Path(__file__).parent
BASE = "/api/v1/worlds"
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/blocks.js": ("blocks.js", "text/javascript"),
    "/map.js": ("map.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    **{
        f"/practice/{name}.json": (f"practice/{name}.json", "application/json")
        for name in (
            "epidemic",
            "strike",
            "productivity",
            "destruction",
            "construction_delay",
            "compound",
        )
    },
    "/dry.json": ("fixtures/scenarios/example-dry-season.json", "application/json"),
    "/demo.mp4": ("demo.mp4", "video/mp4"),
}


def dump(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False)


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS worlds(id TEXT PRIMARY KEY, state TEXT);
        CREATE TABLE IF NOT EXISTS metrics(id TEXT, tick INTEGER, data TEXT, PRIMARY KEY(id,tick));
        CREATE TABLE IF NOT EXISTS history(id TEXT, seq INTEGER, kind TEXT, data TEXT, PRIMARY KEY(id,seq));
        CREATE INDEX IF NOT EXISTS filtered ON history(id,kind,seq);
        CREATE TABLE IF NOT EXISTS replay(id TEXT, key TEXT, body TEXT, response TEXT, PRIMARY KEY(id,key));
        """)


def invalid(value):
    raise ValueError("Invalid JSON constant")


def parse(raw):
    try:
        body = json.loads(raw.decode(), parse_constant=invalid)
        dump(body).encode()
        return body
    except (ValueError, RecursionError):
        raise Error(message="Malformed JSON")


def page(header, key, rows, encoded):
    # Only rows produced by dump() enter these tables. Reuse their exact JSON.
    if encoded:
        return (dump(header)[:-1] + ',"' + key + '":[' + ",".join(rows) + "]}").encode()
    return dict(**header, **{key: [json.loads(row) for row in rows]})


def read(db, s, route, query, encoded=False):
    wid = s["worldId"]
    q = parse_qs(query, keep_blank_values=True)

    def param(k, default):
        if k not in q:
            return default
        check(len(q[k]) == 1 and re.fullmatch("[0-9]+", q[k][0]) and len(q[k][0]) <= 20)
        return number(int(q[k][0]))

    if route == "metrics":
        end = param("toTick", s["tick"])
        start = param("fromTick", max(0, end - 99))
        check(start <= end <= s["tick"] and end - start < 1000)
        rows = db.execute(
            "SELECT data FROM metrics WHERE id=? AND tick BETWEEN ? AND ? ORDER BY tick",
            (wid, start, end),
        )
        return page(
            dict(worldId=wid, fromTick=start, toTick=end),
            "points",
            (row[0] for row in rows),
            encoded,
        )
    if route == "history":
        limit = number(param("limit", 100), 1, 1000)
        sql = "SELECT seq,data FROM history WHERE id=? AND seq>?"
        args = [wid, param("afterSeq", 0)]
        if "kind" in q:
            check(
                len(q["kind"]) == 1
                and q["kind"][0] in ("transaction", "action", "event", "notice")
            )
            sql += " AND kind=?"
            args.append(q["kind"][0])
        rows = db.execute(sql + " ORDER BY seq LIMIT ?", (*args, limit + 1))
        entries = list(rows)
        cursor = entries[limit - 1][0] if len(entries) > limit else None
        return page(
            dict(worldId=wid, nextAfterSeq=cursor),
            "entries",
            (row[1] for row in entries[:limit]),
            encoded,
        )
    if route == "catalog":
        return dict(CATALOG, buildings=list(catalog_entries(s["extensions"]).values()))
    if route == "":
        return s
    raise Error(404, "not_found", "Unknown route")


def apply(db, city, body, event, preview=None):
    wid = city.s["worldId"]
    key = command(body, event)
    row = (preview or {}).get(key) or db.execute(
        "SELECT body,response FROM replay WHERE id=? AND key=?", (wid, key)
    ).fetchone()
    if row:
        if row[0] != dump(body):
            raise Error(
                409,
                "idempotency_conflict",
                "This key already identifies another request",
            )
        return dict(**json.loads(row[1]), replayed=True)
    response = city.event(body) if event else city.action(body)
    pair = dump(body), dump(response)
    if preview is None:
        db.execute("INSERT INTO replay VALUES(?,?,?,?)", (wid, key, *pair))
    else:
        preview[key] = pair
    return dict(**response, replayed=False)


def current(s, b):
    if number(b["expectedTick"]) != s["tick"]:
        raise Error(
            409, "tick_conflict", "The day changed. Reopen the city and try again."
        )
    if "expectedSeq" in b and number(b["expectedSeq"]) != s["extensions"]["seq"]:
        raise Error(
            409,
            "revision_conflict",
            "Another decision changed this city. Refresh and compare again.",
        )


def forecast(db, s, b):
    fields(b, "ticks actions expectedTick", "expectedSeq")
    days = number(b["ticks"], 1, 365)
    check(isinstance(b["actions"], list) and len(b["actions"]) <= 30)
    current(s, b)

    sim = City(deepcopy(s))
    pending = {}
    for action in b["actions"]:
        apply(db, sim, action, False, pending)
    return compare(s, sim, days)


def scenario_preview(db, b, state=None):
    if state is None:
        fields(b, "world items ticks")
        state = City.create(b["world"], "preview").s
    else:
        fields(b, "items ticks expectedTick", "expectedSeq")
        current(state, b)
    days = number(b["ticks"], 1, 10000)
    check(isinstance(b["items"], list))
    sim = City(deepcopy(state))
    pending = {}
    boundaries = set()
    schedule = []
    for event in b["items"]:
        receipt = apply(db, sim, event, True, pending)
        boundaries.update((receipt["startTick"], receipt["endTick"] + 1))
        schedule.append(receipt)
    return dict(compare(state, sim, days, boundaries), schedule=schedule)


def fork(db, s, b):
    fields(b, "name expectedTick expectedSeq")
    current(s, b)
    check(isinstance(b["name"], str) and 1 <= len(b["name"]) <= 80)
    old = s["worldId"]
    new = uuid.uuid4().hex
    state = dict(s, worldId=new, name=b["name"])
    db.execute("INSERT INTO worlds VALUES(?,?)", (new, dump(state)))
    for table, columns in [
        ("history", "seq,kind,data"),
        ("metrics", "tick,data"),
        ("replay", "key,body,response"),
    ]:
        db.execute(
            f"INSERT INTO {table} SELECT ?,{columns} FROM {table} WHERE id=?",
            (new, old),
        )
    return state


def handle(db, method, url, raw=b"", encoded=False):
    if len(raw) > 65536:
        raise Error(413, "payload_too_large", "Body exceeds 65536 bytes")
    path, query = urlsplit(url).path, urlsplit(url).query
    if method == "POST" and path == "/api/v1/scenarios/preview":
        db.execute("BEGIN")
        return 200, scenario_preview(db, parse(raw))
    new_scenario = method == "POST" and path == "/api/v1/scenarios"
    if new_scenario:
        path = BASE
    match = re.fullmatch(BASE + r"(?:/([A-Za-z0-9_-]{1,64})(?:/([a-z]+))?)?", path)
    if not match:
        raise Error(404, "not_found", "Unknown route")
    wid, route = match.groups()
    db.execute(
        "BEGIN IMMEDIATE"
        if method == "POST" and route not in ("forecast", "preview", "search")
        else "BEGIN"
    )
    if wid:
        row = db.execute("SELECT state FROM worlds WHERE id=?", (wid,)).fetchone()
        if not row:
            raise Error(404, "not_found", "Unknown world")
        city = City(json.loads(row[0]))
    if method == "GET":
        if wid:
            return 200, read(db, city.s, route or "", query, encoded)
        rows = db.execute("SELECT state FROM worlds ORDER BY rowid")
        return 200, dict(
            worlds=[
                {k: s[k] for k in ("worldId", "name", "tick", "population")}
                for s in (json.loads(row[0]) for row in rows)
            ]
        )
    if method != "POST" or (
        wid
        and route
        not in (
            "advance",
            "events",
            "actions",
            "forecast",
            "scenario",
            "plan",
            "search",
            "preview",
            "fork",
        )
    ):
        raise Error(404, "not_found", "Unknown route")

    b = parse(raw)
    status, response, ticks = 201, None, 0
    if not wid:
        wid = uuid.uuid4().hex
        if new_scenario:
            fields(b, "world items")
            check(isinstance(b["items"], list))
        city = City.create(b["world"] if new_scenario else b, wid)
        db.execute("INSERT INTO worlds VALUES(?,?)", (wid, ""))
        if new_scenario:
            for item in b["items"]:
                apply(db, city, item, True)
    elif route == "advance":
        fields(b, "ticks", "expectedTick")
        ticks = number(b["ticks"], 1, 1000)
        if number(b.get("expectedTick", city.s["tick"])) != city.s["tick"]:
            raise Error(409, "tick_conflict", "Refresh to see the latest day")
        status = 200
    elif route == "forecast":
        return 200, forecast(db, city.s, b)
    elif route == "preview":
        return 200, scenario_preview(db, b, city.s)
    elif route == "fork":
        return 201, fork(db, city.s, b)
    elif route == "search":
        check(isinstance(b, dict) and "expectedTick" in b)
        current(city.s, b)
        return 200, search(city.s, b)
    elif route in ("scenario", "plan"):
        fields(b, "items expectedTick", "expectedSeq")
        check(isinstance(b["items"], list))
        current(city.s, b)
        for item in b["items"]:
            apply(db, city, item, route == "scenario")
        status = 200
    else:
        response = apply(db, city, b, route == "events")
        if response["replayed"]:
            return 200, dict(**response, state=city.s)

    def snapshot():
        db.execute(
            "INSERT OR REPLACE INTO metrics VALUES(?,?,?)",
            (wid, city.s["tick"], dump(metric(city.s))),
        )

    if not ticks:
        snapshot()
    for _ in range(ticks):
        city.day()
        snapshot()
    db.executemany(
        "INSERT INTO history VALUES(?,?,?,?)",
        ((wid, entry["seq"], entry["kind"], dump(entry)) for entry in city.log),
    )
    db.execute("UPDATE worlds SET state=? WHERE id=?", (dump(city.s), wid))
    return status, dict(**response, state=city.s) if response else city.s


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data, mime="application/json"):
        self.send_response(status)
        self.send_header(
            "Content-Type",
            mime if mime.startswith("video/") else mime + "; charset=utf-8",
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        try:
            size = self.headers.get("Content-Length", "0")
            check(size.isascii() and size.isdigit() and len(size) < 20)
            if int(size) > 65536:
                raise Error(413, "payload_too_large", "Body exceeds 65536 bytes")
            raw = self.rfile.read(int(size))
            path = self.path.split("?")[0]
            if self.command == "GET" and path == "/api/v1/presets":
                configs = [
                    json.loads(p.read_text(encoding="utf-8"))
                    for p in (ROOT / "fixtures" / "worlds").glob("*.json")
                ]
                return self.respond(
                    200,
                    dump(
                        sorted(configs, key=lambda c: c["initialPopulation"])
                    ).encode(),
                )
            if self.command == "GET" and path in STATIC:
                file, mime = STATIC[path]
                return self.respond(200, (ROOT / file).read_bytes(), mime)
            if self.command == "GET" and path == "/health/ready":
                return self.respond(200, b'{"status":"ready"}')
            with closing(sqlite3.connect(self.server.database, timeout=90)) as db, db:
                status, result = handle(db, self.command, self.path, raw, encoded=True)
                data = result if isinstance(result, bytes) else dump(result).encode()
        except Error as e:
            status, data = (
                e.status,
                dump(dict(error=dict(code=e.code, message=e.message))).encode(),
            )
        except Exception:
            traceback.print_exc()
            status, data = (
                500,
                b'{"error":{"code":"internal_error","message":"Server error"}}',
            )
        self.respond(status, data)

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = dispatch


class Server(ThreadingHTTPServer):
    request_queue_size = 128


if __name__ == "__main__":
    database = Path(os.getenv("CITYMESH_DATA_DIR", ROOT / "data")) / "city.sqlite"
    initialize(database)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, lambda *_: exit(0))
    with Server(("127.0.0.1", int(os.getenv("PORT", "8080"))), Handler) as server:
        server.database = database
        print(f"CityMesh at http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
