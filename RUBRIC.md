# CityMesh rubric

100 points. Only the commit on `main` at the deadline is graded, against the published
`REQUIREMENTS.md`, `contracts/`, this file and the two dynamic-challenge scenarios. There
are no hidden criteria; organizer-side scoring guides only apply the criteria published
here.

## Evidence

Criteria are scored from the strongest evidence available:

1. **Reproduced**: it ran on the grading runner (acceptance checks, scale runs) or the
   organizers used it (your UI).
2. **Demonstrated**: shown working in your demo video.
3. **Supported by source**: visible in code, tests and history.
4. **Claimed**: only described. A claim alone earns nothing.

Sources: automated acceptance checks, your running product, the demo, your repository
(code, tests, history, branches, pull requests, issues), `README.md` and `DEVELOPMENT.md`.
Volume (commits, lines, hours, tokens) earns nothing by itself.

A claim that does not match the product is scored by what the product actually does, in the
criterion it belongs to. How well you verified and described your work is scored in its own
criteria (V-1, V-2, O-3), not by extra deductions. Deliberate deception or tampering is an
integrity matter handled separately by organizers (REQUIREMENTS.md, Integrity).

| Category | Points |
| --- | --- |
| Functional engineering | 30 |
| AI engineering | 20 |
| Verification and performance | 15 |
| Creativity and product quality | 15 |
| Adaptability | 10 |
| Ownership and delivery | 10 |

## Functional engineering (30)

| Id | What earns points | Pts |
| --- | --- | --- |
| F-1 | A working core simulation: worlds from config and seed, population, housing, jobs, businesses, three resources, treasury, player actions, events, shortages with consequences. Automated checks and the product itself. | 12 |
| F-2 | Interconnected systems: documented causal chains (for example blackout, production, jobs, taxes, happiness, migration) that emerge from rules and are visible in the UI. Independent counters earn little. | 8 |
| F-3 | Persistence and reproducibility: restart, continuation and same-seed equivalence hold for every fixture and seed tried. | 5 |
| F-4 | Contract and complete product: full conformance to `contracts/`, and a UI that covers REQUIREMENTS.md core requirement 7 with server-sourced figures. | 5 |

## AI engineering (20)

Judged from `DEVELOPMENT.md`, your history, tests and the product. Any workflow can score
fully; one well-used tool is enough.

| Id | What earns points | Pts |
| --- | --- | --- |
| AI-1 | Problem decomposition and the context, instructions and plans you gave your tools. | 5 |
| AI-2 | An effective workflow: how work was delegated, integrated and kept coherent. | 5 |
| AI-3 | Detecting and correcting wrong AI output, with evidence (failing test, issue, fix). | 6 |
| AI-4 | Appropriate tools and efficiency: choices that avoided unnecessary work or complexity. | 4 |

## Verification and performance (15)

| Id | What earns points | Pts |
| --- | --- | --- |
| V-1 | Meaningful automated tests that would catch real regressions (invariants, determinism, idempotency, rejection, persistence), and regression tests for bugs you fixed. | 5 |
| V-2 | Reliability: the contract invariants `INV-01`..`INV-16` hold at every scale and seed, including long runs, extreme events and concurrent requests. | 5 |
| V-3 | Performance, judged against what your simulation actually does. 2 points: the three mandatory scales (100, 1,000, 10,000 citizens) complete within the resource limits in `contracts/delivery.md`. Up to 3 more: demonstrated optimization, shown by measurements (ticks per second, peak memory, before and after, or against the stated limits of the scale scenario) and explained. A richer simulation is not punished for being slower than a trivial one. 100,000 citizens is optional and can only add. | 5 |

## Creativity and product quality (15)

| Id | What earns points | Pts |
| --- | --- | --- |
| P-1 | Originality and depth of your improvements: a few deep, verified ones beat many shallow ones. | 7 |
| P-2 | Usability and game experience: a player understands the city, sees why things happen and enjoys steering it. | 5 |
| P-3 | Coherent product design: UI, simulation and improvements fit together. | 3 |

## Adaptability (10)

| Id | What earns points | Pts |
| --- | --- | --- |
| DC-1 | The first dynamic challenge: runs through API and UI, the city's response is meaningful and explained, invariants hold. | 5 |
| DC-2 | The second dynamic challenge, same measure. | 5 |

Partial support earns partial credit. Any architecture that adapts effectively scores the
same; no points depend on when you responded.

## Ownership and delivery (10)

| Id | What earns points | Pts |
| --- | --- | --- |
| O-1 | A history that helps us understand how capabilities came to work and how problems were fixed. Any style of history is fine. | 3 |
| O-2 | Reproducible delivery: a fresh clone runs `setup`, `start` and `test` from `citymesh.json` on the grading runner; your README and demo allow someone to use the product. A failed graded hosted run (missing required files, detected secret) limits this to 2. | 4 |
| O-3 | Honest status: `DEVELOPMENT.md` matches reality and explains your trade-offs and limits. | 3 |
