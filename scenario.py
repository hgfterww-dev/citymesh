"""Run a version-1 scenario against a local CityMesh HTTP server. Preview by default."""

import argparse
import json
import os
import re

from events import RULES
from http.client import HTTPConnection
from pathlib import Path


def inspect_events(file):
    """Report missing rules and schema drift before a new challenge is imported."""
    definitions = {e["eventType"]: e for e in file.get("newEventTypes", [])}
    used = {item["event"]["type"] for item in file["events"]}
    names = used | definitions.keys()
    return dict(
        scenarioId=file["scenarioId"],
        runTicks=file["runTicks"],
        missing=sorted(names - RULES.keys()),
        reviewSchemas=sorted(
            name
            for name in definitions
            if name in RULES
            and definitions[name].get("paramsSchema")
            != RULES[name].catalog(name)["paramsSchema"]
        ),
        definitions=list(definitions.values()),
        observe=file.get("observe", []),
    )


def execute(file, port, world=None, run=False):
    def api(path, body=None):
        connection = HTTPConnection("127.0.0.1", port, timeout=120)
        try:
            raw = (
                json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
                if body is not None
                else None
            )
            connection.request(
                "POST" if raw else "GET",
                "/api/v1/" + path,
                raw,
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            data = json.load(response)
            if response.status >= 400:
                error = data["error"]
                raise ValueError(error["code"] + " · " + error["message"])
            return data
        finally:
            connection.close()

    if (
        file["formatVersion"] != 1
        or type(file["runTicks"]) is not int
        or not 1 <= file["runTicks"] <= 10000
    ):
        raise ValueError(
            "Expected version 1 and 1 to 10000 days for comparative verification"
        )
    if "world" in file:
        if world:
            raise ValueError("Scenario supplies its own starting city. Omit --world.")
        start = 0
        target = "scenarios"
        payload = dict(world=file["world"])
    else:
        if not world or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", world):
            raise ValueError(
                "Provide --world ID for a scenario without a starting city"
            )
        target = "worlds/" + world
        city = api(target)
        start = city["tick"]
        payload = dict(expectedTick=start, expectedSeq=city["extensions"]["seq"])
    payload["items"] = []
    for item in file["events"]:
        offset = item["offsetTicks"]
        if type(offset) is not int or offset < 1:
            raise ValueError("offsetTicks must be a positive integer")
        payload["items"].append(dict(item["event"], startTick=start + offset))
    days = file["runTicks"]
    preview = api(target + "/preview", dict(payload, ticks=days))
    report = dict(
        scenarioId=file["scenarioId"],
        days=days,
        schedule=preview["schedule"],
        comparison=preview["summary"],
    )
    if not run:
        return report
    state = api(target + "/scenario" if world else target, payload)
    route = "worlds/" + state["worldId"]
    expected = {p["tick"]: p for p in preview["plan"]}
    shortage = tax = bills = matched = 0
    previous = state
    cursor = state["extensions"]["seq"]
    ledger_entries = 0
    for offset in range(0, days, 1000):
        count = min(days - offset, 1000)
        first = start + offset + 1
        state = api(route + "/advance", dict(ticks=count, expectedTick=first - 1))
        points = api(route + f"/metrics?fromTick={first}&toTick={first+count-1}")[
            "points"
        ]
        if len(points) != count:
            raise RuntimeError("Missing metrics")
        transactions = {}
        while True:
            page = api(
                route + f"/history?kind=transaction&limit=1000&afterSeq={cursor}"
            )
            for row in page["entries"]:
                day = row["tick"]
                transactions[day] = transactions.get(day, 0) + row["amountCents"]
                ledger_entries += 1
            if page["nextAfterSeq"] is None:
                break
            cursor = page["nextAfterSeq"]
        cursor = state["extensions"]["seq"]
        for p in points:
            tick = p["tick"]
            if tick != previous["tick"] + 1:
                raise RuntimeError("Day out of order")
            if (
                previous["treasuryCents"] + transactions.get(tick, 0)
                != p["treasuryCents"]
            ):
                raise RuntimeError(f"Ledger mismatch on day {tick}")
            if not (
                0 <= p["treasuryCents"]
                and 0 <= p["employed"] <= min(p["jobs"], p["labourForce"])
                and p["labourForce"] <= p["population"]
                and 0 <= p["happinessBasisPoints"] <= 10000
            ):
                raise RuntimeError(f"Invalid city state on day {tick}")
            coverage = min(p["extensions"]["coverage"].values())
            shortage += int(coverage < 10000)
            daily = p["extensions"]["daily"]
            tax += daily["taxCents"]
            bills += daily["importCents"]
            upkeep = daily["upkeepDueCents"] if p["extensions"]["upkeepPaid"] else 0
            if (
                p["treasuryCents"]
                != previous["treasuryCents"]
                + daily["taxCents"]
                + daily["grantCents"]
                - daily["importCents"]
                - daily.get("subsidyCents", 0)
                - upkeep
            ):
                raise RuntimeError(f"Budget mismatch on day {tick}")
            for k, r in p["resources"].items():
                if (
                    not (
                        0 <= r["served"] <= r["demand"]
                        and 0 <= r["produced"] <= r["productionCapacity"]
                        and 0 <= r["imported"] <= r["importLimit"]
                        and 0 <= r["stockEnd"] <= r["storageCapacity"]
                    )
                    or r["stockStart"] != previous["resources"][k]["stockEnd"]
                    or r["stockStart"] + r["produced"] + r["imported"]
                    != r["served"] + r["stockEnd"] + r["exported"]
                ):
                    raise RuntimeError(f"{k} flow mismatch on day {tick}")
            if tick in expected:
                actual = dict(p, coverage=coverage)
                if any(actual[k] != v for k, v in expected[tick].items()):
                    raise RuntimeError(f"Forecast mismatch on day {tick}")
                matched += 1
            previous = p
    totals = preview["summary"]["plan"]
    if (shortage, tax, bills, matched) != (
        totals["shortageDays"],
        totals["taxCents"],
        totals["importCents"],
        len(expected),
    ):
        raise RuntimeError("Run totals diverged from the forecast")
    report.update(
        worldId=state["worldId"],
        verifiedDays=days,
        matchedSamples=matched,
        verifiedTransactions=ledger_entries,
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8080")))
    parser.add_argument(
        "--world", help="Existing world id if the file does not supply a new city"
    )
    parser.add_argument(
        "--run", action="store_true", help="Commit events and advance after preview"
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="List missing event rules and schema differences offline",
    )
    args = parser.parse_args()
    if args.inspect and args.run:
        parser.error("--inspect and --run are mutually exclusive")
    try:
        file = json.loads(args.scenario.read_text(encoding="utf-8-sig"))
        report = (
            inspect_events(file)
            if args.inspect
            else execute(file, args.port, args.world, args.run)
        )
        print(json.dumps(report, indent=2))
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Scenario error: {exc}\n")
