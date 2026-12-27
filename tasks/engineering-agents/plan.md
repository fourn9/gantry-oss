# Spec delta and plan for direct agent work, v1

Extend [Crew progress](../../docs/CREW_PROGRESS.md) to two existing interfaces. Local feature branch from 4fbdab13d4fd65692de82079245570c65a5f4341. Follow the workspace rule to refresh Addy Osmani agent-skills on new tasks. Review pinned at 702dac3bb2282d8c88c003acb15070e21331cd08 under the external cache revisions directory. Use the approved implementation scope, no approval for routine decisions. Preserve other plans and open work.

## Map and contract
1. Bounded conditional planning, explicit text edits and guard policies shared by the two adapters, with a read and an explicit intent. Agents may still choose ordinary operations. No commands from the caller, no new identity or model.
2. Engineering HTTP, SDK and engineering MCP use the same Service contracts. A development owner may opt into an exact recipe, editable inputs, new verdict path and optional frozen forecast. Under a scoped principal, prepare one unadopted candidate and propose an independent check together, or request a check on an already saved proposal. Compact latest applicable receipt, including failures. Separate Runner retains its lease, recipe, authorization and input checks at execution. Submission and review are separate. Preserve the selected version.
3. Scoped project MCP and Project API reuse the same project capability and workspace, lock, test sandbox and approved commands. Show exact editable text, plan and current evidence. Batch chosen changes, checkpoint and named test under one intent, or test a clean saved checkpoint. Return bounded evidence as a local observation, never assert independent verification. No learning or replanning for delivery alone.
4. Independent evaluation outside the repository. Measure real agent choices separately from protocol tests.

## Constraints
Always use authenticated state and current change head, compare full basis under write lock, keep immutable inputs, retain manual paths, fail closed on uncertain execution or stale state. Untrusted owner-supplied planning data is advisory. Reuse grants narrowly, existing scoped identities do not silently gain new server commands. Prevent cross-scope file reads, stale branch execution, forged receipts, unauthorized diffs, unsafe partial writes and repeat execution after interruption. Never run a submitted shell command, promote a result, or weaken review or required verification. No new dependencies, DB migration, hardware, deployment or private data. Record per-request timing with existing instrumentation and operation receipts.
## Verification
Use Python 3.12, standard library and Gantry conventions, e.g. require(ok, 'stale_basis', 'Refresh the saved candidate'). Tests via python -m unittest discover -s tests -p 'test_*candidate*.py', python -m unittest discover -s tests -p 'test_*.py' -q, python -m gantry.security_check, git diff --check. Verify actual MCP stdio, HTTP, Runner, replay and packaging. Keep anonymous data and software-only tests. Performance findings from isolated trials separately. No change to billing, runtime limits or existing Crew policy.

## Evidence and limitations

The measured implementation is 30ecd3756e33b53619d598260784cde588ee2f6b.
The preceding baseline is 4fbdab13d4fd65692de82079245570c65a5f4341.
Both source archives matched the corresponding Git trees. All 205 Python
modules in the local test wheel matched the measured updated source.

- Python discovery ran 2,250 tests, including 4 skips. Those 4 tests passed
  separately with their optional dependencies. JavaScript tests passed 147/147.
  The packaged feature tests passed 25/25. Counts overlap with discovery.
- Exercised the CLI, MCP protocol, SDK, HTTP transport, worker execution,
  immutable evidence and retry guards. A local test command records its exit
  status. Independent acceptance still requires its own evidence and checks.
- The real Codex client chose operations in isolated synthetic tasks. Adding
  the optional commands alone did not demonstrate a speedup. With delivery
  requiring a restorable private checkpoint, combined operations were used,
  including cases where a measurement was repeated. The diagnostic does
  not establish a general speedup. Study materials stay outside this repository.
- The Claude Code client connected locally. Subscription inference could
  not be verified in the test shell. No other account or API was substituted.
  Real hardware, deployment and publication are outside this validation.
