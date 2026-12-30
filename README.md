[Watch the captioned demo · MP4](demo.mp4) · [Play via the running local server](http://127.0.0.1:8080/demo.mp4)

# CityMesh

Manage a city where power runs pumps, factories need water and electricity, and disrupted production costs jobs and tax revenue. Try a crisis on a copy, compare investments within a construction budget, then see whether reality matches the projection.

## Run

Use Python 3.10+ with its standard SQLite module. The target is Python 3.12 on Ubuntu. Setup checks the modules without downloads. Run the following from the repository root.

```text
python -m py_compile city.py events.py districts.py households.py rules.py planning.py server.py
python server.py
```

Open [CityMesh](http://127.0.0.1:8080) in Chrome or Firefox. The server binds to loopback. `PORT` defaults to 8080 and `CITYMESH_DATA_DIR` defaults to `data`. The SQLite save commits before each successful write response. Stop with Ctrl+C. Click the city name to switch saves or create an independent branch with the same history. The included MP4 can also be opened directly from a checkout without signing in.

## Build and manage a district

**City pulse → Total jobs** shows all operating positions. **Filled** counts employed residents. **Vacant** is the difference. **Workforce** includes both employed residents and those seeking work. Select the card to see business and factory jobs, jobseekers and expected openings. A completed factory starts hiring the next day. When everyone already has work, additional jobs remain vacant.

Select **Districts** to see four areas and their commuter flows. Switch the district layer to compare vacancies, jobseekers, housing pressure or commuters without seats. The default view shows trips. Thicker arrows carry more workers. Green means a bus line exists. Drag to pan and scroll to zoom. Click a land block to inspect local jobs, homes and projects. The original streets and buildings illustrate the city. Markers identify player projects.

- **Build** suggests a site with a 20% output bonus. Highlands favors electricity, Foundry manufacturing, Greenfield housing and Harbor water works and reservoirs. Prices are identical across districts. A factory near residents can save commuting costs even when its output is lower.
- **Quantity** lets you commission up to 100 units together if you can pay. **Preview in forecast** tests the exact site and quantity. Select a completed project's marker to upgrade units once. An upgrade costs 60% of construction, adds half the output and increases upkeep by one quarter of the original rate. It takes two days.
- **Residents** shows the district census, local hires, incoming and outgoing workers, payroll and household costs. Under **Bus routes**, preview a permanent line. Expand **Household impact** to compare travel costs, spending, staffing and housing in both futures.
- **Policies** includes payroll tax, jobseeker benefits, conservation and reserve buying. **?** opens the guide and tracks a goal of 30 consecutive days of full service and paid upkeep.

A useful scale check is to create a metropolis with 100,000 residents. Place two housing projects on H9 in Greenfield. Together they add 60,000 homes on day four if ordered on day zero. Upgrade one to add another 15,000. Watch commuting and travel costs as the district attracts new residents.

## Two experiments

**A blackout.** Create a city, turn random events off, advance seven days and open **Events**. Schedule the default ten-day electricity cut. Advance another seven days. **Day report** shows the operating balance, firms closing, stalled pumps and factories, and the import bill. Compare installed capacity before damage, available capacity after operating limits and actual production. Older saves may lack the installed figure until the next day. **Why?** explains the happiness deductions. **Details** shows how stocks and imports meet demand. Advance one week to compare recovery. Drag or zoom the map. Right Arrow advances one day and Shift+Right advances seven. Automatic play pauses at the onset of a shortage or unpaid upkeep.

**Investigate a past loss.** Open **Trends** after the third week. Choose **First disruption in view** to inspect day 8. In the default city with random events off, a 10,050 kWh shortfall closes four firms and leaves 552 workers on payroll. Compare days 7 and 8 with the slider. Follow taxes, disposable income and the share of tomorrow's optional demand households can afford. Each chart covers the indicated window of up to 100 days. Use **Earlier**, **Later** or enter any past day and press **Go**. Reading the historical record leaves the live city unchanged.

**Prepare for drought.** Open **Events → Dry season scenario → Compare with no disruption**. The 90-day comparison changes no saves. Choose **Schedule only** to create a separate city. In **Forecast → Find plans** keep 30 days, a 20,000-credit construction cap and the fewest-shortage-days objective. Review the first option. Change the graph to **Weakest supply** and inspect individual days with the slider.

For this fixture, 76 options qualify. The top 30-day plan orders water works and a reservoir for 13,500 credits and targets full reserves.

| Outcome | Existing policy | Selected plan |
| --- | ---: | ---: |
| Days with shortages | 19 | 0 |
| Day 30 happiness | 41.64% | 74.28% |
| Day 30 employed | 336 | 684 |
| Closing credits | 208,830.33 | 204,003.08 |

**Test the longer horizon before committing.** Change the horizon to 90 days. The same plan now has eight shortage days. Run **Find plans** again with the same budget. The first recommendation switches to housing, a reservoir, conservation and full reserves. Upfront cost falls to 10,000 credits. Apply it and advance 30 days three times. The expected result is zero shortage days, 1,369 residents and 254,886.21 credits. Check **Trends** and **Ledger** against the forecast.

### Which decisions actually matter?

In the 90-day recommendation choose **Test each decision**. Each row drops just one action and keeps all other decisions in order. Select **Review** to inspect that variant day by day. **Restore full plan** returns to the original forecast before you commit. All rows are read-only simulations.

| Omitted decision | Shortage days | Days households cannot cover essentials | Mean happiness | Closing credits |
| --- | ---: | ---: | ---: | ---: |
| None | 0 | 0 | 79.00% | 254,886.21 |
| Housing | 0 | 0 | 74.28% | 260,884.76 |
| Reservoir | 10 | 7 | 75.60% | 253,483.53 |
| Conservation | 19 | 22 | 73.33% | 217,068.80 |
| Full reserve purchases | 18 | 13 | 74.56% | 248,712.21 |

If cash matters most, omitting housing saves 5,998.55 credits by day 90 while preserving supply. Residents lose 4.72 percentage points of mean happiness. Removing the reservoir costs more by day 90 despite saving its purchase price. These effects depend on the remaining actions and cannot be summed. Run `python -m unittest test_city.Contract.test_omissions_match_actual_branch_days` to check both horizons against seven separately executed cities.

## Scenario files

Import version 1 JSON under **Events** or use the CLI against a running server. The first command previews two futures without saving. The second schedules the events, advances and checks daily cash and stock equations, totals and forecast samples. It creates a new city when the file contains a world config. Otherwise provide `--world ID` from [the world list](http://127.0.0.1:8080/api/v1/worlds).

```text
python scenario.py fixtures/scenarios/example-dry-season.json
python scenario.py fixtures/scenarios/example-dry-season.json --run
```

Offsets are relative to the starting day. Order and event IDs are preserved. Preview and CLI comparison cover 1–10,000 days. The UI can schedule longer runs in batches. Pause **Schedule and run** at a batch boundary and select **Resume scenario** in City pulse to continue without scheduling events twice. The target day is stored in this browser for this local address and city. Clearing browser storage removes the shortcut. The city and scheduled events remain in SQLite. The four standard event types are implemented. New semantics require explicit code and tests. The two event-day challenge files were unavailable on 17 December.

### Rehearse dynamic scenarios

The [rehearsal guide](practice/README.md) covers inspection, adding rules and checking the result. Try [heat](practice/heat.json) for a new city or [aid](practice/aid.json) for an existing one. These are original exercises. Under **Compare with no disruption**, expand **Event timeline** to compare shortages, minimum service, household happiness, import bills, grants, employment and treasury across event boundaries. The CLI also reconciles every simulated day's treasury change against the transaction history.

```text
python scenario.py practice/heat.json --inspect
python scenario.py practice/heat.json --run
python browser_smoke.py practice/heat.json
```

Inspection needs no running server. The second command uses the running local API. The third uses the optional browser tools below with isolated storage.

### Five disruption drills

Open **Events → Practice scenario**, choose a drill and select **Preview practice**. These exercises use a new 1,000-person city. The **Disruption** selector below schedules a single event in your current city. Inputs use 10,000 basis points for 100%.

| Drill | What to look for |
| --- | --- |
| [Epidemic](practice/epidemic.json) | Available labour falls from 620 to 310 on day 2. Water demand rises to 168,000 L. The temporary effects end after day 8. |
| [Strike](practice/strike.json) | Power crews work 20% of shifts on days 4–9. Lost shifts reduce pay, pumps slow and stored water cushions the initial shock. |
| [Productivity](practice/productivity.json) | On days 6–12 each network retains 55% of capacity. Compare gross pay, imports and next-day purchases. |
| [Destruction](practice/destruction.json) | Day 5 permanently removes 100,800 L/day of original pumping capacity. Two Harbor water works more than replace it. Stored water survives. |
| [Construction delay](practice/construction_delay.json) | Choose **Schedule only** and order two housing complexes at H9 on day zero. Work stops on days 2–5. The order completes on day 7 and adds 600 homes on day 8. Without an order only the work calendar changes. |
| [Compound](practice/compound.json) | Run all five together. Check **Trends** on day 7 for 310 absent workers and 41 unpaid industrial shifts. After day 12 the damage persists even as staffing and productivity recover. |

The catalog and site estimate include announced stoppages. Ordinary single builds keep their quoted dates. Batches and upgrades can be delayed by subsequent announcements. Overlapping pauses count once. A 30-day delivery guarantee caps all orders. The day report and historical inspection distinguish paid workers from employment and show permanent losses separately from temporary supply shocks.

## Architecture

- [city.py](city.py) implements the integer simulation. [districts.py](districts.py) manages sites, commuter matching and construction. [households.py](households.py) settles wages, tax, transfers and spending. [events.py](events.py) supplies event schemas and effects for both forecasts and live days. [rules.py](rules.py) validates requests. [Development report](DEVELOPMENT.md) covers the model, rounding, trade-offs and evidence.
- [planning.py](planning.py) uses the same day transition on independent copies. It supports manual plans, a bounded search and paired scenarios.
- [server.py](server.py) exposes the [HTTP contract](contracts/openapi.yaml), [readiness](http://127.0.0.1:8080/health/ready), static files and durable SQLite transactions.
- [app.js](app.js) presents server state. [map.js](map.js) draws an original Canvas illustration with live district markers and commuter arrows. [blocks.js](blocks.js) handles site inspection, orders and household reports. Power, water and goods are pooled citywide.

The extra POST routes below use JSON. World routes are relative to `/api/v1/worlds/{id}`. Pass `expectedTick` and, for same-day protection, `expectedSeq` from `extensions.seq`. Both are required for a fork.

| Route | Additional fields and effect |
| --- | --- |
| `/forecast` | `ticks` (1–365), `actions` (up to 30 keyed requests). Compare against unchanged policy. |
| `/search` | `ticks`, `budgetCents`, `objective` of reliability, happiness or treasury. Returns ranked choices. Assign fresh action IDs before applying. |
| `/plan` | `items` of keyed actions. Commits all together. |
| `/fork` | `name`. Copies state, metrics, replay keys and history to a new ID. |
| `/scenario` and `/preview` | `items` of events with absolute start days. Preview also takes `ticks`. |
| `/api/v1/scenarios` and `/api/v1/scenarios/preview` | Absolute routes for a new city. Supply `world` instead of revision fields. |

### Additional action bodies

Use the standard actions route with a fresh `actionId`, `type` and `params`. The catalog reports the current cost and sizing for each world.

| Type | Parameters |
| --- | --- |
| `build` | Standard `buildingType` and optional `location` with zero-based `x` and `y` from 0 to 15. Row 10 is the river. Omit the location to use the preferred district. |
| `build_batch` | Same fields plus integer `quantity` from 1 to 100. |
| `upgrade` | `buildingType`, `location` and `quantity` of eligible units. |
| `open_line` | Distinct `fromDistrict` and `toDistrict` indices, 0 Highlands, 1 Foundry, 2 Greenfield, 3 Harbor. |
| `relief`, `conservation` | Boolean `enabled`. |
| `set_reserve` | `targetBasisPoints` from 0 to 10,000. |

The API coordinate for H9 is `{"x":7,"y":8}`. A site can have multiple projects. The search uses preferred sites and individual purchases. Preview custom placements, batches, upgrades and bus lines manually.

## Verification

| What to check | Reproduction |
| --- | --- |
| Interdependence | Run `python -m unittest test_city.Contract.test_blackout_chain_against_matched_control` to compare production, firms, jobs, wages taxed, spending and migration with an unaffected twin. |
| Persistence | `test_restart_twins_across_scales_and_seed_boundaries` reopens SQLite with a pending project and a scheduled cut. The managed checker also restarts the process. |
| Concurrent decisions | `test_mixed_requests_match_a_serial_execution` reconstructs a parallel run from committed action ticks and checks every day against a serial twin. |
| Experimental planning | Follow the two experiments above. The [browser test](browser_smoke.py) checks historical inspection, changed budgets, plan execution, project upgrades and reopening a branch. |

```text
python -m unittest -v
python acceptance/check.py --manage --setup
python benchmark.py
```

The [manifest](citymesh.json) needs no third-party dependencies or external network. The optional [browser test](browser_smoke.py) uses separately installed Playwright and Chromium, or Chrome at `CHROME_PATH`. Run it with `python browser_smoke.py` after installing those tools. It uses an isolated database.

### Optional local Ubuntu rehearsal

From a committed checkout with a local Docker engine, run `python verify_ubuntu.py --build` to prepare Ubuntu 24.04 with Python 3.12, then repeat with `python verify_ubuntu.py`. Only the image build needs the internet. This developer tool sends a Git archive of local HEAD into an ephemeral container. Uncommitted changes, saved cities and Git history stay outside. It runs the manifest setup and tests, the managed acceptance check with setup again, then the scale benchmark. Docker is optional for development and absent from the product commands.

### Measured performance

[Benchmark](benchmark.py) on Windows with Python 3.14, using an isolated loopback server. Each cell is elapsed seconds for ten 100-day HTTP requests including commits. Creation and read probes are excluded from advance times.

| Residents | Random off | Random on |
| ---: | ---: | ---: |
| 100 | 0.430 | 0.529 |
| 1,000 | 0.442 | 0.393 |
| 10,000 | 0.385 | 0.419 |
| 100,000 | 0.396 | 0.462 |

The slowest 100-day advance took 68.9 ms. Peak resident memory of the combined client and server process was 64.46 MiB. This excludes the browser and other processes. The hosted runner remains unverified.

On local Docker Desktop, Ubuntu 24.04.5 x86-64 and Python 3.12.3, commit `7372a17` passed 41 tests and all 50 managed checks. With two pinned CPUs and a 4 GiB memory limit, the same 1,000-day benchmark measured the following times in seconds.

| Residents | Random off | Random on |
| ---: | ---: | ---: |
| 100 | 0.380 | 0.468 |
| 1,000 | 0.376 | 0.380 |
| 10,000 | 0.364 | 0.384 |
| 100,000 | 0.370 | 0.385 |

The slowest 100-day advance took 54.5 ms. The benchmark process peaked at 71.44 MiB resident. The container peak across tests, checks and benchmarks was 124,293,120 bytes including filesystem cache. These are local measurements on a shared machine.
