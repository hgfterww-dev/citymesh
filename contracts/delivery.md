# CityMesh delivery contract

How the grader sets up, starts, tests and stops your product. The simulation contract is
in `openapi.yaml` and `world-state.md`; the challenge is in `REQUIREMENTS.md`. The key words
MUST, MUST NOT and MAY mean what they say.

## Manifest (`citymesh.json`)

Your repository root MUST contain `citymesh.json`:

```json
{
  "setup": ["bun", "run", "setup"],
  "start": ["bun", "run", "start"],
  "test": ["bun", "test"],
  "env": { "NODE_ENV": "production" }
}
```

| Key | Required | Contract |
| --- | --- | --- |
| `setup` | yes | Installs every dependency and builds everything. Internet is available. At most 15 minutes. Running it twice is harmless. |
| `start` | yes | Starts the whole product (API and web UI) in the foreground and keeps running until stopped. MUST work with the network disabled. |
| `test` | yes | Runs your automated tests. Exit code `0` only when they all pass. MUST work with the network disabled. At most 10 minutes. |
| `env` | no | Extra environment variables, string to string. No secrets. MUST NOT set `PORT` or `CITYMESH_DATA_DIR`. |

Each command is a JSON array of strings (argv), executed directly with the repository root
as working directory. It is **not** passed to a shell: no `&&`, pipes, redirection,
globbing or `$VAR` expansion. The first element is a program found on `PATH` (Windows
`.exe`/`.cmd` suffixes are resolved for you) or a path relative to the repository root
written with `/`. The first element `python` always means the Python 3 interpreter that
runs the checks (Python 3.12 on the grading runner), whatever it is called on your system.
To run several steps, point the command at one script of your own (a package script, or a
small launcher such as `["python", "tools/setup.py"]`). No `.sh`, `.bat` or `.ps1` file is
required.

A minimal manifest for a Python app using `uv`:

```json
{
  "setup": ["uv", "sync", "--frozen"],
  "start": ["uv", "run", "--no-sync", "python", "-m", "citymesh"],
  "test": ["uv", "run", "--no-sync", "pytest", "-q"]
}
```

## Environment

The grader sets, for every command:

- `PORT` (when you run it yourself, default to `8080`): the API and the web UI are both
  served on this port, on `127.0.0.1`.
- `CITYMESH_DATA_DIR` (absolute path): all persistent data, including SQLite files, lives
  under this directory. An empty directory means "no worlds yet".

## Readiness

`GET /health/ready` answers `200 {"status":"ready"}` within 60 seconds of `start` being
launched, and only once every contract endpoint works (including persisted worlds).
`GET /` answers `200` with the web UI (HTML), following redirects.

## Stopping and durability

`start` is launched as the leader of a new process group. On Linux and macOS the grader
sends `SIGTERM` to the whole group; on Windows (when you run the acceptance check there) it
sends `CTRL_BREAK_EVENT`. Your app exits within 10 seconds; after that every remaining
process of the group is killed (`SIGKILL`, or `taskkill /T /F` on Windows). The app counts
as stopped when the started process and all its children are gone. Everything acknowledged
with a `2xx` response before the stop signal is present after the next start (INV-15); the
simplest way is to make every write durable before answering.

## Grading runner

Your product is graded on a GitHub-hosted Ubuntu 24.04 x64 runner (standard runner for
private repositories: 2 vCPU, 8 GB RAM, 14 GB SSD, no GPU), a throwaway machine with no
secrets, from a clean checkout. Your app runs next to the checks, as the same OS user. Only
the commands in `citymesh.json` are executed.

- On `PATH`: `git`, Python 3.12 with `pip` and `venv`, `uv`, Node.js 24 with `npm`, Bun 1.x.
- Other toolchains (Go, Rust, Java, .NET, ...) are allowed: `setup` installs them from
  public registries or official installers into your user account (no `sudo`).
- Docker is not promised. Network access is expected only to package registries during
  `setup`; `start` and `test` run with network access not guaranteed.
- Limits: `setup` 15 minutes, ready 60 seconds, `test` 10 minutes, the whole product part
  of the run 40 minutes.
- Your product's budget is 4 GB of RAM on that runner, measured for the whole machine, so
  everything your commands start counts.

## No external services

The product MUST NOT need any hosted service, paid API, AI API key, account, GPU or internet
access after `setup`. Docker may be used in your own development but no `citymesh.json`
command may depend on it. Optional AI-powered features are allowed if the product works
fully without them.

## Platforms and portability

A desktop browser (current Chrome or Firefox, 1280x720 or larger) is required; mobile
layouts, native apps and PWAs are optional. Develop natively on Windows, macOS or Linux;
WSL and Docker are not needed. The final commit is graded on Linux, so:

