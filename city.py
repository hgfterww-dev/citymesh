"""Deterministic day transitions. No clocks, I/O or global mutable simulation state."""

from households import staff, settle
from rules import MAX, Error, config
from events import RULES, apply_resource
from districts import (
    PROJECTS,
    open_line,
    census,
    commission,
    complete,
    initialize_land,
    refresh_assets,
    schedule_work,
)

# unit, daily use per resident, price per thousand, supplying building
NETWORK = {
    "electricity": ("kWh", 10, 9000, "power_plant"),
    "water": ("L", 120, 160, "water_works"),
    "goods": ("unit", 3, 24000, "factory"),
}
CATALOG = dict(
    resources=[
        dict(resource=k, unit=v[0], storable=k != "electricity")
        for k, v in NETWORK.items()
    ],
    actions=[
        dict(
            actionType="open_line",
            description="Open a permanent two-way bus line between districts 0 to 3",
        ),
        dict(
            actionType="build_batch",
            description="Build 1–100 identical facilities on a block",
        ),
        dict(
            actionType="upgrade",
            description="Upgrade completed facilities on a block once",
        ),
        dict(
            actionType="relief",
            description="Support unemployed workers with a daily allowance",
        ),
        dict(actionType="build", description="Commission infrastructure"),
        dict(actionType="set_tax_rate", description="Set payroll tax"),
        dict(
            actionType="set_reserve",
            description="Buy spare water and goods up to a storage target after essential demand",
            paramsSchema=dict(
                type="object",
                required=["targetBasisPoints"],
                properties={
                    "targetBasisPoints": dict(type="integer", minimum=0, maximum=10000)
                },
                additionalProperties=False,
            ),
        ),
        dict(
            actionType="conservation",
            description="Save 30% water and 15% power at a comfort cost",
            paramsSchema=dict(
                type="object",
                required=["enabled"],
                properties={"enabled": {"type": "boolean"}},
                additionalProperties=False,
            ),
        ),
    ],
    events=[rule.catalog(name) for name, rule in RULES.items()],
)


def ratio(served, demand):
    return served * 10000 // demand if demand else 10000


def metric(s):
    return {
        k: v
        for k, v in s.items()
        if k
        not in ("worldId", "name", "seed", "randomEvents", "buildings", "activeEvents")
    }


