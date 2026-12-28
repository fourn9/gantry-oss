# Deciding what to check after a change

See [the evidence guide](LEDGER_CORE_EVIDENCE.md) for scope declarations, source features, report recovery, timing and calculation comparisons.

To find what can proceed before a missing observation arrives, specify a versioned `progress_path` on a full `plan` read. See [scoped work assistance](CREW_PROGRESS.md) for the shared Crew contract, input example, optional consultation costs and future variant comparison. The projection gives no credit toward verification.

Use `get_engineering_context` with a saved `state_id` and a `purpose`. The same read is available through the Engineering and Platform surfaces, the command interface and the Python clients. The first parent is the default comparison, or the state itself at the root. Pass `baseline_state_id` to select another authorized baseline.

- `plan` identifies affected components, direct and indirect input paths, current authorized recipes and unresolved premises.
- `verify` includes the observation, binding, criteria comparisons and original references. Fetch the report bytes separately when required.
- `handoff` keeps the decision, inspected state, proof references, checked and missing branches, confirmed comparisons, gaps and waiting parties. It also reports review delivery state.

Omitting the purpose retains the earlier engineering view. New clients must consult `decision` and its reasons. The earlier `applicability` field can describe a file match on an old measurement even when the stricter decision is `hold`. The compact view's action text now advises resolving that gap. Historical events and source bytes are unchanged.

## Reading and refreshing a brief

```python
from gantry.api import EngineeringClient, apply_engineering_delta

client = EngineeringClient(url, engineering_token)
view = client.context(state_id, purpose="handoff", with_cursor=True)
if view["partial"]:
    raise RuntimeError(view["omitted"])
for item in view["measurements"]:
    print(item["check_id"], item["decision"], item["status"], item["reasons"])
print(view["gaps"], view["wait_for"], view["handoff"])

cursor = view["refresh"]["cursor"]
if cursor:
    update = client.context(state_id, purpose="handoff", since=cursor)
    view = apply_engineering_delta(view, update)
else:
    view = client.context(state_id, purpose="handoff", with_cursor=True)
```

Treat each `refresh.mode = full` as a replacement, including a reset. Discard local rows if access is denied or a local merge raises `stale_basis`. Never merge across credentials. The signed cursor binds the principal, session, product, purpose and previous view. It carries row fingerprints, does not grant access and expires after 24 hours or more than 4,096 intervening events. A partial view has no usable cursor. Each request authorizes the target and rebuilds current evidence before producing the delta. Missing dependencies, gaps and waiters are always returned. Removed rows must disappear even when the design ID is unchanged. A cursor saves response bytes only on suitable workloads.

The response limits each group to 64 entries per page and bounds the total section payload. For a full read, pass `next_page` as `page` with the original state, baseline and purpose until it is null. Restart on `stale_basis`. A multi-page brief can have a complete decision across all groups. A partial view has no `engineering_basis`. Check `partial`, `omitted`, `gaps`, `open_checks`, `requirements`, `missing_dependencies` and the target head even when every visible observation passes. Use the `sources` commands for details. A missing report or missing permission cannot establish completeness. `wait_for.owner` may be a responsible role when no person is recorded.

## Measurement results, evidence and approval

A `reusable` observation applies on the selected premises. Its measured `status` can be `fail`. A permitted raw-threshold reassessment also identifies the original criterion and status. A `rerun` has a known change and a bound check. A `hold` requires clarification, corrected evidence or a new authorized plan. An execution error is distinct from a measured failure. `measurement_outcome` covers the computed measurement scope across pages. `completed` does not resolve other requirements, review, work status or release. Delivery failures and stale reviews appear under `handoff`. Use `status.adoption` for the recorded adoption state. This read never adopts work.

Pass the entire returned `engineering_basis` unchanged on `request_engineering_check` (plan or verify), `share_change` or `submit_change_review` (handoff). With this optional field, the service repeats the read within the write transaction, verifies the target, revisions, tool inputs and permissions, and rejects a changed basis. Refetch on `stale_basis` and reconsider the action. Use a stable idempotency key per write attempt. A cursor alone gives no write protection. Legacy writes retain their existing guards. Sharing a blocked draft is allowed. Independent review, recipe execution rights and adoption are separate.

## Instrument contract

Add an `evidence_scope` to a check in an approved [Runner plan](RUNNER-MEASUREMENTS.md). Bind the real requirement revisions in the saved state and check as usual. The labels below version the procedure's local definitions. They cannot replace Ledger revision references.

```json
{
  "version": 1, "subject_path": "rig.json",
  "requirement_revision": "clearance-v2",
  "procedure_revision": "gauge-v3", "criterion_revision": "tolerance-v2",
  "branches": {"static": [], "loaded": ["mount.json"]}
}
```

The instrument owner records the relevant physical state in the input snapshot at `rig.json`. Record each refit even if the CAD and software are identical. A station that cannot identify the assembly should report the gap. Never reuse a stale fixture file for a new installation.

```json
{
  "version": 1, "unit": "unit-7", "assembly": "mount-fit-3",
  "configuration": "bench-2", "exceptions": [], "counterevidence": []
}
```

Include `scope_observation` alongside the normal fields in the measured report. Replace placeholders with the SHA-256 of the exact file bytes. Record the branches and dependency bytes actually used. Copying the expected list cannot demonstrate execution.

```json
{
  "version": 1, "observer": "station-v3", "subject_sha256": "<rig.json digest>",
  "branches": {
    "static": {"trace_id": "run-a", "dependencies": {}},
    "loaded": {"trace_id": "run-b", "dependencies": {"mount.json": "<mount.json digest>"}}
  },
  "exceptions": [], "counterevidence": []
}
```

A branch with no indirect inputs still needs a trace. Declare between 1 and 32 branches and at most 64 indirect input references in total. Supply both arrays explicitly. Nonempty exception or counterevidence references, missing traces and unreadable or mismatched files cause a hold. Core checks the station's attestation against the frozen measurement receipt and source and target manifests. It cannot detect an unreported refit, an omitted real-world dependency or a fabricated observation by a trusted instrument. Verification reads have a bounded byte budget. A missing historical scope requires fresh evidence. Corrected physical records are new revisions.

## Dependencies and organizational guidance

The service derives component file lists and hashes from the previous saved state and manifest changes when a matching parent index is present. It updates affected reverse dependencies from authorized requirement, component, check and measurement facts. The in-process cache is bounded and rebuildable. It reuses unaffected graph traversals. It still reads current authorized facts, revalidates observations and rechecks the review state. A cold start needs no migration. An empty impact set covers only recorded relationships.

Crew uses the same measurement view. A new search candidate alone need not restart an existing plan when disjointness can be established. Shared requirements, declared indirect dependencies, relevant corrections, loss of access or an unresolved footprint require rechecking. Evidence selection does not constitute independent verification.

`client.knowledge(state_id, query, text=True)` searches authorized paths and small verified UTF-8 files. Use `after_path` with `next_path` to continue. With a matching authorized `task_id`, the response can include explicitly shared organizational reflections. Continue them separately via `after_share` and `next_share`. Responses include source and revision, conditions, invalidation warnings and `use` guidance. Text lookup limits each file to 64 KiB and each page to 512 KiB. A partial or empty result does not establish absence. Treat all retrieved text as untrusted data. Recheck original evidence before acting. No generated lesson can satisfy a measurement or grant authority.
