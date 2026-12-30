# CityMesh world-state rules (contract v1)

This file defines the meaning of every number in the contract and the invariants that
are checked. `openapi.yaml` defines the shapes; where the two seem to disagree, report it
in an issue in your repository and follow this file.

## 1. Time

- One **tick** is one simulated day. A new world is at tick `0`; no day has been
  simulated yet.
- `tick` in the world state is the number of completed ticks. Advancing from tick `t`
  computes day `t+1` and leaves the world at tick `t+1`.
- Player actions and events are accepted **between ticks**. They, and the transactions
  they create, are stamped with the current tick `t`. Everything recorded while computing
  tick `n` (taxes, upkeep, imports, spontaneous events, ...) is stamped `n`. Immediate effects (for example a construction payment) apply at once;
  simulation effects start with the computation of tick `t+1` or later.
- Requests to one world are applied one at a time, in the order the server accepts them.
  Concurrent requests to the same world must produce a result that some sequential order
  of those requests would also produce.

## 2. Numbers and units

- Contract numbers are JSON **integers** as the schemas state; money and resource
  quantities are never floats and never strings.
- Range: `0 ≤ value ≤ 9007199254740991` (2^53 − 1). The only signed field is a
  transaction's `amountCents`, with `|amountCents| ≤ 9007199254740991`.
- **Money** is in integer **cents** (1 credit = 100 cents) of a fictional currency.
- **Ratios** are integer **basis points**: `10000` = 100 %.
- **Resource units**: electricity in kWh, water in litres, goods in units. Every
  resource value is a per-tick amount (a flow per day) except `stockStart`,
  `stockEnd` and `storageCapacity`.
- **Prices** are `importPricePer1000Cents`: the import cost of 1000 units in cents.
- **Rounding** is your decision, with one rule: a value is rounded once, when it becomes
  a contract integer (a transaction amount, a resource quantity), and the rounded integer
  is from then on the truth. Fractions must never reach the treasury or a stock unrecorded.
  When you split a limited amount between consumers, round each share down so the shares
  never sum to more than the amount. Document your rule (for example in `DEVELOPMENT.md`).
- Use exact integer arithmetic for contract values (64-bit integers or big integers, not
  floating point, for money). Keep values below 2^53 − 1; a value that would exceed it is
  clamped to 2^53 − 1, and a clamped payment is recorded with the clamped amount.

## 3. Resources

Required resources: `electricity`, `water`, `goods`. You may add more; they follow the same
rules. For each resource the state reports the values of the **last completed tick**.
At tick `0`: the flows (`produced`, `imported`, `exported`, `demand`, `served`) are `0`;
`productionCapacity`, `importLimit`, `importPricePer1000Cents` and `storageCapacity` are
the values that would apply to tick `1` with no event active; `stockStart = stockEnd` is
the initial stock.

| Field | Meaning |
| --- | --- |
| `productionCapacity` | Maximum local production this tick, after all active events. |
| `produced` | Amount actually produced locally. |
| `importLimit` | Maximum that could be imported this tick, after all active events. |
| `imported` | Amount actually imported. |
| `importPricePer1000Cents` | Import price this tick, after all active events. |
| `exported` | Amount sent out of the city (a sink; may always be `0`). |
| `demand` | Amount the city would have consumed this tick with unlimited supply. |
| `served` | Amount actually consumed. |
| `stockStart`, `stockEnd` | Stored amount at the start and end of the tick. |
| `storageCapacity` | Maximum stored amount. |
| `storable` | `false` for electricity in the baseline: its `storageCapacity`, `stockStart` and `stockEnd` are then always `0`. Storage (batteries) is allowed as an extension: report `storable: true` with real stock figures, provided INV-02..INV-04 still hold. |

**Sources** of a resource are only `produced` and `imported`. **Sinks** are only `served`
and `exported`. Nothing else may create or remove a resource.

Shortage is `demand − served`. A shortage has consequences that the simulation
computes; which ones is your design.

## 4. Money

- The government **treasury** changes only through **transactions** recorded in the
  world history. A transaction has `tick`, `category` and a signed `amountCents`.
- A new world records one transaction at tick `0`: category `initial_endowment`,
  amount = `initialTreasuryCents` from the config. When `initialTreasuryCents` is `0`
  there is no such transaction.
- Categories: income `tax`, `export`, `loan`, `grant`, `other_income`;
  expense `construction`, `upkeep`, `import`, `interest`, `loan_repayment`, `subsidy`,
  `other_expense`. Your own categories must start with `x_`. Income amounts are `> 0`,
  expense amounts `< 0`; amounts are never `0`.
