"""Optional UI test. Install Playwright separately and set CHROME_PATH or install Chromium."""

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright
from server import BASE, Handler, Server, initialize
from scenario import inspect_events


def run(page):
    def click(sel):
        page.locator(sel).first.click()

    def check_layout(name):
        page.wait_for_timeout(180)
        if os.getenv("CITYMESH_CAPTURE"):
            page.screenshot(path=f"{os.environ['CITYMESH_CAPTURE']}/{name}.png")
        if page.locator("dialog").is_visible():
            assert page.locator("dialog").evaluate(
                "el=>el.scrollWidth<=el.clientWidth"
            ), name

    page.set_default_timeout(6000)
    check_layout("start")
    click("[name=randomEvents]")
    click("#create button")
    click('[data-step="7"]')
    page.wait_for_selector("#day:has-text('Day 7')")
    click("[data-open=events]")
    click("#event button")
    click('[data-step="7"]')
    page.wait_for_selector("#day:has-text('Day 14')")
    check_layout("blackout")
    click("[data-open=report]")
    check_layout("report")
    assert "0%" in page.inner_text("#content")
    click(".close")
    for day in (44, 74, 104, 134):
        click('[data-step="30"]')
        page.wait_for_selector(f"#day:text-is('Day {day}')")
    click("[data-open=trends]")
    click("#older")
    click("#firstLoss")
    assert "Day 8" in page.inner_text("#review")
    assert "10,050 kWh" in page.inner_text("#review")
    check_layout("review")
    click("#newer")
    page.wait_for_selector("#review:has-text('Day 134')")
    page.fill("#jump input", "8")
    click("#jump button")
    page.wait_for_selector("#review:has-text('Day 8')")
    assert "10,050 kWh" in page.inner_text("#review")
    click(".close")
    assert page.inner_text("#day") == "Day 134"
    click("[data-open=events]")
    page.set_input_files("#file", "fixtures/scenarios/example-dry-season.json")
    click("#impact")
    page.wait_for_selector("#values")
    check_layout("impact")
    assert "28" in page.inner_text("#content")
    click("#schedule")
    click("[data-open=forecast]")
    click("#optimize")
    click("#find")
    page.wait_for_selector("[data-result]")
    check_layout("choices")
    assert "76 plans" in page.inner_text("#content")
    page.fill("[name=budget]", "0")
    assert page.locator("[data-result]").count() == 0, "Outdated budget results"
    click("#find")
    page.wait_for_selector("[data-result]")
    page.select_option("#goal", "treasury")
    assert page.locator("[data-result]").count() == 0, "Outdated goal results"
    page.select_option("#goal", "reliability")
    page.fill("[name=budget]", "20000")
    click("#find")
    click('[data-result="0"]')
    page.wait_for_selector("#apply")
    page.select_option("#measure", "coverage")
    check_layout("compare")
    assert page.locator("#apply").bounding_box()["y"] < 670
    click("#isolate")
    page.wait_for_selector("[data-drop='2']")
    check_layout("omissions")
    assert page.locator("#effects tbody tr td:nth-child(2)").all_text_contents() == [
        "0",
        "10",
        "6",
        "10",
    ]
    click("[data-drop='1']")
    page.wait_for_selector("#apply")
    assert "207,447.11 cr" in page.inner_text("#compare")
    click("#restorePlan")
    page.wait_for_selector("#apply")
    assert "204,003.08 cr" in page.inner_text("#compare")
    click("#apply")
    click('[data-step="30"]')
    page.wait_for_selector("#day:has-text('Day 30')")
    check_layout("after")
    click("[data-open=trends]")
    page.wait_for_selector("text=City trends")
    assert page.inner_text("#content").count("0 shortage days") == 3
    click(".close")
    click("#world")
    click("[data-open=fork]")
    click("#fork button")
    page.wait_for_selector("#world:has-text('branch')")
    page.reload()
    page.wait_for_selector("#world:has-text('branch')")
    click("[data-open=policy]")
    page.fill("[name=reserve]", "0")
    click("#policy button")
    click("[data-open=events]")
    click("#dry")
    click("#run")
    page.wait_for_selector("text=City trends")
    assert page.inner_text("#day") == "Day 90"
    click(".close")
    click("#world")
    click("[data-open=create]")
    page.select_option("#preset", "3")
    click("[name=randomEvents]")
    click("#create button")
    page.wait_for_selector("#day:text-is('Day 0')")
    click("#zones")
    check_layout("zones")
    for layer, label in [
        ("vacancies", "open"),
        ("seekers", "seeking"),
        ("housing", "spare"),
        ("transit", "unserved"),
    ]:
        page.select_option("#layer", layer)
        page.wait_for_selector(f"#pins .pin:has-text('{label}')")
    page.select_option("#layer", "routes")
    # Project the centre of block H9 through the initial isometric view.
    rect = page.locator("#city").bounding_box()
    page.mouse.click(rect["width"] / 2 - 140, rect["y"] + rect["height"] * 0.48 - 72.8)
    page.wait_for_selector("#facility")
    assert "Greenfield" in page.inner_text("#content")
    page.fill("#quantity", "2")
    check_layout("parcel")
    click("#testProject")
    page.wait_for_selector("#apply")
    click("#apply")
    page.wait_for_selector('#pins [data-block="7,8"]')
    click('[data-step="7"]')
    page.wait_for_selector("#day:has-text('Day 7')")
    click('#pins [data-block="7,8"]')
    click("[data-upgrade=housing]")
    check_layout("upgrade")
    click("#place")
    click('[data-step="7"]')
    page.wait_for_selector("#day:has-text('Day 14')")
    page.reload()
    page.wait_for_selector('#pins [data-block="7,8"]')
    assert "↑" in page.inner_text("#pins")
    click("[data-open=people]")
    check_layout("households")
    assert "Household budget" in page.inner_text("#content")
    click("[data-open=transit]")
    check_layout("transit")
    click("[data-line]")
    click(".impact summary")
    assert "Travel costs" in page.inner_text("#content")
    click("#apply")
    click('[data-step="1"]')
    page.wait_for_selector("#day:has-text('Day 15')")
    click("[data-open=people]")
    assert "Bus passengers" in page.inner_text("#content")
    click("dialog [data-open=policy]")
    click("[name=relief]")
    click("#policy button")
    page.wait_for_selector("#resources:has-text('Support')")
    click("[data-open=events]")
    page.select_option("#type", "x_heatwave")
    assert page.input_value("[name=waterBasisPoints]") == "17500"
    page.set_input_files("#file", "practice/heat.json")
    click("#impact")
    click("#phases summary")
    assert "heat:1" in page.inner_text("#phases")
    assert "Days 8–10" in page.inner_text("#phases")
    check_layout("phases")
    click("#run")
    page.wait_for_selector("#day:text-is('Day 35')")
    page.wait_for_selector("#review")
    page.fill("#jump input", "8")
    click("#jump button")
    assert "Electricity demand 163.33%" in page.inner_text("#review")
    click(".close")
    click("[data-open=events]")
    page.set_input_files("#file", "practice/aid.json")
    click("#impact")
    click("#phases summary")
    assert "aid:1" in page.inner_text("#phases")
    click("#schedule")
    page.wait_for_selector("#modal", state="hidden")
    click('[data-step="7"]')
    page.wait_for_selector("#day:text-is('Day 42')")
    click("[data-open=report]")
    assert "Emergency grant" in page.inner_text("#content")
    assert "+500 cr" in page.inner_text("#content")
    click(".close")
    click("[data-open=events]")
    page.select_option("#practice", "compound")
    click("#tryScenario")
    click("#impact")
    click("#phases summary")
    assert "Work stoppage days" in page.inner_text("#phases")
    click("#schedule")
    page.wait_for_selector("#day:text-is('Day 0')")
    click("[data-open=build]")
    click("[data-build=housing]")
    page.fill("#quantity", "2")
    assert "Operating from day 8" in page.inner_text("#estimate")
    click("#place")
    click('[data-step="7"]')
    page.wait_for_selector("#day:text-is('Day 7')")
    click("[data-open=report]")
    text = page.inner_text("#content")
    assert "industrial shifts unpaid" in text and "out of the workforce" in text
    assert "Output per worker 55%" in text and "original capacity lost" in text
    check_layout("compound")
    assert "10,800" in page.inner_text("#outputTable")
    assert "1,188" in page.inner_text("#outputTable")
    click(".close")
    page.reload()
    page.wait_for_selector("#day:text-is('Day 7')")
    click("[data-open=build]")
    assert "Housing · 2 built" in page.inner_text("#content")
    click("[data-build=housing]")
    assert "Operating from day 11" in page.inner_text("#estimate")
    click(".close")
    click("#world")
    click("[data-open=create]")
    click("[name=randomEvents]")
    click("#create button")
    page.wait_for_selector("#day:text-is('Day 0')")
    for quantity in (2, 3):
        click("[data-open=build]")
        click("[data-build=factory]")
        page.fill("#quantity", str(quantity))
        assert f"+{quantity * 120} jobs" in page.inner_text("#estimate")
        click("#place")
        page.wait_for_selector("#modal", state="hidden")
    pin = page.locator('#pins [data-block="9,7"]')
    assert "Building factory ×5" in pin.inner_text(), (
        pin.inner_text(),
        page.inner_text("#alert"),
    )
    assert "5 under construction" in page.inner_text("#alert")
    click("#jobSummary")
    assert "Day 7" in page.inner_text("#content")
    click(".close")
    for day in range(1, 8):
        click('[data-step="1"]')
        page.wait_for_selector(f"#day:text-is('Day {day}')")
        if day == 6:
            assert page.inner_text("#totalJobs") == "600"
            click("#jobSummary")
            assert "+600 jobs from completed work" in page.inner_text("#content")
            click(".close")
    assert page.inner_text("#totalJobs") == "1,200"
    assert page.inner_text("#filledJobs") == "624"
    assert page.inner_text("#vacantJobs") == "576"
    check_layout("jobs")
    click("#jobSummary")
    assert "600 at player factories" in page.inner_text("#content")
    click(".close")
    click("[data-open=why]")
    assert "1,200 jobs" in page.inner_text("#content")
    click(".close")
    click("[data-open=events]")
    drill = json.loads(Path("practice/strike.json").read_text(encoding="utf-8"))
    drill["runTicks"] = 215
    page.set_input_files(
        "#file",
        dict(
            name="resume.json",
            mimeType="application/json",
            buffer=json.dumps(drill).encode(),
        ),
    )
    # Request a pause during the first batch, even on very fast machines.
    page.evaluate("""() => {
        const watcher = new MutationObserver(() => {
          const stop = document.querySelector("#stopRun");
          if (stop) { watcher.disconnect(); stop.click(); }
        });
        watcher.observe(document.body, {subtree:true, childList:true});
    }""")
    click("#run")
    page.wait_for_selector("#day:text-is('Day 100')")
    worlds_url = page.url.rstrip("/") + BASE
    paused = page.request.get(worlds_url).json()["worlds"]
    world_id = paused[-1]["worldId"]
    page.reload()
    page.wait_for_selector("#resume:has-text('115d left')")
    click("#resume")
    page.wait_for_selector("#review")
    assert page.inner_text("#day") == "Day 215"
    assert not page.locator("#resume").count()
    finished = page.request.get(worlds_url).json()["worlds"]
    assert len(finished) == len(paused) and finished[-1]["worldId"] == world_id
    events = page.request.get(
        worlds_url + "/" + world_id + "/history?kind=event"
    ).json()["entries"]
    assert len(events) == 1