class City:
    def __init__(self, state):
        self.s = state
        self.log = []
        initialize_land(state)
        if "districts" not in state["extensions"] and "labourForce" in state:
            census(state)

    def record(self, kind, **data):
        x = self.s["extensions"]
        x["seq"] += 1
        entry = dict(seq=x["seq"], tick=self.s["tick"], kind=kind, **data)
        self.log.append(entry)
        return entry

    def pay(self, category, amount, description):
        amount = min(amount, MAX - self.s["treasuryCents"])
        if amount:
            if -amount > self.s["treasuryCents"]:
                raise Error(422, "insufficient_funds", "Insufficient treasury balance")
            self.s["treasuryCents"] += amount
            return self.record(
                "transaction",
                category=category,
                amountCents=amount,
                description=description,
            )

    @classmethod
    def create(cls, c, wid):
        config(c)
        n = c["initialPopulation"]
        x = dict(
            seq=0,
            base=n,
            designPopulation=max(n, 100),
            relief=False,
            projects=[],
            conservation=False,
            reserveBasisPoints=0,
            upkeepPaid=True,
            coverage={},
            impacts=[],
            migrationIn=0,
            migrationOut=0,
        )
        city = cls(
            dict(
                worldId=wid,
                name=c["name"],
                seed=c["seed"],
                randomEvents=c["randomEvents"],
                tick=0,
                population=n,
                treasuryCents=0,
                debtCents=0,
                businesses=(n + 19) // 20,
                taxRateBasisPoints=c["taxRateBasisPoints"],
                happinessBasisPoints=7800,
                resources={},
                buildings=dict(
                    built=dict.fromkeys(PROJECTS, 0),
                    underConstruction=dict.fromkeys(PROJECTS, 0),
                ),
                activeEvents=[],
                extensions=x,
            )
        )
        city.workforce()
        census(city.s)
        city.s["resources"] = city.network([])
        city.pay("initial_endowment", c["initialTreasuryCents"], "Opening balance")
        return city

    def original_capacity(self, resource):
        i = list(NETWORK).index(resource)
        base = self.s["extensions"]["base"] * NETWORK[resource][1]
        return base * (104 + (self.s["seed"] >> (4 * i)) % 9) // 100

    def workforce(self):
        s = self.s
        assets = s["extensions"]["assets"]
        s["housingCapacity"] = s["extensions"]["base"] * 11 // 10 + assets["housing"]
        s["labourForce"] = (s["population"] * 62 + 99) // 100
        daily = s["extensions"].get("daily", {})
        if "availableLabour" in daily:
            healthy = s["labourForce"] * daily["availableLabour"] // 10000
            daily.setdefault("absent", s["labourForce"] - healthy)
            s["labourForce"] = healthy
        s["jobs"] = 12 * s["businesses"] + sum(assets["jobs"])
        s["employed"] = min(s["jobs"], s["labourForce"])

    def event(self, b, source="api"):
        s, t, p = self.s, b["type"], b["params"]
        if t not in RULES:
            raise Error(422, "unsupported", "Unsupported event " + t)
        start = b.get("startTick", s["tick"] + 1)
        end = min(MAX, start + b.get("durationTicks", 1) - 1)
        if start <= s["tick"] or ("resource" in p and p["resource"] not in NETWORK):
            raise Error(
                422, "invalid_event", "Unknown resource or start day in the past"
            )
        result = dict(eventId=b.get("eventId"), startTick=start, endTick=end)
        s["activeEvents"].append(dict(**result, type=t, source=source, params=p))
        if t == "x_construction_delay":
            schedule_work(s)
        self.record("event", eventType=t, source=source, details=p, **result)
        return dict(**result, type=t)

    def action(self, b):
        s, t, p = self.s, b["type"], b["params"]
        result, transactions = p.copy(), []
        if t in ("build", "build_batch", "upgrade"):
            result, tx = commission(self, t, p)
            transactions.append(tx)
        elif t == "relief":
            s["extensions"]["relief"] = p["enabled"]
        elif t == "open_line":
            result, tx = open_line(self, p)
            transactions.append(tx)
        elif t == "set_tax_rate":
            s.update(p)
        elif t == "conservation":
            s["extensions"]["conservation"] = p["enabled"]
        elif t == "set_reserve":
            s["extensions"]["reserveBasisPoints"] = p["targetBasisPoints"]
        else:
            raise Error(422, "unsupported", "Unsupported action " + t)
        self.record("action", actionId=b["actionId"], actionType=t, details=result)
        return dict(
            actionId=b["actionId"],
            type=t,
            result=result,
            transactions=transactions,
            tick=s["tick"],
        )

    def network(self, events):
        s = self.s
        x = s["extensions"]
        assets = x["assets"]
        flows, coverage = {}, {}
        for i, (k, (unit, use, price, facility)) in enumerate(NETWORK.items()):
            base = x["base"] * use
            storage = 0 if not i else base * 2
            if k == "water":
                storage += assets["reservoir"]
            stock = s["resources"][k]["stockEnd"] if s["tick"] else storage // 2
            capacity = (
                self.original_capacity(k)
                - x.get("destroyed", {}).get(k, 0)
                + assets[facility]
            )
            demand = s["population"] * use if s["tick"] else 0
            if k == "goods" and s["tick"]:
                spending = x.get("households", {}).get(
                    "discretionaryBasisPoints", 10000
                )
                demand = 2 * s["population"] + s["population"] * spending // 10000
            if x["conservation"]:
                demand = demand * (85, 70, 100)[i] // 100
            r = dict(
                unit=unit,
                storable=bool(i),
                storageCapacity=storage,
                stockStart=stock,
                stockEnd=stock,
                demand=demand,
                served=0,
                exported=0,
                imported=0,
                produced=0,
                productionCapacity=capacity,
                importLimit=max(1, base * 35 // 100),
                importPricePer1000Cents=price,
            )
            flows[k] = r
            apply_resource(events, k, r, MAX)
            if not s["tick"]:
                continue

            # Pumping needs electricity. Factories need both power and pumped water.
            uptime = min(coverage.values(), default=10000)
            if k == "goods":
                workers, needed = staff(s)
                x["daily"]["staffingBasisPoints"] = ratio(workers, needed)
                uptime = min(uptime, x["daily"]["staffingBasisPoints"])
            if not x["upkeepPaid"]:
                uptime = min(6000, uptime)
            need = r["demand"]
            x["daily"]["installed"][k] = capacity + x.get("destroyed", {}).get(k, 0)
            available_capacity = r["productionCapacity"] * uptime // 10000
            x["daily"]["available"][k] = available_capacity
            r["produced"] = min(available_capacity, need + storage - stock)
            available = stock + r["produced"]
            buy = self.purchase(k, r, max(0, need - available))
            r["served"] = min(need, available + buy)
            r["stockEnd"] = available + buy - r["served"]
            coverage[k] = ratio(r["served"], need)
            x["daily"]["uptime"][k] = uptime
        # Do not spend on buffers until all three essential purchases are settled.
        if s["tick"]:
            for k in ("water", "goods"):
                r = flows[k]
                target = r["storageCapacity"] * x.get("reserveBasisPoints", 0) // 10000
                if target > r["stockEnd"] and coverage[k] == 10000:
                    extra = self.purchase(k, r, target - r["stockEnd"], True)
                    r["stockEnd"] += extra
                    x["daily"]["reserveBought"][k] = extra
        x["coverage"] = coverage
        return flows

    def purchase(self, k, r, wanted, reserve=False):
        price = r["importPricePer1000Cents"]
        prior = r["imported"]
        paid = (prior * price + 999) // 1000
        # Round the cumulative daily bill once per network, including any top-up.
        affordable = (self.s["treasuryCents"] + paid) * 1000 // price if price else MAX
        total = min(prior + wanted, r["importLimit"], affordable)
        cost = (total * price + 999) // 1000 - paid
        self.pay("import", -cost, k + (" reserve" if reserve else ""))
        r["imported"] = total
        self.s["extensions"]["daily"]["importCents"] += cost
        return total - prior

    def day(self):
        s = self.s
        x = s["extensions"]
        if x.pop("activateTomorrow", False):
            refresh_assets(s)
        s["tick"] += 1
        day = s["tick"]
        active = [e for e in s["activeEvents"] if e["startTick"] <= day]
        daily = x["daily"] = dict(
            uptime={},
            installed={},
            available={},
            reserveBought={},
            importCents=0,
            events=[
                dict(eventId=e["eventId"], type=e["type"], params=e["params"])
                for e in active
            ],
            arrivals=0,
            grantCents=0,
            openingCents=s["treasuryCents"],
            openingFirms=s["businesses"],
        )
        s["activeEvents"] = [e for e in s["activeEvents"] if e["endTick"] > day]
        for e in active:
            hook = RULES[e["type"]].opening
            if hook:
                hook(self, e["params"])
        arrivals = daily["arrivals"]
        n = s["population"] = min(MAX, s["population"] + arrivals)
        self.workforce()
        due = (
            35 * x["base"]
            + x["assets"]["upkeep"]
            + len(x["lines"]) * x["transit"]["upkeepCents"]
        )
        x["upkeepPaid"] = due <= s["treasuryCents"]
        daily["upkeepDueCents"] = due
        if x["upkeepPaid"]:
            self.pay("upkeep", -due, "Public services")
        s["resources"] = self.network(active)
        service = min(x["coverage"].values())
        x["streak"] = (
            x.get("streak", 0) + 1 if service == 10000 and x["upkeepPaid"] else 0
        )
        x["bestStreak"] = max(x.get("bestStreak", 0), x["streak"])
        if x["bestStreak"] == 30 and "resilienceDay" not in x:
            x["resilienceDay"] = day
            self.record(
                "notice",
                message="30 consecutive days of full service and paid maintenance.",
            )
        tax = s["taxRateBasisPoints"]
        # Firms chase local demand, but close gradually under stress.
        spending = x.get("households", {}).get("discretionaryBasisPoints", 10000)
        market = 8000 + spending // 5
        target = max(
            1, (n * (11000 - tax) * service * market + 19999999999999) // 20000000000000
        )
        gap = target - s["businesses"]
        if gap:
            shift = min(abs(gap), max(1, s["businesses"] // (12 if gap < 0 else 30)))
            s["businesses"] += shift if gap > 0 else -shift
        self.workforce()
        census(s)
        hardship = settle(self, service)
        loss = dict(
            hardship=hardship // 6,
            commuting=ratio(
                x["households"]["transitCents"],
                max(1, s["employed"]) * x["transit"]["privateCents"],
            )
            // 10,
            power=(10000 - x["coverage"]["electricity"]) // 3,
            water=(10000 - x["coverage"]["water"]) // 3,
            goods=(10000 - x["coverage"]["goods"]) // 5,
            unemployment=(10000 - ratio(s["employed"], s["labourForce"])) // 3,
            homelessness=(10000 - ratio(min(n, s["housingCapacity"]), n)) // 2,
            taxes=tax // 2,
            conservation=450 if x["conservation"] else 0,
            maintenance=1000 if not x["upkeepPaid"] else 0,
        )
        x["impacts"] = loss
        mood = s["happinessBasisPoints"] = (
            3 * s["happinessBasisPoints"] + max(0, 9300 - sum(loss.values()))
        ) // 4
        incoming = outgoing = 0
        if not arrivals and day % 7 == 0:
            if mood < 5500:
                outgoing = min(n - 1, max(1, n * (5500 - mood) // 200000))
            elif mood > 7500 and s["housingCapacity"] > n and service == 10000:
                incoming = min(s["housingCapacity"] - n, max(1, n // 200))
        s["population"] += incoming - outgoing
        x.update(migrationIn=incoming + arrivals, migrationOut=outgoing)
        if incoming or outgoing:
            self.workforce()
            census(s)
        complete(self)
        if daily.get("workStopped") or "constructionTimes" in x or s["activeEvents"]:
            schedule_work(s)
        if s["randomEvents"]:
            # Counter-based draw independent of advance batching and branch order.
            from hashlib import blake2s

            draw = blake2s(f"{s['seed']}/{day}".encode()).digest()
            if draw[0] < 5:
                self.event(
                    dict(
                        type="supply_shock",
                        durationTicks=2 + draw[1] % 6,
                        params=dict(
                            resource=list(NETWORK)[draw[2] % 3],
                            productionFactorBasisPoints=2500 + draw[3] * 15,
                            importFactorBasisPoints=10000,
                        ),
                    ),
                    "random",
                )
