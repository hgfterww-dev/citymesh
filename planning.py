"""Read-only experiments. Every candidate uses City.day, including random events."""

from copy import deepcopy
from itertools import combinations_with_replacement

from city import City, NETWORK
from districts import catalog_entries
from rules import check, fields, number


def sample_ticks(start, days, boundaries):
    """Share a bounded timeline across twins, retaining the edges of events."""
    first, last = start + 1, start + days
    if days <= 500:
        return range(first, last + 1)
    ticks = {first, last}
    for boundary in sorted(boundaries or ()):
        for tick in (boundary, boundary - 1):
            if first <= tick <= last and len(ticks) < 500:
                ticks.add(tick)
    # Fill the remaining slots at even intervals, without displacing milestones.
    slots = 500 - len(ticks)
    ticks.update(first + i * (days - 1) // (slots + 1) for i in range(1, slots + 1))
    return ticks


def simulate(sim, days, include_path=True, boundaries=None):
    """Keep aggregates for every day and at most 500 time-series samples."""
    path = []
    totals = dict(
        shortageDays=0,
        firstShortage=None,
        worstCoverage=10000,
        unpaidDays=0,
        importCents=0,
        taxCents=0,
        subsidyCents=0,
        householdGapDays=0,
        homelessDays=0,
        lowestStaffing=10000,
        disposableCents=0,
        transitCents=0,
        minTreasuryCents=sim.s["treasuryCents"],
        minHappiness=10000,
        departures=0,
        arrivals=0,
        networks={
            k: dict(days=0, first=None, last=None, minimum=10000, imported=0)
            for k in NETWORK
        },
    )
    if boundaries is not None:
        totals["periods"] = []
    happiness = 0
    samples = sample_ticks(sim.s["tick"], days, boundaries) if include_path else ()
    for i in range(days):
        sim.day()
        state = sim.s
        x = state["extensions"]
        coverage = min(x["coverage"].values())
        if coverage < 10000:
            totals["shortageDays"] += 1
            totals["firstShortage"] = totals["firstShortage"] or state["tick"]
        totals["worstCoverage"] = min(coverage, totals["worstCoverage"])
        totals["unpaidDays"] += int(not x["upkeepPaid"])
        totals["householdGapDays"] += int(x["households"]["uncoveredCents"] > 0)
        totals["homelessDays"] += int(state["population"] > state["housingCapacity"])
        totals["lowestStaffing"] = min(
            totals["lowestStaffing"], x["daily"]["staffingBasisPoints"]
        )
        for k in ("disposableCents", "transitCents"):
            totals[k] += x["households"][k]
        for k in ("taxCents", "importCents", "subsidyCents"):
            totals[k] += x["daily"][k]
        totals["minTreasuryCents"] = min(
            totals["minTreasuryCents"], state["treasuryCents"]
        )
        totals["minHappiness"] = min(
            totals["minHappiness"], state["happinessBasisPoints"]
        )
        totals["arrivals"] += x["migrationIn"]
        totals["departures"] += x["migrationOut"]
        happiness += state["happinessBasisPoints"]
        for k, c in x["coverage"].items():
            flow = totals["networks"][k]
            flow["imported"] += state["resources"][k]["imported"]
            if c < 10000:
                flow["days"] += 1
                flow["first"] = flow["first"] or state["tick"]
                flow["last"] = state["tick"]
                flow["minimum"] = min(flow["minimum"], c)
        if boundaries is not None:
            if i == 0 or state["tick"] in boundaries:
                period = dict(
                    first=state["tick"],
                    shortageDays=0,
                    importCents=0,
                    grantCents=0,
                    moodSum=0,
                    absentDays=0,
                    strikeDays=0,
                    stoppedDays=0,
                    payrollCents=0,
                    minCoverage=dict.fromkeys(NETWORK, 10000),
                )
                totals["periods"].append(period)
            period["last"] = state["tick"]
            period["shortageDays"] += int(coverage < 10000)
            period["importCents"] += x["daily"]["importCents"]
            period["grantCents"] += x["daily"]["grantCents"]
            period["absentDays"] += x["daily"].get("absent", 0)
            period["strikeDays"] += x["daily"].get("strikers", 0)
            period["stoppedDays"] += int(x["daily"].get("workStopped", False))
            period["payrollCents"] += x["households"]["grossCents"]
            period["moodSum"] += state["happinessBasisPoints"]
            for k, c in x["coverage"].items():
                period["minCoverage"][k] = min(period["minCoverage"][k], c)
            for k in ("population", "employed", "treasuryCents"):
                period[k] = state[k]
        if state["tick"] in samples:
            path.append(
                dict(
                    tick=state["tick"],
                    population=state["population"],
                    treasuryCents=state["treasuryCents"],
                    happinessBasisPoints=state["happinessBasisPoints"],
                    employed=state["employed"],
                    jobs=state["jobs"],
                    coverage=coverage,
                )
            )
        sim.log.clear()
    for period in totals.get("periods", []):
        period["meanHappiness"] = period.pop("moodSum") // (
            period["last"] - period["first"] + 1
        )
    totals["meanHappiness"] = happiness // days
    totals["endingCents"] = sim.s["treasuryCents"]
    return path, totals