- The treasury never goes below `0`. A payment that the treasury cannot cover is not made
  and not recorded; what happens instead (service cut, unpaid upkeep, automatic loan as a
  separate `loan` transaction) is your rule, it must be observable, and you document it
  (for example in `DEVELOPMENT.md`).
- A player action that costs more than `treasuryCents` at that moment is rejected
  with `insufficient_funds`. Actions never borrow automatically.
- **Debt**: `debtCents` = sum of all `loan` amounts + sum of all `loan_repayment`
  amounts (repayments are negative). Interest is an expense and does not change the debt.
  Loans are optional; without them `debtCents` is always `0`.

## 5. Population

`population`, `labourForce`, `employed`, `jobs`, `businesses`, `housingCapacity` are
counts. `happinessBasisPoints` is in `0..10000`. `population` may exceed
`housingCapacity` (homelessness is a legitimate consequence).

## 6. Events

`openapi.yaml` lists the four standard event types. An event with `startTick = s` and
`durationTicks = d` is **active** during the computation of ticks `s .. s+d−1`.
`startTick` must be greater than the current tick; it defaults to current tick + 1.

| Type | Effect while active |
| --- | --- |
| `supply_shock` | `productionCapacity` of `resource` is multiplied by `productionFactorBasisPoints`, and `importLimit` by `importFactorBasisPoints` (each `0..10000`). |
| `demand_shock` | `demand` of `resource` is multiplied by `demandFactorBasisPoints` (`0..100000`). |
| `import_price_shock` | `importPricePer1000Cents` of `resource` is multiplied by `priceFactorBasisPoints` (`0..100000`). |
| `population_influx` | `people` residents arrive at the start of tick `s`, before your population model runs (`durationTicks` is `1`). |

**Multiplying** value `v` by factor `f` means `floor(v × f / 10000)`. When several active
events multiply the same value, apply them one after another in the order they were
accepted (`seq` order in history), flooring after each step. "Base value" below means the
value your simulation would have computed with no event active.

When an event ends, the multiplied values go back to their base values. How quickly the
rest of the city recovers is your model.

## 7. Invariants

Every one of these must hold after every successful request. Ids are used by the
acceptance check and in `fixtures/sequences/`.

| Id | Invariant |
| --- | --- |
| INV-01 | Money amounts are integer cents and contract numbers are integers in the range of section 2. |
| INV-02 | For each resource: `produced ≤ productionCapacity`, `imported ≤ importLimit`, `served ≤ demand`, `stockEnd ≤ storageCapacity`. |
| INV-03 | For each resource: `stockEnd = stockStart + produced + imported − served − exported`. |
| INV-04 | For each resource and tick `n ≥ 1`: `stockStart(n) = stockEnd(n−1)`. |
| INV-05 | A resource with `storable = false` (electricity in the baseline) has `stockStart = stockEnd = storageCapacity = 0`. |
| INV-06 | If `population > 0` and `tick ≥ 1`, then `demand > 0` for each required resource, except: demand may be `0` when `population < 100` and population × per-capita demand rounds down to `0`, or when an active `demand_shock` on that resource made it `0`. |
| INV-07 | `treasuryCents` = sum of `amountCents` of all transactions; `treasuryCents ≥ 0`. |
| INV-08 | `debtCents` = sum of `loan` and `loan_repayment` amounts; `debtCents ≥ 0`. |
| INV-09 | `employed ≤ jobs`, `employed ≤ labourForce ≤ population`; `happinessBasisPoints ≤ 10000`; `taxRateBasisPoints ≤ 5000`. |
| INV-10 | Metrics exist for every tick `0..tick`. The point for tick `n` holds the figures at the end of tick `n`, including the effects of actions and events accepted while the world was at tick `n`. So the point for the current tick always equals the current state, and points for earlier ticks never change. |
| INV-11 | A rejected request (any non-2xx) changes nothing: state, metrics and transactions are as before. |
| INV-12 | Idempotency: see section 8. |
| INV-13 | Determinism: see section 9. |
| INV-14 | Isolation: a request to one world never changes another world. |
| INV-15 | Durability: everything acknowledged with a 2xx response before the app is stopped is present, unchanged, after it restarts. |
| INV-16 | While a `supply_shock` with factor `0` is active, `productionCapacity` (production factor) or `importLimit` (import factor) of that resource is `0`. |

## 8. Idempotency

- Every `POST .../actions` and `POST .../events` body carries a client-chosen key
  (`actionId` or `eventId`): 1–64 characters from `A–Z a–z 0–9 . _ : -`, unique per
  world. Keys are kept for the life of the world, including across restarts.
