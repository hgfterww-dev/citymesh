"""Land use, district matching and project accounting. Locations index a 16 by 16 grid."""

from rules import Error

# Name, specialised asset, starting share of homes and jobs, default campus.
ZONES = [
    ("Highlands", "power_plant", 20, 20, 7, 7),
    ("Foundry", "factory", 15, 35, 9, 7),
    ("Greenfield", "housing", 40, 20, 7, 8),
    ("Harbor", "water_works", 25, 25, 8, 9),
]
PROJECTS = {
    # cost cents, days, daily upkeep cents, base yield, unit, specialty district
    "power_plant": (1200000, 5, 2400, 5000, "kWh/day", 0),
    "water_works": (800000, 4, 1800, 60000, "L/day", 3),
    "factory": (950000, 6, 2200, 1500, "goods/day", 1),
    "housing": (450000, 3, 1000, 250, "homes", 2),
    "reservoir": (550000, 3, 600, 360000, "L storage", 3),
}


def zone(location):
    return int(location["x"] >= 8) + 2 * int(location["y"] >= 8)


def key(location):
    return f"{location['x']},{location['y']}"


def default_site(kind):
    *_, x, y = ZONES[PROJECTS[kind][-1]]
    return dict(x=x, y=y)


def schedule_work(state):
    """Quote work days from tomorrow. Overlapping stoppages count once."""
    x, today = state["extensions"], state["tick"]
    stops = set()
    for e in state["activeEvents"]:
        if e["type"] == "x_construction_delay":
            stops.update(
                range(max(1, e["startTick"] - today), min(30, e["endTick"] - today) + 1)
            )
    times = {}
    if stops:
        work = 0
        for day in range(1, 31):
            if day not in stops:
                work += 1
                times[str(work)] = day
        for n in range(1, 1 + max(spec[1] for spec in PROJECTS.values())):
            times.setdefault(str(n), 30)
        x["constructionTimes"] = {
            str(n): times[str(n)] for n in {2, *(spec[1] for spec in PROJECTS.values())}
        }
    else:
        x.pop("constructionTimes", None)
    for project in x["projects"]:
        if "workLeft" in project:
            left = project["workLeft"]
            project["completeTick"] = min(
                project["deadline"], today + times.get(str(left), left)
            )


