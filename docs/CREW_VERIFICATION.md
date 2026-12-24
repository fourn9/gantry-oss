# Verification intent and measured evidence

Crew Bots can record a structured verification plan before choosing a tool. The
`plan_verification` action states the purpose, question, assumptions, missing
inputs, selected checks and intended next steps. It does not execute a tool,
certify safety, change acceptance or grant permission.

```json
{
  "plan_path": "physical-plan.json",
  "check_ids": ["interface"],
  "purpose": "Check the integrated carrier and controller change",
  "question": "Do nominal clearance and controller behavior meet the frozen criteria?",
  "assumptions": ["Nominal rigid geometry; declared simulation model"],
  "missing_inputs": [],
  "tool_name": "verify",
  "expected_outputs": ["report.json"],
  "next_steps": {
    "pass": "Review remaining requirements and limitations before reporting",
    "fail": "Inspect measured failure and choose a geometry or controller correction",
    "unknown": "Obtain the missing input or resolve the tool failure before drawing conclusions"
  }
}
```

The physical plan must already exist in the task baseline. Its bytes must still
match both the baseline and the current saved state. Criteria, conditions,
evaluator declaration and requirement references are copied from that file;
the action cannot replace them. Selected input files are checked against the
current saved manifest, and their hashes are recorded with the state ID.

`expected_outputs` must name exactly the selected report paths. Every report
must be within the task's write scope. The tool must be in the owner-approved
runtime and have a matching evidence mapping, for example:

```json
{
  "local_tools": {
    "verify": {
      "argv": ["/absolute/installed/python", "-B", "verify.py"],
      "timeout_seconds": 60
    }
  },
  "tool_evidence": {
    "verify": {"plan_path": "physical-plan.json"}
  }
}
```

Missing files, changed input bytes, unavailable tools, absent mappings, report
scope gaps or declared missing inputs produce `status: unexecutable` and concrete
missing items. The runtime does not invent inputs or install a solver. `planned`
only means these planning checks passed; it does not mean execution succeeded or
that the physical model is adequate. Existing results, when available, are
explicitly labeled `recorded_result` with their applicable status.

Each action is stored through the existing `record_bot_action` path as
`kind: plan_verification`, with the original arguments and complete result.
The normal durable action journal reconciles a lost recording acknowledgement.
Plans can be retrieved through the existing action records and peer evidence
views. The Bot chooses the subsequent `tool` action; the existing tool-evidence
mapping publishes fresh reports with execution provenance. `publish_physical`
remains available for explicit report publication, but imported reports alone
do not establish that an installed tool generated them. No next-step branch runs
automatically.

Keep CAD construction separate from verification when using the engineering
CLI's frozen execution path: construction may generate STEP outputs, while
verification reads those saved STEP inputs. Rewriting a frozen evaluator input
during execution makes the result unknown. Native geometry checks and simulated
controller tests retain their own limits; neither is physical certification.

For scalar engineering data, the `extract_evidence` action accepts `subject_id`,
`path`, `profile`, and `fields` containing `name`, a JSON `pointer`, and optional
`unit`, `frame`, `time_basis`. The runtime supplies the current saved state ID.
Core extracts exact saved values and source hashes; model-provided values or
replacement state IDs are not accepted. Extraction does not establish physical
meaning or satisfy acceptance by itself.

Planning is bounded to 20 selected checks, 100 distinct input files, 256 MiB
total acquired inputs, a 1 MiB physical plan and a 128 KB returned plan. Narrow
the selection when a bound is reached; no selected criteria are silently dropped.

Regression verification: `python -m unittest discover -s tests -p
test_crew_verification.py`. These tests use anonymous fixtures and deterministic
model choices; they are not evidence of model quality or engineering speedup.

## Checked delivery

Pass `submission_checks` when assigning a task through Studio or the Crew API to
make the named checks a condition of completion. The following example requests
a separate reviewer.

```json
{"plan_path":"physical-plan.json","check_ids":["load"],"independent":true}
```

The plan must exist on the assigned state. The requesting Bot can continue
working, pause or report a failed or blocked outcome with intermediate files.
To complete, it delegates a direct `verify` task on the saved candidate, grants
write access only to the report paths, then cites `verification_task_id` in its
report. A different Bot and principal must perform an independent check.
The submitting manager needs `can_assign`. Independence is relative to that
manager's delivery. Do not copy the manager's independent requirement onto
the direct verifier for the same checks. It must run the tool itself. Omit
the child's `submission_checks` or set `independent` to false on its own
measured checks. The parent's requirement is enforced in either case.
Invalid assignments return to the manager before creating the child.
Previously assigned work retains its original requirements. If it cannot be
fulfilled, preserve its evidence and create a corrected assignment.
The submitter, selected contributors, their predecessors and contributors
through nested integrations or explicitly inherited outputs cannot perform the
independent check. Contributors to other alternatives remain eligible. New Crew
changes record their producing task. Older changes use known task links and
recorded change authors and assignees. Untracked external authors, copied
files and organizational or model independence cannot be inferred.
Without `independent`, the same Bot can run the registered tool on its own
candidate in this attempt.

