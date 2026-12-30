import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from rules import Error, MAX
from server import BASE, handle, initialize

CONFIG = dict(
    name="Twin",
    seed=2002,
    randomEvents=False,
    initialPopulation=1000,
    initialTreasuryCents=20000000,
    taxRateBasisPoints=1000,
)
BUILD = dict(actionId="one", type="build", params=dict(buildingType="water_works"))
SAVE = dict(actionId="two", type="conservation", params=dict(enabled=True))
CUT = dict(
    eventId="cut",
    type="supply_shock",
    durationTicks=15,
    params=dict(
        resource="electricity", productionFactorBasisPoints=0, importFactorBasisPoints=0
    ),
)


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "city.sqlite"
        initialize(self.path)

    def call(self, route="", body=None):
        raw = b"" if body is None else json.dumps(body).encode()
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            path = route if route.startswith("/api/") else BASE + route
            return handle(db, "GET" if body is None else "POST", path, raw)

    def world(self, **kwargs):
        status, data = self.call("", CONFIG | kwargs)
        self.assertEqual(status, 201)
        return "/" + data["worldId"]

    def get(self, route, body=None):
        return self.call(route, body)[1]

    def reject(self, code, route, body=None):
        with self.assertRaises(Error) as err:
            self.call(route, body)
        self.assertEqual(err.exception.code, code)

    def snapshot(self, w):
        return [
            self.get(w + r) for r in ("", "/metrics?fromTick=0", "/history?limit=1000")
        ]

    def test_invalid_atomicity_precedence_and_replay(self):
        w = self.world()
        before = self.snapshot(w)
        self.reject("not_found", "/missing/actions", {})
        self.reject("payload_too_large", "/missing/actions", "a" * 65537)
        self.reject("invalid_request", w + "/advance", {"ticks": True})
        self.reject("invalid_request", w + "/history?kind=no")
        self.reject("tick_conflict", w + "/advance", dict(ticks=1, expectedTick=1))
        self.reject(
            "invalid_action",
            w + "/plan",
            dict(
                expectedTick=0,
                items=[
                    BUILD,
                    dict(
                        actionId="oops",
                        type="build",
                        params=dict(buildingType="castle"),
                    ),
                ],
            ),
        )
        self.assertEqual(before, self.snapshot(w))
        body = dict(BUILD, extensions=dict(z=3, a=False))
        first = self.get(w + "/actions", body)
        now = self.get(w + "/advance", dict(ticks=5))
        initialize(self.path)
        second = self.get(w + "/actions", dict(BUILD, extensions=dict(a=False, z=3)))
        self.assertEqual(first | dict(replayed=True, state=now), second)
        self.reject(
            "idempotency_conflict",
            w + "/actions",
            dict(BUILD, extensions=dict(a=0, z=3)),
        )
        self.reject("invalid_request", w + "/actions", dict(BUILD, unknown=3))
        self.assertEqual(self.get(w), now)

    def test_concurrent_commands(self):
        w = self.world()
        with ThreadPoolExecutor(10) as pool:
            for path, body in [("/actions", BUILD), ("/events", CUT)]:
                results = list(pool.map(lambda _: self.call(w + path, body), range(12)))
                self.assertEqual(sum(status == 201 for status, _ in results), 1)
                self.assertEqual(sum(r["replayed"] for _, r in results), 11)
            list(
                pool.map(lambda _: self.call(w + "/advance", dict(ticks=2)), range(10))
            )
        self.assertEqual(self.get(w)["tick"], 20)
        self.assertEqual(self.get(w)["buildings"]["built"]["water_works"], 1)

    def test_underfunded_metropolis_cannot_buy_full_scale_plant(self):
        w = self.world(initialPopulation=100000)
        before = self.snapshot(w)
        self.reject("insufficient_funds", w + "/actions", BUILD)
        self.assertEqual(before, self.snapshot(w))

    def test_zero_funds_and_rejected_key(self):
        w = self.world(initialTreasuryCents=0)
        self.assertEqual(self.get(w + "/history")["entries"], [])
        self.reject("insufficient_funds", w + "/actions", BUILD)
        self.assertFalse(
            self.get(w + "/advance", dict(ticks=1))["extensions"]["upkeepPaid"]
        )
        self.assertEqual(self.call(w + "/actions", dict(SAVE, actionId="one"))[0], 201)

    def test_shock_order_floor_and_recovery(self):
        w = self.world()
        base = self.get(w)["resources"]["electricity"]["productionCapacity"]
        expected = base
        for i, f in enumerate([3333, 5555, 7777]):
            body = dict(
                CUT,
                eventId=str(i),
                startTick=2,
                durationTicks=2,
                params=dict(CUT["params"], productionFactorBasisPoints=f),
            )
            self.get(w + "/events", body)
            expected = expected * f // 10000
        self.get(w + "/advance", dict(ticks=4))
        self.assertEqual(
            [
                p["resources"]["electricity"]["productionCapacity"]
                for p in self.get(w + "/metrics")["points"]
            ],
            [base, base, expected, expected, base],
        )
        self.assertTrue(self.get(w + "/events", body)["replayed"])

    def test_bad_scenario_leaves_no_new_world(self):
        request = dict(
            world=CONFIG, items=[CUT, dict(CUT, eventId="past", type="unknown")]
        )
        self.reject("unsupported", "/api/v1/scenarios", request)
        self.assertEqual(self.get("")["worlds"], [])
        state = self.get("/api/v1/scenarios", dict(world=CONFIG, items=[CUT]))
        self.assertEqual(len(state["activeEvents"]), 1)

    def test_forecast_uses_the_same_replay_rules_as_commit(self):
        w = self.world()
        self.get(w + "/actions", BUILD)
        other = dict(BUILD, actionId="another")
        actions = [BUILD, other, other]
        before = self.snapshot(w)
        forecast = self.get(
            w + "/forecast", dict(actions=actions, ticks=12, expectedTick=0)
        )
        self.assertEqual(self.snapshot(w), before)
        self.get(w + "/plan", dict(items=actions, expectedTick=0))
        live = self.get(w + "/advance", dict(ticks=12))
        self.assertEqual(forecast["plan"][-1]["treasuryCents"], live["treasuryCents"])
        self.reject(
            "idempotency_conflict",
            w + "/forecast",
            dict(ticks=1, actions=[dict(SAVE, actionId="one")], expectedTick=12),
        )

    def test_same_day_stale_plan(self):
        w = self.world()
        seq = self.get(w)["extensions"]["seq"]
        self.get(w + "/actions", SAVE)
        before = self.snapshot(w)
        self.reject(
            "revision_conflict",
            w + "/plan",
            dict(expectedTick=0, expectedSeq=seq, items=[BUILD]),
        )
        self.assertEqual(before, self.snapshot(w))

    def test_extremes(self):
        w = self.world(initialPopulation=1, initialTreasuryCents=10**15, seed=2**32 - 1)
        for i in range(18):
            self.get(
                w + "/events",
                dict(
                    type="import_price_shock",
                    eventId=str(i),
                    params=dict(resource="goods", priceFactorBasisPoints=100000),
                ),
            )
        s = self.get(w + "/advance", dict(ticks=1))
        self.assertEqual(s["resources"]["goods"]["importPricePer1000Cents"], MAX)
        self.assertTrue(all(r["demand"] > 0 for r in s["resources"].values()))

    def test_dry_season_forecast_matches_actual_and_has_no_side_effects(self):
        f = json.loads(Path("fixtures/scenarios/example-dry-season.json").read_text())
        w = self.world(**f["world"])
        items = [dict(e["event"], startTick=e["offsetTicks"]) for e in f["events"]]
        scheduled = self.get(w + "/scenario", dict(items=items, expectedTick=0))
        self.assertEqual(
            scheduled, self.get(w + "/scenario", dict(items=items, expectedTick=0))
        )
        before = self.snapshot(w)
        out = self.get(
            w + "/forecast", dict(ticks=30, expectedTick=0, actions=[BUILD, SAVE])
        )
        self.assertEqual(before, self.snapshot(w))
        self.assertLess(
            sum(p["coverage"] < 10000 for p in out["plan"]),
            sum(p["coverage"] < 10000 for p in out["baseline"]),
        )
        self.get(w + "/plan", dict(items=[BUILD, SAVE], expectedTick=0))
        self.get(w + "/advance", dict(ticks=30))
        points = self.get(w + "/metrics")["points"]
        self.assertEqual(points[25]["population"] - points[24]["population"], 300)
        for actual, predicted in zip(points[1:], out["plan"], strict=True):
            self.assertEqual(
                predicted,
                {
                    k: (
                        actual[k]
                        if k != "coverage"
                        else min(actual["extensions"]["coverage"].values())
                    )
                    for k in predicted
                },
            )

    def test_search_winner_executes_on_isolated_copy(self):
        f = json.loads(Path("fixtures/scenarios/example-dry-season.json").read_text())
        w = self.world(**f["world"])
        items = [dict(i["event"], startTick=i["offsetTicks"]) for i in f["events"]]
        s = self.get(w + "/scenario", dict(items=items, expectedTick=0))
        rev = dict(expectedTick=0, expectedSeq=s["extensions"]["seq"])
        before = self.snapshot(w)
        result = self.get(
            w + "/search",
            dict(**rev, ticks=30, budgetCents=2000000, objective="reliability"),
        )
        self.assertEqual(result["evaluated"], 76)
        winner = result["choices"][0]
        self.assertEqual(winner["summary"]["shortageDays"], 0)
        self.assertLessEqual(winner["costCents"], 2000000)
        copy = self.get(w + "/fork", dict(**rev, name="Test plan"))
        other = "/" + copy["worldId"]
        self.assertEqual(list(self.history(w)), list(self.history(other)))
        self.assertTrue(self.get(other + "/events", items[0])["replayed"])
        actions = [dict(a, actionId=str(i)) for i, a in enumerate(winner["actions"])]
        self.get(other + "/plan", dict(**rev, items=actions))
        actual = self.get(other + "/advance", dict(ticks=30))
        self.assertEqual(actual["treasuryCents"], winner["summary"]["endingCents"])
        for p in self.get(other + "/metrics?fromTick=1")["points"]:
            for r in p["resources"].values():
                self.assertEqual(r["demand"], r["served"])
        self.assertEqual(before, self.snapshot(w))

    def test_reserve_cannot_create_stock_or_unbilled_imports(self):
        w = self.world()
        reserve = dict(
            type="set_reserve", actionId="r", params=dict(targetBasisPoints=10000)
        )
        self.get(w + "/actions", reserve)
        self.get(
            w + "/events",
            dict(
                eventId="more",
                type="demand_shock",
                durationTicks=10,
                params=dict(resource="water", demandFactorBasisPoints=16000),
            ),
        )
        self.get(w + "/advance", dict(ticks=40))
        bills = {}
        for e in self.history(w):
            if e.get("category") == "import":
                bills[e["tick"]] = bills.get(e["tick"], 0) - e["amountCents"]
        for p in self.get(w + "/metrics?fromTick=1")["points"]:
            charges = 0
            for r in p["resources"].values():
                self.assertEqual(
                    r["stockEnd"],
                    r["stockStart"] + r["produced"] + r["imported"] - r["served"],
                )
                self.assertLessEqual(r["imported"], r["importLimit"])
                self.assertTrue(0 <= r["stockEnd"] <= r["storageCapacity"])
                charges += (r["imported"] * r["importPricePer1000Cents"] + 999) // 1000
            self.assertEqual(charges, bills.get(p["tick"], 0))
            self.assertEqual(charges, p["extensions"]["daily"]["importCents"])

    def test_scenario_preview_and_event_cliff(self):
        request = dict(world=CONFIG, items=[CUT], ticks=30)
        data = self.get("/api/v1/scenarios/preview", request)
        self.assertEqual(self.get("")["worlds"], [])
        self.assertEqual(data["summary"]["plan"]["networks"]["electricity"]["last"], 15)
        w = (
            "/"
            + self.get("/api/v1/scenarios", dict(world=CONFIG, items=[CUT]))["worldId"]
        )
        self.get(w + "/advance", dict(ticks=30))
        pts = self.get(w + "/metrics?fromTick=1")["points"]
        self.assertEqual(
            [p["treasuryCents"] for p in pts],
            [p["treasuryCents"] for p in data["plan"]],
        )
        self.assertLess(
            data["summary"]["plan"]["taxCents"], data["summary"]["baseline"]["taxCents"]
        )
        self.assertEqual(pts[14]["extensions"]["daily"]["uptime"]["goods"], 0)
        self.assertEqual(pts[15]["extensions"]["daily"]["events"], [])
        self.assertGreater(pts[15]["resources"]["goods"]["produced"], 0)

    def test_encoded_pages_are_identical(self):
        w = self.world()
        self.get(w + "/events", CUT)
        self.get(w + "/advance", dict(ticks=16))
        for suffix in (
            "/metrics",
            "/history?limit=2",
            "/history?kind=event",
            "/history?afterSeq=500",
        ):
            with closing(sqlite3.connect(self.path)) as db:
                _, raw = handle(db, "GET", BASE + w + suffix, encoded=True)
                self.assertEqual(json.loads(raw), self.get(w + suffix))

    def test_project_scale_and_activation_in_all_fixtures(self):
        for path in Path("fixtures/worlds").glob("*.json"):
            config = json.loads(path.read_text())
            config["randomEvents"] = False
            n = config["initialPopulation"]
            w = self.world(**config)
            spec = next(
                b
                for b in self.get(w + "/catalog")["buildings"]
                if b["buildingType"] == "water_works"
            )
            self.assertEqual(spec["preferredOutput"], 72 * n)
            self.assertEqual(spec["costCents"], 800 * n)
            before = self.get(w)["resources"]["water"]["productionCapacity"]
            req = dict(
                actionId="batch",
                type="build_batch",
                params=dict(buildingType="water_works", quantity=2),
            )
            paid = self.get(w + "/actions", req)
            self.assertEqual(paid["transactions"][0]["amountCents"], -1600 * n)
            self.assertEqual(
                paid["state"]["buildings"]["underConstruction"]["water_works"], 2
            )
            self.assertTrue(self.get(w + "/actions", req)["replayed"])
            completed = self.get(w + "/advance", dict(ticks=4))
            self.assertEqual(
                completed["resources"]["water"]["productionCapacity"], before
            )
            self.assertEqual(completed["buildings"]["built"]["water_works"], 2)
            live = self.get(w + "/advance", dict(ticks=1))
            self.assertEqual(
                live["resources"]["water"]["productionCapacity"], before + 144 * n
            )

    def test_block_upgrade_pending_limit_and_forecast(self):
        w = self.world()
        pos = dict(x=7, y=8)
        plan = dict(
            type="build_batch",
            actionId="homes",
            params=dict(buildingType="housing", location=pos, quantity=2),
        )
        self.get(w + "/actions", plan)
        self.get(w + "/advance", dict(ticks=4))
        upgrade = dict(type="upgrade", actionId="retrofit", params=plan["params"])
        preview = self.get(
            w + "/forecast", dict(actions=[upgrade], ticks=3, expectedTick=4)
        )
        self.get(w + "/actions", upgrade)
        before = self.snapshot(w)
        self.reject("invalid_action", w + "/actions", dict(upgrade, actionId="repeat"))
        self.reject(
            "invalid_action",
            w + "/actions",
            dict(
                plan,
                actionId="water",
                params=dict(plan["params"], location=dict(x=3, y=10)),
            ),
        )
        self.reject(
            "invalid_request",
            w + "/actions",
            dict(plan, actionId="range", params=dict(plan["params"], quantity=101)),
        )
        self.assertEqual(self.snapshot(w), before)
        self.assertEqual(
            self.get(w + "/advance", dict(ticks=2))["housingCapacity"], 1700
        )
        initialize(self.path)
        city = self.get(w + "/advance", dict(ticks=1))
        self.assertEqual(city["housingCapacity"], 2000)
        self.assertEqual(city["treasuryCents"], preview["plan"][-1]["treasuryCents"])
        self.assertEqual(
            city["extensions"]["sites"]["7,8"]["housing"], dict(count=2, upgraded=2)
        )
        self.reject("invalid_action", w + "/actions", dict(upgrade, actionId="repeat"))

    def test_factory_location_changes_commuting_and_output(self):
        states = []
        for pos in [dict(x=9, y=7), dict(x=7, y=8)]:
            w = self.world()
            self.get(
                w + "/actions",
                dict(
                    actionId="works",
                    type="build",
                    params=dict(buildingType="factory", location=pos),
                ),
            )
            states.append(self.get(w + "/advance", dict(ticks=8)))
        foundry, greenfield = states
        self.assertGreater(
            foundry["resources"]["goods"]["productionCapacity"],
            greenfield["resources"]["goods"]["productionCapacity"],
        )
        self.assertGreater(
            foundry["extensions"]["commuters"], greenfield["extensions"]["commuters"]
        )
        self.assertGreater(
            foundry["extensions"]["households"]["transitCents"],
            greenfield["extensions"]["households"]["transitCents"],
        )

    def test_jobseeker_support_is_funded_and_changes_demand(self):
        outcomes = []
        for enabled in [False, True]:
            w = self.world(taxRateBasisPoints=3500)
            self.get(
                w + "/actions",
                dict(type="relief", actionId="support", params=dict(enabled=enabled)),
            )
            state = self.get(w + "/advance", dict(ticks=15))
            all_payments = list(self.history(w))
            self.assertEqual(
                sum(e.get("amountCents", 0) for e in all_payments),
                state["treasuryCents"],
            )
            daily = state["extensions"]["daily"]
            h = state["extensions"]["households"]
            self.assertEqual(
                h["netCents"],
                h["grossCents"] - daily["taxCents"] + daily["subsidyCents"],
            )
            self.assertEqual(
                daily["subsidyCents"], 400 * h["jobseekers"] if enabled else 0
            )
            self.assertEqual(
                h["netCents"] + h["uncoveredCents"],
                h["essentialsCents"] + h["disposableCents"],
            )
            outcomes.append(state)
        self.assertGreater(
            outcomes[1]["resources"]["goods"]["demand"],
            outcomes[0]["resources"]["goods"]["demand"],
        )

    def test_census_balances_after_migration(self):
        w = self.world()
        self.get(w + "/events", CUT)
        self.get(
            w + "/events",
            dict(
                type="population_influx",
                params=dict(people=123),
                eventId="in",
                startTick=16,
            ),
        )
        self.get(w + "/advance", dict(ticks=60))
        points = self.get(w + "/metrics")["points"]
        for p in points:
            x = p["extensions"]
            districts = x["districts"]
            for key, field in [
                ("jobs", "jobs"),
                ("residents", "population"),
                ("homes", "housingCapacity"),
                ("workforce", "labourForce"),
            ]:
                self.assertEqual(sum(d[key] for d in districts), p[field])
            for key in ("inbound", "outbound"):
                self.assertEqual(sum(d[key] for d in districts), x["commuters"])
            self.assertEqual(
                sum(d["local"] for d in districts) + x["commuters"], p["employed"]
            )
            for idx, d in enumerate(districts):
                self.assertEqual(
                    sum(r["workers"] for r in x["routes"] if r["origin"] == idx),
                    d["outbound"],
                )
                self.assertEqual(
                    sum(r["workers"] for r in x["routes"] if r["destination"] == idx),
                    d["inbound"],
                )
                self.assertLessEqual(d["local"] + d["inbound"], d["jobs"])
                self.assertLessEqual(d["local"] + d["outbound"], d["workforce"])
        self.assertLess(points[16]["extensions"]["daily"]["staffingBasisPoints"], 10000)

    def test_commuter_line_cost_ridership_replay_and_suspension(self):
        for funds in [300000, 20000000]:
            w = self.world(initialTreasuryCents=funds)
            route = max(self.get(w)["extensions"]["routes"], key=lambda r: r["workers"])
            a, b = route["origin"], route["destination"]
            req = dict(
                actionId="bus",
                type="open_line",
                params=dict(fromDistrict=a, toDistrict=b),
            )
            expected = self.get(
                w + "/forecast", dict(actions=[req], ticks=1, expectedTick=0)
            )
            sale = self.get(w + "/actions", req)
            self.assertEqual(sale["transactions"][0]["amountCents"], -300000)
            self.assertTrue(self.get(w + "/actions", req)["replayed"])
            self.reject(
                "invalid_action",
                w + "/actions",
                dict(
                    req, actionId="reverse", params=dict(fromDistrict=b, toDistrict=a)
                ),
            )
            state = self.get(w + "/advance", dict(ticks=1))
            self.assertEqual(
                state["treasuryCents"], expected["plan"][0]["treasuryCents"]
            )
            x = state["extensions"]
            h = x["households"]
            self.assertEqual(h["riders"], route["workers"] if funds > 300000 else 0)
            self.assertEqual(
                h["transitCents"], h["crossDistrict"] * 120 - h["riders"] * 80
            )
            self.assertEqual(x["daily"]["upkeepDueCents"], 39000)

    def history(self, w):
        seq = 0
        while True:
            page = self.get(w + f"/history?limit=500&afterSeq={seq}")
            for row in page["entries"]:
                seq += 1
                self.assertEqual(row["seq"], seq)
                yield row
            if page["nextAfterSeq"] is None:
                return
            self.assertEqual(seq, page["nextAfterSeq"])

    def test_invariants_restart_and_deterministic_batching(self):
        for rnd in [True, False]:
            a, b = [
                self.world(
                    name=name,
                    randomEvents=rnd,
                    initialPopulation=100000,
                    initialTreasuryCents=2000000000,
                )
                for name in ("A", "B")
            ]
            for w in [a, b]:
                self.get(w + "/events", CUT)
                self.get(w + "/actions", BUILD)
            self.get(a + "/advance", dict(ticks=1000))
            for _ in range(10):
                initialize(self.path)
                self.get(b + "/advance", dict(ticks=100))
            self.assertEqual(self.get(a) | dict(name="B", worldId=b[1:]), self.get(b))
            history = list(self.history(a))
            self.assertEqual(history, list(self.history(b)))
            self.assertEqual(any(e.get("source") == "random" for e in history), rnd)
            points = self.get(a + "/metrics?fromTick=1")["points"]
            self.assertEqual(points, self.get(b + "/metrics?fromTick=1")["points"])
            prev = self.get(a + "/metrics?toTick=0")["points"][0]
            balance = pos = 0
            for day, p in enumerate([prev] + points):
                self.assertEqual(day, p["tick"])
                self.assertLessEqual(p["employed"], min(p["labourForce"], p["jobs"]))
                self.assertLessEqual(p["labourForce"], p["population"])
                self.assertTrue(0 <= p["happinessBasisPoints"] <= 10000)
                self.assertEqual(p["debtCents"], 0)
                while pos < len(history) and history[pos]["tick"] == day:
                    balance += history[pos].get("amountCents", 0)
                    self.assertGreaterEqual(balance, 0)
                    pos += 1
                self.assertEqual(balance, p["treasuryCents"])
                for k, r in p["resources"].items():
                    for v in r.values():
                        if type(v) is int:
                            self.assertTrue(0 <= v <= MAX)
                    self.assertEqual(r["stockStart"], prev["resources"][k]["stockEnd"])
                    self.assertEqual(
                        r["stockEnd"],
                        r["stockStart"]
                        + r["produced"]
                        + r["imported"]
                        - r["served"]
                        - r["exported"],
                    )
                    for actual, cap in [
                        ("served", "demand"),
                        ("stockEnd", "storageCapacity"),
                        ("produced", "productionCapacity"),
                        ("imported", "importLimit"),
                    ]:
                        self.assertLessEqual(r[actual], r[cap])
                    if day:
                        self.assertGreater(r["demand"], 0)
                    if k == "electricity":
                        self.assertEqual(r["storageCapacity"], 0)
                        if 1 <= day <= 15:
                            self.assertEqual(
                                r["productionCapacity"] + r["importLimit"], 0
                            )
                prev = p

    def test_restart_twins_across_scales_and_seed_boundaries(self):
        for path in sorted(Path("fixtures/worlds").glob("*.json")):
            config = json.loads(path.read_text())
            for seed in (0, config["seed"], 2**32 - 1):
                with self.subTest(scale=path.stem, seed=seed):
                    settings = config | dict(seed=seed, randomEvents=True)
                    a = self.world(**settings)
                    b = self.world(**(settings | dict(name="Control")))
                    for w in (a, b):
                        self.get(w + "/actions", BUILD)
                        self.get(w + "/events", dict(CUT, startTick=6))
                    self.get(a + "/advance", dict(ticks=42))
                    self.get(b + "/advance", dict(ticks=2))
                    initialize(self.path)
                    before = self.snapshot(b)
                    self.assertTrue(self.get(b + "/actions", BUILD)["replayed"])
                    self.assertTrue(
                        self.get(b + "/events", dict(CUT, startTick=6))["replayed"]
                    )
                    self.assertEqual(before, self.snapshot(b))
                    for n in (7, 11, 22):
                        self.get(b + "/advance", dict(ticks=n))
                    left, right = self.snapshot(a), self.snapshot(b)
                    for row in left:
                        row["worldId"] = b[1:]
                    left[0]["name"] = "Control"
                    self.assertEqual(left, right)

    def test_blackout_chain_against_matched_control(self):
        control, crisis = self.world(), self.world()
        self.get(crisis + "/events", CUT)
        for w in (control, crisis):
            self.get(w + "/advance", dict(ticks=21))
        normal, shock = [self.get(w + "/metrics")["points"] for w in (control, crisis)]
        for network in ("electricity", "water", "goods"):
            self.assertEqual(0, shock[1]["resources"][network]["produced"])
            self.assertGreater(normal[1]["resources"][network]["produced"], 0)
        for metric in ("businesses", "jobs", "employed", "happinessBasisPoints"):
            self.assertLess(shock[1][metric], normal[1][metric])
        for metric in ("taxCents", "payrollWorkers"):
            self.assertLess(
                shock[1]["extensions"]["daily"][metric],
                normal[1]["extensions"]["daily"][metric],
            )
        self.assertLess(
            shock[2]["resources"]["goods"]["demand"],
            normal[2]["resources"]["goods"]["demand"],
        )
        self.assertGreater(shock[7]["extensions"]["migrationOut"], 0)
        self.assertEqual(shock[16]["extensions"]["coverage"]["electricity"], 10000)
        self.assertLess(shock[16]["employed"], normal[16]["employed"])

    def test_omissions_match_actual_branch_days(self):
        f = json.loads(Path("fixtures/scenarios/example-dry-season.json").read_text())
        w = self.world(**f["world"])
        items = [dict(i["event"], startTick=i["offsetTicks"]) for i in f["events"]]
        s = self.get(w + "/scenario", dict(items=items, expectedTick=0))
        rev = dict(expectedTick=0, expectedSeq=s["extensions"]["seq"])
        before = self.snapshot(w)
        for days, losses in [(30, [10, 6, 10]), (90, [0, 10, 19, 18])]:
            winner = self.get(
                w + "/search",
                dict(**rev, ticks=days, budgetCents=2000000, objective="reliability"),
            )["choices"][0]
            actions = [
                dict(a, actionId=str(i)) for i, a in enumerate(winner["actions"])
            ]
            self.assertEqual(len(actions), len(losses))
            for i, expected in enumerate(losses):
                trial = actions[:i] + actions[i + 1 :]
                report = self.get(
                    w + "/forecast", dict(**rev, ticks=days, actions=trial)
                )["summary"]["plan"]
                other = (
                    "/" + self.get(w + "/fork", dict(**rev, name="Omission"))["worldId"]
                )
                self.get(other + "/plan", dict(**rev, items=trial))
                actual = self.get(other + "/advance", dict(ticks=days))
                points = self.get(other + "/metrics?fromTick=1")["points"]
                shortages = [
                    p["tick"]
                    for p in points
                    if any(r["served"] < r["demand"] for r in p["resources"].values())
                ]
                self.assertEqual(len(shortages), expected)
                self.assertEqual(report["shortageDays"], expected)
                self.assertEqual(report["firstShortage"], next(iter(shortages), None))
                self.assertEqual(report["endingCents"], actual["treasuryCents"])
                self.assertEqual(
                    report["meanHappiness"],
                    sum(p["happinessBasisPoints"] for p in points) // days,
                )
                self.assertEqual(
                    report["householdGapDays"],
                    sum(
                        p["extensions"]["households"]["uncoveredCents"] > 0
                        for p in points
                    ),
                )
        self.assertEqual(before, self.snapshot(w))

    def test_custom_rule_validation_overlap_and_replay(self):
        w = self.world(initialPopulation=103)
        heat = dict(
            type="x_heatwave",
            eventId="h",
            durationTicks=2,
            params=dict(powerBasisPoints=16333, waterBasisPoints=17500),
        )
        demand = dict(
            type="demand_shock",
            eventId="d",
            params=dict(resource="electricity", demandFactorBasisPoints=11234),
        )
        before = self.snapshot(w)
        self.reject(
            "invalid_request",
            w + "/scenario",
            dict(expectedTick=0, items=[demand, dict(heat, params={})]),
        )
        self.assertEqual(before, self.snapshot(w))
        request = dict(expectedTick=0, items=[heat, demand])
        self.get(w + "/scenario", request)
        initialize(self.path)
        once = self.snapshot(w)
        self.get(w + "/scenario", request)
        self.assertEqual(once, self.snapshot(w))
        preview = self.get(w + "/preview", dict(**request, ticks=1001))
        self.assertEqual(preview["summary"]["baseline"], preview["summary"]["plan"])
        self.assertEqual(
            [p["first"] for p in preview["summary"]["plan"]["periods"]], [1, 2, 3]
        )
        self.assertTrue(all(r["replayed"] for r in preview["schedule"]))
        self.get(w + "/advance", dict(ticks=3))
        pts = self.get(w + "/metrics")["points"]
        self.assertEqual(
            [p["resources"]["electricity"]["demand"] for p in pts[1:]],
            [1030 * 16333 // 10000 * 11234 // 10000, 1030 * 16333 // 10000, 1030],
        )
        self.reject("idempotency_conflict", w + "/events", dict(heat, startTick=4))

    def practice(self, name):
        f = json.loads(Path(f"practice/{name}.json").read_text(encoding="utf-8"))
        w = self.world(**f["world"])
        for i in f["events"]:
            self.get(w + "/events", dict(i["event"], startTick=i["offsetTicks"]))
        return w

    def test_epidemic_strike_and_productivity_expire(self):
        for name in ["epidemic", "strike", "productivity"]:
            w = self.practice(name)
            self.get(w + "/advance", dict(ticks=14))
            pts = self.get(w + "/metrics")["points"]
            power = [p["resources"]["electricity"]["productionCapacity"] for p in pts]
            if name == "epidemic":
                self.assertEqual(pts[2]["labourForce"], 310)
                self.assertEqual(pts[2]["resources"]["water"]["demand"], 168000)
                self.assertEqual(pts[7]["extensions"]["daily"]["absent"], 310)
                self.assertEqual(
                    pts[9]["labourForce"], (pts[9]["population"] * 62 + 99) // 100
                )
            elif name == "strike":
                self.assertEqual(power[4:10], [power[0] // 5] * 6)
                self.assertEqual(power[10], power[0])
                self.assertEqual(pts[4]["extensions"]["daily"]["strikers"], 53)
                self.assertLess(
                    pts[4]["resources"]["water"]["produced"],
                    pts[3]["resources"]["water"]["produced"],
                )
            else:
                self.assertEqual(power[6:13], [power[0] * 55 // 100] * 7)
                self.assertEqual(power[13], power[0])
                h = pts[6]["extensions"]["households"]
                base = h["industrial"] * 2100 + h["services"] * 1650
                productivity = (
                    3000 + 7 * min(pts[6]["extensions"]["coverage"].values()) // 10
                )
                self.assertEqual(
                    h["grossCents"], base * productivity * 5500 // 100000000
                )

    def test_destruction_persists_and_replacement_adds_capacity(self):
        w = self.practice("destruction")
        base = self.get(w)["resources"]["water"]["productionCapacity"]
        self.get(w + "/advance", dict(ticks=5))
        initialize(self.path)
        event = dict(
            eventId="destruction:destruction",
            type="x_destruction",
            durationTicks=1,
            startTick=5,
            params=dict(resource="water", lossBasisPoints=7500),
        )
        self.assertTrue(self.get(w + "/events", event)["replayed"])
        self.reject(
            "invalid_request",
            w + "/events",
            dict(event, eventId="bad", durationTicks=2),
        )
        self.get(w + "/actions", BUILD)
        self.get(w + "/advance", dict(ticks=6))
        pts = self.get(w + "/metrics")["points"]
        for i in range(5, 12):
            water = pts[i]["resources"]["water"]
            self.assertEqual(
                water["stockStart"], pts[i - 1]["resources"]["water"]["stockEnd"]
            )
            self.assertEqual(
                water["productionCapacity"], base // 4 + (72000 if i >= 10 else 0)
            )

    def test_delays_count_overlaps_once_and_lock_standard_contract(self):
        w = self.world()
        house = dict(
            type="build", actionId="locked", params=dict(buildingType="housing")
        )
        batch = dict(
            type="build_batch",
            actionId="batch",
            params=dict(buildingType="housing", quantity=2),
        )
        self.get(w + "/actions", house)
        self.get(w + "/actions", batch)
        stop = dict(
            type="x_construction_delay",
            params={},
            eventId="hold",
            startTick=2,
            durationTicks=4,
        )
        self.get(w + "/events", stop)
        self.get(w + "/events", dict(stop, eventId="overlap", startTick=4))
        spec = next(
            b
            for b in self.get(w + "/catalog")["buildings"]
            if b["buildingType"] == "housing"
        )
        self.assertEqual(spec["buildTicks"], 9)
        self.get(w + "/actions", dict(house, actionId="new"))
        a = self.get(w + "/advance", dict(ticks=3))
        self.assertEqual(a["buildings"]["built"]["housing"], 1)
        self.assertEqual(a["buildings"]["underConstruction"]["housing"], 3)
        self.get(
            w + "/actions",
            dict(
                type="upgrade",
                actionId="retrofit",
                params=dict(
                    buildingType="housing", quantity=1, location=spec["location"]
                ),
            ),
        )
        initialize(self.path)
        b = self.get(w + "/advance", dict(ticks=6))
        self.assertEqual(b["buildings"]["built"]["housing"], 4)
        self.assertEqual(b["housingCapacity"], 1400)
        self.assertEqual(
            self.get(w + "/advance", dict(ticks=1))["housingCapacity"], 2450
        )
        self.get(
            w + "/events", dict(stop, eventId="long", startTick=11, durationTicks=500)
        )
        result = self.get(w + "/actions", dict(batch, actionId="capped"))
        self.assertEqual(result["result"]["completeTick"], 40)
        self.assertEqual(
            self.get(w + "/advance", dict(ticks=30))["buildings"]["built"]["housing"], 6
        )

    def test_compound_forecast_extremes_and_recovery(self):
        w = self.practice("compound")
        before = self.snapshot(w)
        forecast = self.get(
            w + "/forecast", dict(expectedTick=0, ticks=30, actions=[BUILD])
        )
        self.assertEqual(before, self.snapshot(w))
        self.get(w + "/actions", BUILD)
        self.get(w + "/advance", dict(ticks=7))
        initialize(self.path)
        self.get(w + "/advance", dict(ticks=23))
        pts = self.get(w + "/metrics")["points"]
        for p in forecast["plan"]:
            actual = pts[p["tick"]]
            for k in (
                "treasuryCents",
                "population",
                "employed",
                "happinessBasisPoints",
            ):
                self.assertEqual(p[k], actual[k])
        self.assertEqual(pts[7]["extensions"]["daily"]["strikers"], 41)
        self.assertNotIn("strikers", pts[10]["extensions"]["daily"])
        self.assertEqual(pts[30]["extensions"]["destroyed"]["water"], 100800)
        self.get(
            w + "/events",
            dict(
                type="x_epidemic",
                eventId="none",
                params=dict(availableBasisPoints=0, waterBasisPoints=10000),
            ),
        )
        self.get(
            w + "/events",
            dict(
                type="x_productivity", eventId="halt", params=dict(outputBasisPoints=0)
            ),
        )
        stopped = self.get(w + "/advance", dict(ticks=1))
        self.assertEqual(stopped["employed"], 0)
        self.assertEqual(stopped["extensions"]["households"]["grossCents"], 0)
        self.assertGreater(self.get(w + "/advance", dict(ticks=1))["employed"], 0)

    def test_long_preview_keeps_short_outages_and_first_day(self):
        for start in (1, 501):
            event = dict(CUT, startTick=start, durationTicks=1)
            data = self.get(
                "/api/v1/scenarios/preview",
                dict(world=CONFIG, items=[event], ticks=1001),
            )
            ticks = [p["tick"] for p in data["plan"]]
            self.assertEqual(ticks, [p["tick"] for p in data["baseline"]])
            self.assertEqual(ticks, sorted(set(ticks)))
            self.assertLessEqual(len(ticks), 500)
            self.assertEqual((ticks[0], ticks[-1]), (1, 1001))
            self.assertEqual(data["plan"][ticks.index(start)]["coverage"], 0)
            self.assertIn(start + 1, ticks)

    def test_job_capacity_and_vacancies_after_factory_batch(self):
        w = self.world(initialTreasuryCents=200000000)
        order = dict(
            actionId="jobs",
            type="build_batch",
            params=dict(buildingType="factory", quantity=100),
        )
        path = self.get(
            w + "/forecast", dict(expectedTick=0, ticks=7, actions=[order])
        )["plan"]
        self.get(w + "/actions", order)
        self.assertEqual(self.get(w + "/advance", dict(ticks=6))["jobs"], 600)
        live = self.get(w + "/advance", dict(ticks=1))
        self.assertEqual(live["jobs"], 12600)
        self.assertEqual(live["employed"], live["labourForce"])
        self.assertEqual(live["jobs"] - live["employed"], 11976)
        for key in ("jobs", "employed"):
            self.assertEqual(path[-1][key], live[key])

    def test_network_capacity_report(self):
        w = self.practice("compound")
        live = self.get(w + "/advance", dict(ticks=7))
        daily = live["extensions"]["daily"]
        self.assertEqual(daily["installed"]["electricity"], 10800)
        self.assertEqual(daily["available"]["electricity"], 1188)
        self.assertEqual(live["resources"]["electricity"]["produced"], 1188)

    def test_optional_nested_event_fields(self):
        from unittest.mock import patch
        from events import RULES, EventRule
        from rules import command

        params = dict(
            enabled=dict(type="boolean"),
            targets=dict(
                type="array",
                minItems=1,
                items=dict(
                    type="object",
                    properties=dict(area=dict(type="string", enum=["east", "west"])),
                    required=["area"],
                ),
            ),
        )
        rule = EventRule("Test", params, optional=("enabled",))
        with patch.dict(RULES, {"exercise": rule}):

            def validate(**p):
                command(
                    dict(eventId="test", type="exercise", durationTicks=1, params=p),
                    True,
                )

            valid = [dict(area="east")]
            validate(targets=valid)
            validate(targets=valid, enabled=False)
            for bad in (
                {},
                dict(targets=[]),
                dict(targets=valid, enabled=1),
                dict(targets=[{}]),
                dict(targets=[dict(area="all")]),
                dict(targets=[dict(area="east", extra=True)]),
            ):
                with self.assertRaises(Error):
                    validate(**bad)