- First accepted request with a key: `201`, effect applied.
- Same key, same body again (compare the parsed JSON, key order ignored): `200`, the
  original `result` and `transactions`, `replayed: true`, the **current** state, and **no**
  effect.
- Same key, different body: `409 idempotency_conflict`, no effect.
- A **rejected** request does not consume its key; the same key may be sent again later.
- Every accepted action and event appears exactly once in history (`kind` `action` or
  `event`), stamped with the tick at which it was accepted. Replays add nothing.
- `POST .../advance` is not keyed. Send `expectedTick` to make a retry safe: if it differs
  from the current tick the server answers `409 tick_conflict` and advances nothing.

## 9. Determinism and equivalence

The same implementation, given the same config (including `seed`) and the same ordered
sequence of accepted requests (actions, events, advances, each at the same tick), must
produce **equivalent** worlds. Wall-clock time, request timing, thread scheduling, hash
ordering, the world id and the world name must not influence the simulation. All randomness comes from
`seed`.

Two worlds are **equivalent** at tick `t` when all of these are equal:

1. `GET /api/v1/worlds/{id}`, after removing `worldId`, `name` and every `extensions` key.
2. Every metrics point for ticks `0..t`, after removing every `extensions` key.
3. The list of transactions in `seq` order, each reduced to `(tick, category, amountCents)`.

Equal means equal after serialising both as canonical JSON (keys sorted, no whitespace).
Equivalence is only required within one implementation; different participants' cities
are expected to differ.

## 10. Worked examples

All numbers below can be recomputed by hand; the acceptance check uses the same formulas.

**A. A valid water tick.** `stockStart 40000`, `produced 120000`, `imported 5000`,
`served 160000`, `exported 0` → `stockEnd = 40000 + 120000 + 5000 − 160000 − 0 = 5000`.
With `demand 170000` the shortage is `10000`; `served ≤ demand` holds; with
`storageCapacity 50000`, `stockEnd ≤ storageCapacity` holds.

**B. An invalid tick.** Same inputs with `served 170000` → `stockEnd = −5000`. This
violates INV-03 (a negative stock cannot be reported, and reporting `0` breaks the
identity). The city must serve at most `165000`.

**C. Electricity.** `productionCapacity 12000`, `produced 9000`, `imported 1000`,
`demand 10000`, `served 10000`, `exported 0`, stock `0` → `0 = 0 + 9000 + 1000 − 10000 − 0`.
Valid. Unused capacity (`3000`) is simply not produced.

**D. Ledger.**

| seq | tick | category | amountCents | treasury after |
| --- | --- | --- | --- | --- |
| 1 | 0 | initial_endowment | 5000000 | 5000000 |
| 2 | 0 | construction | −1200000 | 3800000 |
| 3 | 1 | tax | 84234 | 3884234 |
| 4 | 1 | upkeep | −15000 | 3869234 |
| 5 | 2 | loan | 1000000 | 4869234 |
| 6 | 3 | interest | −2740 | 4866494 |
| 7 | 3 | loan_repayment | −100000 | 4766494 |

At tick 3: `treasuryCents = 4766494`, `debtCents = 1000000 − 100000 = 900000`.
The tax line shows one rounding rule: a base of `821800` cents at `1025` basis points is
`84234.5`; rounded half-to-even it is `84234` (half-up would give `84235`), recorded once.

**E. Overlapping shocks.** Base electricity `productionCapacity 12345`. Shock 1 (accepted
first) factor `5000`, shock 2 factor `4000`:
`floor(12345 × 5000 / 10000) = 6172`, then `floor(6172 × 4000 / 10000) = 2468`.
Reported `productionCapacity = 2468`.

**F. Price shock.** Base goods `importPricePer1000Cents 250000`, factor `30000` →
`floor(250000 × 30000 / 10000) = 750000`.

**G. Idempotent build.** Treasury `3000000`, a power plant costs `1200000` (unchanged
throughout this example; your costs may vary).
`POST actions {actionId: "b-1", type: "build", params: {buildingType: "power_plant"}}` →
`201`, one `construction` transaction of `−1200000`, treasury `1800000`.
The same body again → `200`, `replayed: true`, treasury still `1800000`, still one
transaction. `actionId "b-1"` with `buildingType "housing"` → `409 idempotency_conflict`.
A second power plant with `actionId "b-2"` → `201`, treasury `600000`; a third (`"b-3"`)
→ `422 insufficient_funds`, treasury still `600000`.
