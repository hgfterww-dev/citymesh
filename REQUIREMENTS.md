# CityMesh: Living City Simulator

**Requirements, version 1.1**

**Implementation period:** Thursday 17 December 2026, 11:00 to Sunday 20 December 2026, 11:00 (Asia/Bishkek, UTC+06:00).
**Dynamic challenges:** Friday 18 December 11:00 and Saturday 19 December 11:00, on the event page.

The key words MUST, MUST NOT and MAY mean what they say. Everything not stated here is your
decision.

## Mission

Build a living city that a player can watch and steer in a web browser. Citizens,
businesses, infrastructure, resources and the government budget influence one another over
simulated time, and what happens comes from simulation rules, not from scripted sequences or
hand-edited numbers.

Everyone exposes the same HTTP contract, so that every city can be run, tested and compared
the same way. Everything behind that contract is yours: the models, the game design, the
architecture, the technology and the way you work.

## Core requirements

1. **Create worlds** from a config and a seed (`fixtures/worlds/` has four ready configs).
   The same config and seed always describe the same starting city.
2. **Simulate a population** with housing, employment and businesses that respond to the
   state of the city by rules you document and can explain.
3. **Interconnected infrastructure**: electricity, water and goods, each with production,
   demand, supply and shortage, and links between them. Shortages hurt the city in ways the
   simulation computes.
4. **A government economy** with income, expenses and investments, recorded as
   transactions, with exact accounting. What happens when the treasury cannot pay is a rule
   of your design and is visible.
5. **Player decisions and policies** with real consequences: at least building, setting the
   tax rate and one action of your own design.
6. **Disruptions and shortages**: events the player or the simulation can trigger
   (the four standard event types are in the contract), with consequences that unfold over
   time.
7. **A playable web UI** that shows the real state of the city, lets the player act and
   advance time, and explains why things happen. Every figure comes from the server's
   simulation.
8. **Save, load and resume** several worlds; they survive a restart.
9. **Reproducible simulation, meaningful tests and the provided contract**: the same config,
   seed and requests produce an equivalent world; your `test` command runs tests that would
   catch real regressions; every endpoint in `contracts/` works as specified.
10. **One substantial improvement of your own design** that changes how the city behaves or
    what the player can do (supply chains, markets, road networks, citizens with their own
    lives, elections, forecasting, anything). Depth beats count; show it in the demo.

## Engineering requirements

- Everything runs locally. No paid services, accounts or AI APIs are needed to run the
  product; optional AI features are fine if the product works fully without them.
- Any language, framework and database. The product MUST run on the grading runner:
  Ubuntu 24.04, GitHub-hosted, 2 vCPU, 8 GB RAM, 14 GB SSD, no GPU. You do not need a GPU,
  Docker or WSL to develop it.
- The state is consistent and reproducible. Resources are conserved, money is exact
  integer cents with a complete ledger, invalid actions are rejected without side effects,
  and acknowledged writes survive a restart (`contracts/world-state.md`, invariants
  `INV-01`..`INV-16`). A broken invariant counts wherever it is found.
- Actions have observable consequences: after an action the player (and the API) can see
  what changed and why.
- The repository root contains `citymesh.json`, which tells the grader how to set up, start
  and test your product on any operating system (`contracts/delivery.md`).
- Meaningful automated tests: invariants over a multi-tick run, determinism of two same-seed
  worlds, idempotent replay, a rejected action, and a persistence round trip are the
  minimum worth having.
- Mandatory scales: 100, 1,000 and 10,000 citizens, each advancing 1000 ticks within the
  contract's time and memory limits. 100,000 citizens is optional. How you model citizens
  (individuals, groups, statistics, a hybrid) is your decision; correctness comes first.

The delivery details (manifest, ports, timeouts, runner limits, stopping, portability) and
what the automated checks cover are in [`contracts/delivery.md`](contracts/delivery.md). The
simulation contract is [`contracts/openapi.yaml`](contracts/openapi.yaml) and
[`contracts/world-state.md`](contracts/world-state.md), including how a baseline city
treats electricity (it cannot be stored). Storage or batteries are allowed as an extension
as long as the conservation rules of the contract still hold.

The reference copies of `contracts/`, `fixtures/` and `acceptance/` are for you to read and
run; grading uses the originals.

## Dynamic challenges

Two scenarios are published to everyone at the same time on the event page: Friday
18 December 11:00 and Saturday 19 December 11:00. They are not pushed to your repository.
Each tests how well your existing systems adapt; none requires a new endpoint, platform or
technology. A scenario is a JSON file in the format described in
[`contracts/delivery.md`](contracts/delivery.md) (example:
`fixtures/scenarios/example-dry-season.json`). Support them however fits your design.
Partial support earns partial credit, and no points depend on how soon you respond.

## Development

Work in your own private repository. Use any AI tools, agents, models, MCP servers and
workflow you like. Branches, pull requests, issues and projects are optional. You own the
quality of what you submit and the verification that it works.

Suggestions, not rules: verify from a clean clone before your final push, and keep a history
that helps us understand how your work progressed.

## Submission

The graded submission is the commit `main` points to at Sunday 20 December 2026, 11:00
(Asia/Bishkek). Unmerged branches are not delivered functionality. It contains:

1. Source code, lockfiles and configuration needed by `setup`; no build output, dependency
   folders or data directories.
2. Setup, start and test instructions in your own `README.md` (start it with the demo link,
   and say what the product is, how to run it, its architecture, your improvements and your
   measured performance).
3. `citymesh.json` and your tests.
4. A demo video of at most 5 minutes, recorded on the final version, viewable without
   signing in: creating a world, advancing time, a shortage and its consequences, a player
   decision, your improvement, and the dynamic challenges as far as you support them.
5. A concise development report in `DEVELOPMENT.md`: why you built it this way, how you used
   AI, hard problems and how you solved them, how you verified it, what is unfinished.

Mark partial work as partial: claims are judged by what the product actually does.

## Creative freedom

After the baseline, build what shows your strengths. Directions others have found
rewarding: supply chains, markets, banking and inflation; road networks, routing, traffic
and power grids; autonomous citizens, families, education and migration; elections, public
opinion and competing interests; deterministic replay, forecasting, scenario comparison;
multiplayer, achievements, declarative city configuration. You do not need permission for
anything outside this list.

## Integrity

- Individual work. AI tools of any kind are allowed; you are responsible for everything you
  submit.
- Open-source libraries and assets are allowed under their licences.
- No copying from, sharing with or outsourcing to another person, including other
  participants.
- No secrets, credentials, API keys or real personal data in the repository; synthetic data
  only.
- Do not change `.github/`, rewrite or delete `main`'s history, or move tags.
- Do not attack, probe or overload the event infrastructure, the grading environment or
  other participants. A submission that tries to detect or game the grading environment is
  an integrity violation.

## Evaluation

The score has six categories: functional engineering, AI engineering, verification and
performance, creativity and product quality, adaptability, and ownership and delivery.
[`RUBRIC.md`](RUBRIC.md) lists the criteria and the evidence that counts. Automated
verification (`acceptance/check.py`, run natively by you and on the grading runner) covers
the contract behaviour; the rest is judged from the product, the demo, the code, the tests
and your report.