Core re-evaluates the saved reports against the frozen criteria, checks task
scope and current requirements, and requires the corresponding successful tool
and publication receipts. The submission links the exact verification state,
delivered state, file hashes and check digests. Copying a report or mentioning
a passing result is insufficient. The customer controls the host and evaluator.
Receipts attest to what the host reported, within the declared scope.

For a tool mapped to the plan, the runner publishes evidence automatically.
Calling `publish_physical` on those same bytes returns the existing publication.
It cannot turn an unchanged old report into a successful run. If the current
attempt's publication is missing from the recent records or the files have
changed, run the mapped tool on the intended inputs. Manual import is available
for external plans without an automatic mapping.

Use `get_bot_records.through_seq` from the first response on subsequent pages
to hold the membership fixed. The worker's nested `records` reads carry this
position in the returned opaque `page_hash`. Each page checks permissions again.
An outdated page prompts a fresh read. It is never permission to replay a tool.

For an authorized shared procedure, the worker may compare a pair of runtime
names that are exactly the respective Bot IDs. The backend, tool list and full
configuration digest still have to match the declaration at the original report.
Distinct custom runtime names (such as two workcells), changed inputs, and
conflicting evidence still require reassessment. Put operating conditions in
the environment definition. This comparison applies only to procedure advice.
Runtime leases and execution receipts always use their original identities.

Ordinary work can still be shared before verification. Neither completion nor
a passing check adopts a candidate or authorizes physical operations.

## Referenced observations

For a single JSON scalar, use `extract_evidence` from the saved input. In the completed
report include `observation_refs: [{"action_id":"<extraction action ID>","field":"angle"}]`.
An authorized recipient can review `shared_observations` on a completed child, or
`consultations[].response_report` on a completed reply. Resolve the question citing
the answer ID before using its observation. Use `apply_observation` with the action ID,
field, target file path, JSON pointer, and the same unit, frame and time basis if declared.
The value comes from the original saved bytes. Command arguments for installed tools
stay on the worker.

Both distinct files must belong to the same saved state and be at most 1 MiB each.
This replaces an existing compatible non-null scalar and may reformat the JSON.
Transfer refuses source or destination documents whose decimal values would
change on JSON round trip, including fields outside the selected pointer.
Keep the native file and use an exact representation for higher precision.
The worker checks source, destination, authority and provenance. No unit conversion,
CAD transformation, semantic compatibility check, or automatic choice of evidence
is implied. After a change, extract again on the new state. A declined, cancelled
or unconfirmed reply is not evidence.

The setup host honors an explicitly approved recovery policy for confirmed
stopped inferences. It releases the old lease and opens a new one on the
same local journal. A temporary 429 must clear both the provider backoff
and local cooldown. Quota exhaustion, uncertain tool effects and exhausted
retry allowances are held for review. The standalone CLI still requires a
supervisor or an operator to reconnect when a fresh lease is needed.

## Review before returning checked work

During an assigned action loop, `refresh_bot_task` includes `submission_review`
when checks are requested. It compares the two most recent completed verifier
children in reverse assignment order to the manager's current candidate. Each
return names the child, its input and output states, and either a reason for
rejection or evidence for the required checks. Read omitted checks from the
named child's records. This preview never commits a result. Finish rechecks
both the evidence and the task independently, then shares a completed copy of
the verified snapshot without moving the original work. Use
`verification_task_id` for that child. Do not make a new design selection
or republish the child's extraction as your own.

A selected design on an implementation or integration assignment must be
integrated before completion. Planning and reporting assignments can return
a recommendation without integrating it. Failed submissions return to the
worker for correction while the task is active.

If a delegated verifier is replaced after a partial checkpoint, the replacement
starts on the manager's exact input to that check and runs the tool again.
The previous report remains in the ledger as incomplete. The worker sees
`handoff.transfer` with the previous state, restart state, notes and a reference
to the full record. Ordinary design handoffs continue on the saved draft.
Changing the assigned plan in a prerequisite blocks checked work before claim.
