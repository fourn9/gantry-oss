# Crew integrity and autonomy · delta and plan

Scope approved in the engineering review follow-up. Baseline 5a1ab68.
Addy Osmani agent-skills pinned at 702dac3bb2282d8c88c003acb15070e21331cd08.
The earlier historical plans remain intact. Inherit the organization and worker
boundaries in docs/CREW_ORGANIZATION.md and docs/BOT_CONTINUITY.md.

| Module | Responsibility | Depends on |
| --- | --- | --- |
| handoff | Task inputs, exact candidate and evidence, honest return to Studio | Existing Core |
| continuation | Wait graph, cancellation, startup and standing authority | handoff |
| recall | Relevant experience, late objections, applicability and credit | handoff |
| acceptance | Observable model-driven cross-role submission | All three |

## Acceptance and order

1. For a decided comparison, bind the selected task outputs to integration and final submission. A different or revised output needs a new decision. Preserve exploration and disjoint work. Pin existing ordering semantics separately from a requested prerequisite output. Preserve validation and adoption boundaries.
2. Never count unsuccessful replies as answers or present a failed request as completed work. Reject cyclic and empty waits, surface terminal dependencies, keep unfinished artifacts and avoid hidden duplicate runs. Give owners visibility and control over stopping descendants and opting into continuation. Accept validated evidence and recovery configuration through normal setup.
3. Keep relevant procedures available despite chat volume. Exclude unrelated changes from forced replans. Reassess changed inputs, late contradictions and withdrawals before dependent actions. Preserve original evidence, permissions and uncertain effects. Distinguish self-report from linked actions. Handle references to future files without fabricating evidence.
4. Start with an isolated synthetic project under the customer's existing model route. Require recorded model decisions, delegated work, actual changes, executed checks against submitted inputs, a returned candidate and unchanged formal adoption. No injected choices, automatic human endorsement or parent recovery during a counted run. Keep all attempts, frozen inputs and provider records outside this repository. Report partial runs and blocked cases separately. Compare memory effects without claiming general speed from a bounded task.

Use existing Python 3.11+ command contracts, event persistence, customer-side workers, stdlib unittest and Studio JavaScript. Example invariant style `require(actual == expected, 'stale_basis', 'Reassess the changed inputs')`. Preserve existing ledgers and flags. No new dependencies, CI changes, private data, physical operations, API-key fallback or publication. Core checks integrity and permissions. Bots decide. Mentor is optional and outside the development loop.

## Checks

Use dedicated temporary ledgers and scoped principals. First reproduce each defect, then check positive, negative and stale inputs. Run `PYTHONPATH=tests python -m unittest test_crew_coordination -v` plus the slice suites. Run `python -m unittest discover -s tests -v`, `node --test tests/test_*.mjs`, `python -m gantry.security_check`, browser checks, `python -m pip wheel --no-deps --no-build-isolation .` in an isolated build folder, and `git diff --check`. Compare to the pinned public baseline. Persist acceptance evidence separately for deterministic and real-model runs. No schema rewrites. Roll back by reverting scoped changes with workers stopped, retaining the ledger.