def rehearse(page, path):
    """Compare the browser import to an independent run via contract calls only."""
    file = json.loads(path.read_text(encoding="utf-8-sig"))
    info = inspect_events(file)
    if info["missing"]:
        raise ValueError(f"Implement these event types first: {info['missing']}")
    if info["reviewSchemas"]:
        print("Review schemas", info["reviewSchemas"])
    base = page.url.rstrip("/") + BASE

    def api(route="", body=None):
        url = base + route
        res = (
            page.request.get(url) if body is None else page.request.post(url, data=body)
        )
        assert res.ok, (route, res.text())
        result = res.json()
        res.dispose()
        return result

    config = file.get("world")
    page.set_default_timeout(120000)
    page.locator("#create button").click()
    page.wait_for_selector("#day:text-is('Day 0')")
    start = 0
    if config is None:
        world = api()["worlds"][-1]
        initial = api("/" + world["worldId"])
        config = {
            key: initial[key]
            for key in ("name", "seed", "randomEvents", "taxRateBasisPoints")
        }
        config.update(
            initialPopulation=initial["population"],
            initialTreasuryCents=initial["treasuryCents"],
        )
        start = 7
        page.locator('[data-step="7"]').click()
        page.wait_for_selector("#day:text-is('Day 7')")
    before = api()
    page.locator("[data-open=events]").first.click()
    page.set_input_files("#file", str(path))
    page.wait_for_selector("#impact, #err:not(:empty)")
    assert not page.inner_text("#err"), page.inner_text("#err")
    if 1 <= file["runTicks"] <= 10000:
        page.click("#impact")
        page.wait_for_selector("#phases, #err:not(:empty)")
        assert not page.inner_text("#err"), page.inner_text("#err")
        assert api() == before
    page.click("#run")
    page.wait_for_selector("#review, #err:not(:empty)")
    assert not page.inner_text("#err"), page.inner_text("#err")
    live = "/" + api()["worlds"][-1]["worldId"]
    twin = "/" + api("", config)["worldId"]
    if start:
        api(twin + "/advance", dict(ticks=start))
    for item in file["events"]:
        event = dict(item["event"], startTick=start + item["offsetTicks"])
        api(twin + "/events", event)
        assert api(twin + "/events", event)["replayed"]
    end = start + file["runTicks"]
    for tick in range(start, end, 1000):
        api(twin + "/advance", dict(expectedTick=tick, ticks=min(1000, end - tick)))

    def match(suffix):
        left, right = api(live + suffix), api(twin + suffix)
        right["worldId"] = left["worldId"]
        assert left == right, f"Different browser and contract responses at {suffix}"
        return left

    assert match("")["tick"] == end
    for first in range(0, end + 1, 250):
        match(f"/metrics?fromTick={first}&toTick={min(first+249,end)}")
    cursor = 0
    while cursor is not None:
        cursor = match(f"/history?afterSeq={cursor}&limit=500")["nextAfterSeq"]
    print(f"{path.name} matched through day {end} including all metrics and history")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, Server(
        ("127.0.0.1", 0), Handler
    ) as server, sync_playwright() as pw:
        server.database = Path(temp) / "smoke.sqlite"
        initialize(server.database)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_PATH"))
        page = browser.new_page(viewport=dict(width=1280, height=720))
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{server.server_port}")
        try:
            if len(sys.argv) == 2:
                rehearse(page, Path(sys.argv[1]))
            else:
                run(page)
            assert not errors, errors
            print("Browser smoke passed")
        finally:
            if errors:
                print(errors)
            browser.close()
            server.shutdown()