- File names are case-sensitive there: import paths MUST match the case on disk.
- Build paths with `/` or your language's path library, never `\`; no absolute paths.
- Do not commit dependency folders, build output or OS-specific binaries. Commit lockfiles.
- Line endings are LF; keep the template's `.gitattributes` (`* text=auto eol=lf`).
- No Windows-only or macOS-only APIs in the server or simulation; the server MUST NOT need
  a GUI or an installed browser.
- Listen on `127.0.0.1` only; keep all data under `CITYMESH_DATA_DIR`.
- `python acceptance/check.py --manage` runs your `citymesh.json` commands natively on your
  machine, so most portability bugs show up before you push.

## What the automated checks cover

`acceptance/check.py` is the public subset; the hosted run uses the protected originals.
Each line is a behaviour of the contract, not a design instruction.

- Create: `POST /api/v1/worlds` answers `201` at tick `0` with `population` equal to
  `initialPopulation`, `treasuryCents` equal to `initialTreasuryCents`, one
  `initial_endowment` transaction (none when the treasury is `0`), and the config's `name`,
  `seed`, `randomEvents` and `taxRateBasisPoints` echoed. At tick `0` a city has production
  capacity for each required resource, jobs, businesses and housing for its population.
  Populations 1..10000 are accepted. Invalid configs give `400 invalid_request` and create
  nothing.
- Advance: `ticks` 1..1000; a metrics point per tick (INV-10); a wrong `expectedTick`
  gives `409 tick_conflict` and changes nothing; same config and requests give equivalent
  worlds with `randomEvents` true and false (INV-13).
- Resources: INV-02..INV-06 at every tick; imports are paid as `import` transactions; a
  full electricity `supply_shock` lowers goods production and, while a shortage exists,
  happiness.
- Money: INV-07 and INV-08 at every tick; the catalog lists `power_plant`, `water_works`,
  `factory` and `housing`; an accepted `build` deducts exactly the catalog `costCents` as
  one `construction` transaction; a building accepted at tick `t` counts in
  `buildings.built` from tick `t + buildTicks` and takes effect in the computation of tick
  `t + buildTicks + 1`; an unaffordable `build` gives `422 insufficient_funds`;
  `set_tax_rate` sets `taxRateBasisPoints`.
- Events: the four standard types behave as in world-state.md section 6 (scheduling,
  overlap, INV-16); unknown type `422 unsupported`; unknown resource or a `startTick` not in
  the future `422 invalid_event`; schema violations `400 invalid_request`;
  `randomEvents: false` produces no spontaneous events.
- Persistence: `GET /api/v1/worlds` lists every world; after a restart worlds, metrics and
  history are unchanged and a continued world equals a twin without a restart; worlds are
  isolated (INV-14).
- Contract: every endpoint exists and matches the schemas; fixed error shapes and
  status/code pairs; bodies over 65536 bytes give `413 payload_too_large`; actions and
  events are idempotent by key, also under concurrent identical requests (exactly one `201`,
  the rest `200` with `replayed: true`); concurrent requests to one world are serialized.
- Scale: for each mandatory fixture (`small-town-100`, `developing-city-1000`,
  `large-city-10000`), with `randomEvents` true and false, create the world and advance 1000
  ticks as ten requests of 100; every request answers within 120 seconds, invariants hold,
  and memory stays inside the 4 GB budget above. `metropolis-100000` is optional. Ticks per
  second and peak memory are measured on the runner; latency of the read endpoints is
  recorded.
- `fixtures/sequences/basic-sequence.json` runs literally.

"Twin" means a second world created with the same config and given the same requests except
for the one difference under test; twin checks use `randomEvents: false`.

## Scenario files

A dynamic challenge is a JSON file in the format of `fixtures/scenarios/example-dry-season.json`:

| Field | Meaning |
| --- | --- |
| `formatVersion` | `1`. |
| `scenarioId`, `title`, `summary` | Identification and a short description. |
| `world` | Optional world config. When present, the scenario runs in a new world created from it; otherwise it applies to an existing world. |
| `events` | List of `{offsetTicks, event}`. Applying the scenario at tick `t0` posts each `event` with `startTick = t0 + offsetTicks` (`offsetTicks >= 1`), in list order, with its `eventId` unchanged. Applying the same scenario twice to one world at the same tick is a replay and adds nothing; at a different tick it gives `409 idempotency_conflict`. |
| `runTicks` | How many ticks to advance after applying it. |
| `newEventTypes` | Event types the scenario introduces: `eventType`, `description`, `paramsSchema` (JSON Schema) and exact effect rules in the terms of world-state.md section 6. Empty when the scenario uses only standard types. |
| `observe` | What is evaluated. |

Published scenarios use the standard event types and at most a few new event types defined
in this format. How you support them is your design.