def catalog_entries(x):
    scale = x.get("designPopulation", 1000)

    def sized(amount):
        return max(1, amount * scale // 1000)

    result = {}
    times = x.get("constructionTimes", {})
    for kind, (cost, days, upkeep, capacity, unit, area) in PROJECTS.items():
        output = sized(capacity)
        jobs = sized(120) if kind == "factory" else 0
        result[kind] = dict(
            buildingType=kind,
            costCents=sized(cost),
            buildTicks=times.get(str(days), days),
            normalTicks=days,
            upkeepCentsPerTick=sized(upkeep),
            output=output,
            unit=unit,
            description=f"+{output:,} {unit}" + (f" and {jobs:,} jobs" if jobs else ""),
            district=area,
            location=default_site(kind),
            jobs=jobs,
            upgradeCents=sized(cost) * 3 // 5,
            upgradeUpkeep=sized(upkeep) // 4,
            upgradeTicks=times.get("2", 2),
            preferredOutput=output * 12 // 10,
        )
    return result


def initialize_land(state):
    x = state["extensions"]
    x.setdefault("lines", [])
    x.setdefault(
        "transit",
        dict(
            costCents=x["base"] * 300,
            upkeepCents=x["base"] * 4,
            seats=max(1, x["base"] // 4),
            fareCents=40,
            privateCents=120,
        ),
    )
    if "sites" in x:
        return
    x["sites"] = {}
    # Legacy saves did not keep coordinates for completed projects. Preserve their
    # original yields at neutral sites and their original catalog scale.
    for kind, n in state["buildings"]["built"].items():
        if n:
            pos = dict(x=6, y=9 if kind == "power_plant" else 7)
            x["sites"].setdefault(key(pos), {})[kind] = dict(count=n, upgraded=0)
    for project in x["projects"]:
        if project["location"]["y"] == 10:
            project["location"] = default_site(project["buildingType"])
    refresh_assets(state)


def refresh_assets(s):
    x = s["extensions"]
    entries = catalog_entries(x)
    assets = dict.fromkeys(PROJECTS, 0)
    assets.update(upkeep=0, jobs=[0] * 4, homes=[0] * 4)
    for code, site in x["sites"].items():
        i, j = map(int, code.split(","))
        area = zone(dict(x=i, y=j))
        for kind, units in site.items():
            spec = entries[kind]
            output = (
                spec["preferredOutput"] if spec["district"] == area else spec["output"]
            )
            n, u = units["count"], units["upgraded"]
            value = output * n + (output // 2) * u
            assets[kind] += value
            assets["upkeep"] += (
                spec["upkeepCentsPerTick"] * n + spec["upgradeUpkeep"] * u
            )
            if kind == "housing":
                assets["homes"][area] += value
            if kind == "factory":
                assets["jobs"][area] += spec["jobs"] * n + (spec["jobs"] // 2) * u
    x["assets"] = assets


def commission(city, action, params):
    state = city.s
    x = state["extensions"]
    kind = params["buildingType"]
    if kind not in PROJECTS:
        raise Error(422, "invalid_action", "Unknown building")
    spec = catalog_entries(x)[kind]
    pos = params.get("location", spec["location"])
    if pos["x"] >= 16 or pos["y"] >= 16 or pos["y"] == 10:
        raise Error(422, "invalid_action", "Choose a land block within the city limits")
    count = params.get("quantity", 1)
    upgrade = action == "upgrade"
    if upgrade:
        units = x["sites"].get(key(pos), {}).get(kind, {})
        pending = sum(
            p["quantity"]
            for p in x["projects"]
            if p.get("upgrade") and p["location"] == pos and p["buildingType"] == kind
        )
        available = units.get("count", 0) - units.get("upgraded", 0) - pending
        if count > available:
            raise Error(
                422,
                "invalid_action",
                "Only completed, unmodified buildings can be upgraded once",
            )
    days = spec["upgradeTicks" if upgrade else "buildTicks"]
    cost = count * spec["upgradeCents" if upgrade else "costCents"]
    tx = city.pay(
        "construction",
        -cost,
        ("Upgrade " if upgrade else "Build ") + f"{count} × {kind} at {key(pos)}",
    )
    project = dict(
        buildingType=kind,
        location=pos,
        quantity=count,
        upgrade=upgrade,
        completeTick=state["tick"] + days,
    )
    if action != "build":
        project.update(
            workLeft=2 if upgrade else PROJECTS[kind][1], deadline=state["tick"] + 30
        )
    x["projects"].append(project)
    if not upgrade:
        state["buildings"]["underConstruction"][kind] += count
    return project, tx


def complete(city):
    s = city.s
    x = s["extensions"]
    for p in x["projects"][:]:
        if "workLeft" in p and not x["daily"].get("workStopped"):
            p["workLeft"] -= 1
        if p["completeTick"] != s["tick"]:
            continue
        kind = p["buildingType"]
        count = p.get("quantity", 1)
        units = (
            x["sites"]
            .setdefault(key(p["location"]), {})
            .setdefault(kind, dict(count=0, upgraded=0))
        )
        if p.get("upgrade"):
            units["upgraded"] += count
        else:
            s["buildings"]["underConstruction"][kind] -= count
            s["buildings"]["built"][kind] += count
            units["count"] += count
        x["projects"].remove(p)
        x["activateTomorrow"] = True
        city.record(
            "notice",
            message=f"{count} × {kind} completed at {key(p['location'])}. Online tomorrow.",
        )


def split(total, weights):
    """Cumulative integer boundaries allocate every resident exactly once."""
    size = sum(weights)
    allocated = running = 0
    parts = []
    for weight in weights:
        running += weight
        end = total * running // size if size else 0
        parts.append(end - allocated)
        allocated = end
    return parts


def open_line(city, params):
    a, b = sorted([params["fromDistrict"], params["toDistrict"]])
    x = city.s["extensions"]
    if a == b or [a, b] in x["lines"]:
        raise Error(
            422, "invalid_action", "Choose two districts without an existing line"
        )
    tx = city.pay(
        "construction",
        -x["transit"]["costCents"],
        f"Bus line {ZONES[a][0]} to {ZONES[b][0]}",
    )
    x["lines"].append([a, b])
    return dict(fromDistrict=a, toDistrict=b, serviceTick=city.s["tick"] + 1), tx


def routes(outbound, inbound):
    """Match adjacent district pairs first, then diagonal pairs in index order."""
    waiting = outbound.copy()
    vacancies = inbound.copy()
    result = []
    for mask in (1, 2, 3):
        for a in range(4):
            b = a ^ mask
            n = min(waiting[a], vacancies[b])
            if n:
                result.append(dict(origin=a, destination=b, workers=n))
                waiting[a] -= n
                vacancies[b] -= n
    return result


def census(s):
    x = s["extensions"]
    assets = x["assets"]
    homes = split(x["base"] * 11 // 10, [r[2] for r in ZONES])
    jobs = split(s["businesses"] * 12, [r[3] for r in ZONES])
    homes = [a + b for a, b in zip(homes, assets["homes"])]
    jobs = [a + b for a, b in zip(jobs, assets["jobs"])]
    pop = split(s["population"], homes)
    workers = split(s["labourForce"], pop)
    local = [min(a, b) for a, b in zip(workers, jobs)]
    commuters = s["employed"] - sum(local)
    outbound = split(commuters, [a - b for a, b in zip(workers, local)])
    inbound = split(commuters, [a - b for a, b in zip(jobs, local)])
    x["commuters"] = commuters
    x["routes"] = routes(outbound, inbound)
    x["districts"] = [
        dict(
            name=row[0],
            residents=pop[i],
            homes=homes[i],
            jobs=jobs[i],
            workforce=workers[i],
            local=local[i],
            outbound=outbound[i],
            inbound=inbound[i],
        )
        for i, row in enumerate(ZONES)
    ]
