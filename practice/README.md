# Scenario rehearsal

These are local exercises. The published DC files and their exact effects take priority.

Use [compound.json](compound.json) to combine epidemic absences, unpaid shifts, a productivity slump, permanent water damage and a pause in construction. The [drill table](../README.md#five-disruption-drills) links the isolated cases. To see the construction effect choose **Schedule only** and commission a project before the first pause.

## First pass on a new file

1. Run `python scenario.py path/to/file.json --inspect` offline. Keep the original file unchanged. Read the effect text and each observation even when the event name and schema match. A schema comparison includes titles and defaults and cannot establish semantic equivalence.
2. Identify the starting world, absolute event windows and observation windows. For an existing city at day T, use T + offsetTicks. Preserve input order, IDs and params. A duration D ends on start + D − 1. Check the day before, first day, last day and first day after. A scheduled event may extend beyond the requested run.
3. For each observation write one independent expected calculation or a same-seed control comparison. Record when an effect should end and which downstream effects can persist. Never key rules on the challenge filename, seed or event ID.

## Integration points

| Possible effect | Where to implement it | What to verify |
| --- | --- | --- |
| Combinations of standard events | No new rule. Exercise the contract and UI paths. | Imported order, zero production or imports, recovery and inactive gaps. |
| Demand, capacity, price or import limit | Register an EventRule in [events.py](../events.py). A factor tuple specifies a network (None selects params.resource), flow field and parameter. | Start from each day's base. Floor and clamp after each factor in acceptance order. Check reversed order with non-round values. |
| Other resource transformations | Use the rule's transform callback on the current resource before production and purchases. | Preserve stock continuity. A stock loss needs an accounted outflow. Never erase yesterday's stock. Preserve active zero supply limits. |
| Arrivals, grants, recurring costs | Use the opening callback for changes before labour and upkeep. Limit duration for one-shot effects. Use City.pay and reconcile actual amounts in the day report, CLI and tests. | Distinguish daily and one-off amounts, check insufficient funds and prevent double payments on replay. |
| Labour, construction timing or happiness | Add an explicit phase in City.day where specified. Derive temporary modifiers from today's active events. | No permanent compounding unless specified. Check the original completion convention and workforce bounds. |

Local schemas can describe bounded integers, strings, booleans, enums, arrays and closed objects with optional fields. Complex parameters use a JSON text area and server validation. Check the subset in [rules.py](../rules.py) before relying on additional JSON Schema keywords. Only local Python implements semantics. JSON is never executed. Unknown events are rejected. The atomic batch must fit the 65,536-byte request limit. For larger files revisit batching before use.

## Reproduce and show the result

- With a local server, run `python scenario.py practice/heat.json` for a read-only comparison. Add `--run` for actual execution and daily ledger reconciliation. For [aid.json](aid.json) supply `--world ID` for a fresh test city. Avoid an existing personal save.
- In the UI open **Events → Import scenario JSON → Compare with no disruption → Event timeline**. Check cause, overlap and recovery. The periods use every day independently of graph sampling. Then run and inspect **Trends** at the boundary days. Use **Ledger** for monetary effects.
- With Playwright configured, `python browser_smoke.py path/to/file.json` creates a temporary server and compares the UI with a separate city using standard endpoints, including replays, every metrics page and every history page. Files without a world use a seven-day-old default city. Add scenario-specific checks for any mandated starting conditions. Both paths share the model, so agreement alone cannot prove effect correctness.
- Run `python -m unittest -v`, `python acceptance/check.py --manage --setup` and the full browser test. Recheck the committed version with `python verify_ubuntu.py`. Document observed values and remaining limitations, then update the demo within its five-minute limit.
