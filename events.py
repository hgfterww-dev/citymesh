"""Trusted event rules. Scenario files supply data only, never executable rules."""

from dataclasses import dataclass
from typing import Callable


def integer(label, low, high, default):
    return dict(type="integer", title=label, minimum=low, maximum=high, default=default)


RESOURCE = dict(type="string", title="Resource", pattern="^[a-z][a-z0-9_]{0,31}$")


@dataclass(frozen=True)
class EventRule:
    description: str
    params: dict
    # Each transform targets a named network or the request's resource (None).
    factors: tuple = ()
    duration: int = 10000
    opening: Callable | None = None
    transform: Callable | None = None
    optional: tuple = ()

    def catalog(self, name):
        return dict(
            eventType=name,
            description=self.description,
            maxDurationTicks=self.duration,
            paramsSchema=dict(
                type="object",
                properties=self.params,
                required=[k for k in self.params if k not in self.optional],
                additionalProperties=False,
            ),
        )


def arrivals(city, params):
    city.s["extensions"]["daily"]["arrivals"] += params["people"]


def grant(city, params):
    receipt = city.pay("grant", params["amountCents"], "Emergency grant")
    if receipt:
        city.s["extensions"]["daily"]["grantCents"] += receipt["amountCents"]


def combine(city, key, factor):
    daily = city.s["extensions"]["daily"]
    daily[key] = daily.get(key, 10000) * factor // 10000


def epidemic(city, params):
    combine(city, "availableLabour", params["availableBasisPoints"])


def strike(city, params):
    daily = city.s["extensions"]["daily"]
    rates = daily.setdefault("shiftRates", {})
    k = params["resource"]
    rates[k] = rates.get(k, 10000) * params["workingBasisPoints"] // 10000


def productivity(city, params):
    combine(city, "productivity", params["outputBasisPoints"])


def destruction(city, params):
    x = city.s["extensions"]
    k = params["resource"]
    losses = x.setdefault("destroyed", {})
    remaining = city.original_capacity(k) - losses.get(k, 0)
    lost = remaining * params["lossBasisPoints"] // 10000
    losses[k] = losses.get(k, 0) + lost
    city.record(
        "notice", message=f"Lost {lost} daily {k} capacity. Build replacement capacity."
    )


def stop_work(city, params):
    city.s["extensions"]["daily"]["workStopped"] = True


RULES = {
    "supply_shock": EventRule(
        "Scale production capacity and the import limit.",
        dict(
            resource=RESOURCE,
            productionFactorBasisPoints=integer("Production", 0, 10000, 0),
            importFactorBasisPoints=integer("Import limit", 0, 10000, 0),
        ),
        (
            (None, "productionCapacity", "productionFactorBasisPoints"),
            (None, "importLimit", "importFactorBasisPoints"),
        ),
    ),
    "demand_shock": EventRule(
        "Scale daily demand.",
        dict(
            resource=RESOURCE,
            demandFactorBasisPoints=integer("Demand", 0, 100000, 15000),
        ),
        ((None, "demand", "demandFactorBasisPoints"),),
    ),
    "import_price_shock": EventRule(
        "Scale the import price per thousand units.",
        dict(
            resource=RESOURCE, priceFactorBasisPoints=integer("Price", 0, 100000, 20000)
        ),
        ((None, "importPricePer1000Cents", "priceFactorBasisPoints"),),
    ),
    "population_influx": EventRule(
        "Residents arrive before the day's labour and demand calculations.",
        dict(people=integer("Arrivals", 1, 1000000, 300)),
        duration=1,
        opening=arrivals,
    ),
    "x_epidemic": EventRule(
        "Illness temporarily reduces available labour and raises household water demand.",
        dict(
            availableBasisPoints=integer("Available workforce", 0, 10000, 6500),
            waterBasisPoints=integer("Water demand", 10000, 100000, 14000),
        ),
        (("water", "demand", "waterBasisPoints"),),
        opening=epidemic,
    ),
    "x_strike": EventRule(
        "A network loses shifts. Its capacity and the pay for those industrial shifts fall together.",
        dict(
            resource=RESOURCE,
            workingBasisPoints=integer("Shifts worked", 0, 10000, 2500),
        ),
        ((None, "productionCapacity", "workingBasisPoints"),),
        opening=strike,
    ),
    "x_productivity": EventRule(
        "Lower output per worker reduces all network capacities and gross wages.",
        dict(outputBasisPoints=integer("Output per worker", 0, 10000, 7000)),
        tuple(
            (k, "productionCapacity", "outputBasisPoints")
            for k in ("electricity", "water", "goods")
        ),
        opening=productivity,
    ),
    "x_destruction": EventRule(
        "Permanently remove a share of remaining original capacity. New buildings can replace it. Stored goods and water survive.",
        dict(
            resource=RESOURCE,
            lossBasisPoints=integer("Capacity destroyed", 1, 10000, 6000),
        ),
        duration=1,
        opening=destruction,
    ),
    "x_construction_delay": EventRule(
        "Pause work on batches and upgrades. New orders include scheduled stops, capped at 30 days. Existing single builds keep their promised dates.",
        {},
        opening=stop_work,
    ),
    "x_heatwave": EventRule(
        "Heat raises electricity demand for cooling and water demand for households.",
        dict(
            powerBasisPoints=integer("Electricity demand", 10000, 100000, 16000),
            waterBasisPoints=integer("Water demand", 10000, 100000, 17500),
        ),
        (
            ("electricity", "demand", "powerBasisPoints"),
            ("water", "demand", "waterBasisPoints"),
        ),
    ),
    "x_daily_grant": EventRule(
        "An emergency grant enters the treasury before maintenance each active day.",
        dict(amountCents=integer("Daily grant in cents", 1, 10**15, 50000)),
        opening=grant,
    ),
}


def apply_resource(events, resource, flow, maximum):
    # Keep the outer loop in acceptance order, even for different event types.
    for event in events:
        rule = RULES[event["type"]]
        params = event["params"]
        for target, field, factor in rule.factors:
            if (target or params["resource"]) == resource:
                flow[field] = min(maximum, flow[field] * params[factor] // 10000)
        if rule.transform:
            rule.transform(resource, flow, params)