def compare(initial, alternate, days, boundaries=None):
    baseline, base = simulate(City(deepcopy(initial)), days, boundaries=boundaries)
    plan, changed = simulate(alternate, days, boundaries=boundaries)
    return dict(baseline=baseline, plan=plan, summary=dict(baseline=base, plan=changed))


def search(state, b):
    """Bounded exhaustive search. Two builds, including repetitions, plus two policies."""
    fields(b, "expectedTick ticks budgetCents objective", "expectedSeq")
    days = number(b["ticks"], 1, 365)
    budget = number(b["budgetCents"], 0, state["treasuryCents"])
    objective = b["objective"]
    check(objective in ("reliability", "happiness", "treasury"))
    options = []
    entries = catalog_entries(state["extensions"])
    x = state["extensions"]
    for size in range(3):
        for buildings in combinations_with_replacement(entries, size):
            cost = sum(entries[k]["costCents"] for k in buildings)
            if cost > budget:
                continue
            for save in (False, True):
                for reserve in sorted({0, 10000, x.get("reserveBasisPoints", 0)}):
                    actions = [
                        dict(type="build", params=dict(buildingType=k))
                        for k in buildings
                    ]
                    if save != x["conservation"]:
                        actions.append(
                            dict(type="conservation", params=dict(enabled=save))
                        )
                    if reserve != x.get("reserveBasisPoints", 0):
                        actions.append(
                            dict(
                                type="set_reserve",
                                params=dict(targetBasisPoints=reserve),
                            )
                        )
                    city = City(deepcopy(state))
                    for i, action in enumerate(actions):
                        city.action(dict(action, actionId=str(i)))
                    _, r = simulate(city, days, False)
                    options.append(dict(actions=actions, costCents=cost, summary=r))

    def rank(item):
        r = item["summary"]
        service = (r["shortageDays"], -r["worstCoverage"])
        mood = -r["meanHappiness"]
        cash = -r["endingCents"]
        leading = {"reliability": service, "happiness": (mood,), "treasury": (cash,)}[
            objective
        ]
        return (
            leading
            + (r["unpaidDays"],)
            + service
            + (mood, cash, item["costCents"], len(item["actions"]))
        )

    # Omit equivalent outcomes so a tie does not hide alternative investments.
    winners = []
    seen = set()
    for item in sorted(options, key=rank):
        score = rank(item)[:-2]
        if score not in seen:
            winners.append(item)
            seen.add(score)
        if len(winners) == 3:
            break
    return dict(evaluated=len(options), choices=winners)
