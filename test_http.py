"""Loopback tests using the actual HTTP adapter and a temporary database."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from server import BASE, Server, Handler, initialize
from test_city import CONFIG, BUILD, CUT
from scenario import execute, inspect_events


class HTTP(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.database = Path(directory.name) / "city.sqlite"
        initialize(self.server.database)
        thread = threading.Thread(
            target=self.server.serve_forever, args=(0.05,), daemon=True
        )
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.world = BASE + "/" + self.request(BASE, CONFIG)[1]["worldId"]

    def request(self, path, body=None):
        client = HTTPConnection(*self.server.server_address, timeout=15)
        try:
            raw = (
                body
                if isinstance(body, bytes) or body is None
                else json.dumps(body).encode()
            )
            client.request(
                "POST" if raw is not None else "GET",
                path,
                raw,
                {"Content-Type": "application/json"},
            )
            response = client.getresponse()
            self.assertIn("application/json", response.getheader("Content-Type"))
            return response.status, json.loads(response.read())
        finally:
            client.close()

    def test_error_precedence_and_boundaries(self):
        w = self.world
        before = self.request(w)
        for path, raw, status, code in [
            ("/unknown", b" " * 65537, 413, "payload_too_large"),
            ("/unknown", b"?", 404, "not_found"),
            (w + "/actions", b'{"type":NaN}', 400, "invalid_request"),
            (w + "/events", b"\xff", 400, "invalid_request"),
            (w + "/advance", dict(ticks=1.2), 400, "invalid_request"),
            (w + "/metrics?fromTick=-1", None, 400, "invalid_request"),
            (w + "/history?limit=0", None, 400, "invalid_request"),
            (w + "/advance", dict(ticks=1, expectedTick=1), 409, "tick_conflict"),
            (
                w + "/actions",
                dict(BUILD, params=dict(buildingType="bad")),
                422,
                "invalid_action",
            ),
        ]:
            actual, body = self.request(path, raw)
            self.assertEqual((actual, body["error"]["code"]), (status, code))
        self.assertEqual(before, self.request(w))
        self.assertEqual(
            200, self.request(w + "/advance", b'{"ticks":1}'.ljust(65536))[0]
        )

    def test_scenario_file_end_to_end(self):
        file = json.loads(
            Path("fixtures/scenarios/example-dry-season.json").read_text()
        )
        port = self.server.server_port
        preview = execute(file, port)
        self.assertEqual(len(self.request(BASE)[1]["worlds"]), 1)
        result = execute(file, port, run=True)
        self.assertEqual(result["verifiedDays"], 90)
        self.assertEqual(result["comparison"], preview["comparison"])
        self.assertEqual(result["comparison"]["plan"]["networks"]["water"]["days"], 28)
        del file["world"]
        file["runTicks"] = 1001
        resumed = execute(file, port, self.world.split("/")[-1], True)
        self.assertEqual(resumed["verifiedDays"], 1001)
        with self.assertRaisesRegex(ValueError, "idempotency_conflict"):
            execute(file, port, self.world.split("/")[-1], True)

    def test_concurrent_writes_have_one_winner(self):
        w = self.world
        with ThreadPoolExecutor(12) as pool:
            for path, body, ok, retry in [
                ("/actions", BUILD, 201, 200),
                ("/events", CUT, 201, 200),
                ("/advance", dict(ticks=3, expectedTick=0), 200, 409),
            ]:
                responses = list(
                    pool.map(lambda _: self.request(w + path, body), range(12))
                )
                self.assertCountEqual([r[0] for r in responses], [ok] + [retry] * 11)
                if ok == 201:
                    self.assertEqual(11, sum(r[1]["replayed"] for r in responses))
        self.assertEqual(3, self.request(w)[1]["tick"])
        for kind in ["action", "event"]:
            page = self.request(w + "/history?limit=1&kind=" + kind)[1]
            self.assertEqual(len(page["entries"]), 1)
            self.assertIsNone(page["nextAfterSeq"])

    def test_mixed_requests_match_a_serial_execution(self):
        """Reconstruct the winning interleaving from its committed action ticks."""
        w = self.world
        twin = BASE + "/" + self.request(BASE, CONFIG)[1]["worldId"]
        actions = {
            str(i): dict(
                actionId=str(i),
                type="set_tax_rate",
                params=dict(taxRateBasisPoints=100 * i),
            )
            for i in range(1, 7)
        }
        barrier = threading.Barrier(12, timeout=10)

        def post(item):
            barrier.wait()
            return self.request(w + item[0], item[1])[0]

        jobs = [("/actions", a) for a in actions.values()]
        jobs += [("/advance", dict(ticks=3))] * 6
        with ThreadPoolExecutor(12) as pool:
            self.assertCountEqual(pool.map(post, jobs), [201] * 6 + [200] * 6)

        history = self.request(w + "/history")[1]["entries"]
        tick = 0
        for row in history:
            if row["kind"] != "action":
                continue
            if row["tick"] > tick:
                self.request(twin + "/advance", dict(ticks=row["tick"] - tick))
                tick = row["tick"]
            self.assertEqual(
                201, self.request(twin + "/actions", actions.pop(row["actionId"]))[0]
            )
        self.assertFalse(actions)
        if tick < 18:
            self.request(twin + "/advance", dict(ticks=18 - tick))
        for route in ("", "/metrics", "/history"):
            winner = self.request(w + route)[1]
            serial = self.request(twin + route)[1]
            self.assertEqual(winner, serial | dict(worldId=winner["worldId"]))

    def test_practice_files_and_standard_event_endpoint(self):
        port = self.server.server_port
        for name in ("heat", "aid"):
            file = json.loads(Path(f"practice/{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(inspect_events(file)["missing"], [])
            self.assertEqual(inspect_events(file)["reviewSchemas"], [])
            config = file.get(
                "world", CONFIG | dict(initialTreasuryCents=0, taxRateBasisPoints=0)
            )
            w = BASE + "/" + self.request(BASE, config)[1]["worldId"]
            target = None
            if "world" not in file:
                target = self.request(BASE, config)[1]["worldId"]
                for route in (w, BASE + "/" + target):
                    self.request(route + "/advance", dict(ticks=4))
            start = self.request(w)[1]["tick"]
            before = self.request(BASE)
            preview = execute(file, port, target)
            self.assertEqual(before, self.request(BASE))
            result = execute(file, port, target, True)
            self.assertEqual(preview["comparison"], result["comparison"])
            self.assertEqual(result["verifiedDays"], 35)
            self.assertGreater(result["verifiedTransactions"], 0)
            for item in file["events"]:
                body = dict(item["event"], startTick=start + item["offsetTicks"])
                self.assertEqual(self.request(w + "/events", body)[0], 201)
                self.assertTrue(self.request(w + "/events", body)[1]["replayed"])
                conflict = dict(body, startTick=body["startTick"] + 1)
                self.assertEqual(self.request(w + "/events", conflict)[0], 409)
            self.request(w + "/advance", dict(ticks=35))
            for suffix in ("", "/metrics", "/history"):
                actual = self.request(w + suffix)[1]
                twin = self.request(BASE + "/" + result["worldId"] + suffix)[1]
                self.assertEqual(actual, twin | dict(worldId=actual["worldId"]))
            points = self.request(w + "/metrics")[1]["points"]
            for phase in result["comparison"]["plan"]["periods"]:
                days = points[phase["first"] : phase["last"] + 1]
                self.assertEqual(
                    phase["importCents"],
                    sum(p["extensions"]["daily"]["importCents"] for p in days),
                )
                self.assertEqual(phase["treasuryCents"], days[-1]["treasuryCents"])
            if name == "heat":
                power = points[8]["resources"]["electricity"]
                self.assertEqual(
                    power["demand"], 10000 * 16333 // 10000 * 11234 // 10000
                )
                self.assertEqual(power["importPricePer1000Cents"], 22500)
                self.assertEqual(points[5]["resources"]["water"]["demand"], 210000)
                self.assertEqual(
                    points[17]["resources"]["water"]["demand"],
                    points[16]["population"] * 120,
                )
            else:
                grants = [
                    p["tick"]
                    for p in points
                    if p["extensions"].get("daily", {}).get("grantCents")
                ]
                self.assertEqual(grants, [7, 8, 9, 10, 11])
                self.assertFalse(points[6]["extensions"]["upkeepPaid"])
                self.assertTrue(points[7]["extensions"]["upkeepPaid"])
                self.assertEqual(
                    points[8]["resources"]["water"]["productionCapacity"], 0
                )
                self.assertEqual(points[9]["resources"]["water"]["importLimit"], 0)

    def test_disruption_files_match_preview_and_cash_ledger(self):
        for key in (
            "epidemic",
            "strike",
            "productivity",
            "destruction",
            "construction_delay",
            "compound",
        ):
            with self.subTest(scenario=key):
                path = f"/practice/{key}.json"
                status, file = self.request(path)
                self.assertEqual(status, 200)
                report = inspect_events(file)
                self.assertEqual(report["missing"] + report["reviewSchemas"], [])
                actual = execute(file, self.server.server_port, run=True)
                self.assertEqual(actual["verifiedDays"], 30)
                self.assertEqual(actual["matchedSamples"], 30)
                self.assertGreater(actual["verifiedTransactions"], 0)
                if key == "compound":
                    periods = actual["comparison"]["plan"]["periods"]
                    self.assertEqual(sum(p["stoppedDays"] for p in periods), 4)
                    self.assertGreater(sum(p["absentDays"] for p in periods), 0)
                    self.assertGreater(sum(p["strikeDays"] for p in periods), 0)
