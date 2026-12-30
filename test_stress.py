"""Adversarial city configurations and independent per-day accounting checks."""

import json
import random
import unittest
from pathlib import Path
from copy import deepcopy

from city import City, NETWORK
from rules import MAX


class Stress(unittest.TestCase):
    def check_run(self, config, days):
        rng = random.Random(config["seed"])
        sim = City.create(config, "stress")
        balance = seq = 0
        previous = deepcopy(sim.s)
        for day in range(1, days + 1):
            if day % 97 == 1:
                for k in NETWORK:
                    t = rng.choice(
                        ["supply_shock", "demand_shock", "import_price_shock"]
                    )
                    values = {
                        "supply_shock": dict(
                            productionFactorBasisPoints=rng.choice([0, 3599, 10000]),
                            importFactorBasisPoints=rng.choice([0, 10000]),
                        ),
                        "demand_shock": dict(
                            demandFactorBasisPoints=rng.choice([0, 12345, 100000])
                        ),
                        "import_price_shock": dict(
                            priceFactorBasisPoints=rng.choice([0, 1, 100000])
                        ),
                    }
                    sim.event(
                        dict(
                            type=t,
                            eventId=f"{day}-{k}",
                            params=dict(resource=k, **values[t]),
                            durationTicks=rng.randrange(1, 85),
                        )
                    )
            if day % 401 == 11:
                for name, duration, params in [
                    (
                        "epidemic",
                        15,
                        dict(availableBasisPoints=3500, waterBasisPoints=17500),
                    ),
                    ("strike", 9, dict(resource="electricity", workingBasisPoints=0)),
                    ("productivity", 11, dict(outputBasisPoints=7000)),
                    ("destruction", 1, dict(resource="water", lossBasisPoints=700)),
                    ("construction_delay", 5, {}),
                ]:
                    sim.event(
                        dict(
                            type="x_" + name,
                            eventId=f"{name}-{day}",
                            params=params,
                            durationTicks=duration,
                        )
                    )
            if day % 317 == 0:
                sim.event(
                    dict(
                        type="population_influx",
                        eventId="in" + str(day),
                        params=dict(people=rng.randint(1, 1000)),
                    )
                )
            if day % 83 == 0:
                sim.action(
                    dict(
                        actionId="tax" + str(day),
                        type="set_tax_rate",
                        params=dict(taxRateBasisPoints=rng.choice([0, 1000, 5000])),
                    )
                )
                sim.action(
                    dict(
                        actionId="reserve" + str(day),
                        type="set_reserve",
                        params=dict(targetBasisPoints=rng.choice([0, 5000, 10000])),
                    )
                )
            active = [
                e
                for e in sim.s["activeEvents"]
                if e["startTick"] <= day <= e["endTick"]
            ]
            sim.day()
            s = sim.s
            self.assertEqual(day, s["tick"])
            self.assertLessEqual(s["employed"], min(s["jobs"], s["labourForce"]))
            self.assertLessEqual(s["labourForce"], s["population"])
            self.assertTrue(0 <= s["happinessBasisPoints"] <= 10000)
            self.assertEqual(
                s["population"],
                previous["population"]
                + s["extensions"]["migrationIn"]
                - s["extensions"]["migrationOut"],
            )
            imports = 0
            for e in sim.log:
                seq += 1
                self.assertEqual(seq, e["seq"])
                if e["kind"] == "transaction":
                    amount = e["amountCents"]
                    self.assertEqual(type(amount), int)
                    self.assertNotEqual(amount, 0)
                    balance += amount
                    self.assertTrue(0 <= balance <= MAX)
                    if e["category"] == "import":
                        self.assertEqual(e["tick"], day)
                        imports -= amount
            self.assertEqual(balance, s["treasuryCents"])
            self.assertEqual(s["debtCents"], 0)
            self.assertTrue(0 <= s["taxRateBasisPoints"] <= 5000)
            x = s["extensions"]
            h, d = x["households"], x["daily"]
            self.assertEqual(
                h["grossCents"] - d["taxCents"] + d["subsidyCents"], h["netCents"]
            )
            self.assertEqual(
                h["netCents"] - h["essentialsCents"],
                h["disposableCents"] - h["uncoveredCents"],
            )
            self.assertEqual(
                h["industrial"] + h["services"] + h["jobseekers"] + h["dependants"],
                h["population"],
            )
            self.assertEqual(sum(r["workers"] for r in x["routes"]), x["commuters"])
            self.assertEqual(
                d["openingCents"]
                + d["taxCents"]
                - imports
                - d["subsidyCents"]
                - (d["upkeepDueCents"] if x["upkeepPaid"] else 0),
                balance,
            )
            charges = 0
            for k, r in s["resources"].items():
                shocks = [e for e in active if e["params"].get("resource") == k]
                if not any(e["type"] == "demand_shock" for e in shocks):
                    self.assertGreater(r["demand"], 0)
                for e in shocks:
                    if e["type"] == "supply_shock":
                        if not e["params"]["productionFactorBasisPoints"]:
                            self.assertEqual(r["productionCapacity"], 0)
                        if not e["params"]["importFactorBasisPoints"]:
                            self.assertEqual(r["importLimit"], 0)
                for field, value in r.items():
                    if field not in ("storable", "unit"):
                        self.assertIs(type(value), int)
                        self.assertTrue(0 <= value <= MAX)
                self.assertEqual(r["stockStart"], previous["resources"][k]["stockEnd"])
                self.assertEqual(
                    r["stockEnd"] + r["served"] + r["exported"],
                    r["stockStart"] + r["produced"] + r["imported"],
                )
                self.assertLessEqual(r["served"], r["demand"])
                self.assertLessEqual(r["stockEnd"], r["storageCapacity"])
                self.assertLessEqual(r["produced"], r["productionCapacity"])
                self.assertLessEqual(r["imported"], r["importLimit"])
                if not r["storable"]:
                    self.assertEqual(r["storageCapacity"], 0)
                charges += (r["imported"] * r["importPricePer1000Cents"] + 999) // 1000
            self.assertEqual(charges, imports)
            self.assertEqual(s["extensions"]["seq"], seq)
            sim.log.clear()
            previous = s.copy()
            if day % 251 == 0:
                sim = City(json.loads(json.dumps(s, sort_keys=True)))

    def test_full_scale_matrix(self):
        for path in Path("fixtures/worlds").glob("*.json"):
            config = json.loads(path.read_text())
            for enabled in (False, True):
                with self.subTest(world=path.stem, randomEvents=enabled):
                    self.check_run(config | dict(randomEvents=enabled), 1000)

    def test_ten_thousand_day_recovery(self):
        self.check_run(
            dict(
                name="Long run",
                initialPopulation=1000000,
                seed=4294967295,
                initialTreasuryCents=0,
                taxRateBasisPoints=0,
                randomEvents=True,
            ),
            10000,
        )
