# Following a change from source to inspection

Use this guide with the [Engineering brief](ENGINEERING_BRIEF.md), the
[Runner measurement protocol](RUNNER-MEASUREMENTS.md) and the
[API schemas](api-contracts.json). Keep a scoped client, a trusted Runner and
the reviewer on separate credentials. Use a fresh idempotency key per write,
retaining the key on a delivery retry. The service records engineering evidence.
Final adoption follows the existing review and adoption process.

## Choose a client and credential

Use `EngineeringClient` or the `engineering` MCP profile for an agent assigned
to the session. A caller with suitable rights can also use the Platform HTTP
surface. The `service-platform` import role and `platform` MCP tool list do
not grant inspection, timing or calculation access. An SDK method alone
does not confer permission. Keep imports and engineering actions separate.

```python
from gantry.api import EngineeringClient

agent = EngineeringClient(url, engineering_token)
trace = agent.change_trace(change_id=change_id)
brief = agent.context(state_id, purpose="verify")
if brief.get("next_page"):
    following = agent.context(state_id, purpose="verify", page=brief["next_page"])
```

With `PlatformClient.submit_revision`, pass the import's `job_id` and optional
`attempts`. Read a specific import with
`tool_revision(project_id, source, object_id, job_id=job_id)` and pin the
same job on `compose` with `jobs={mount: job_id}`. A tool attempt provides
history, never an independent inspection.

## Register the inspection up front

List physical plans in the state's `context.measurement_plans`. A conventional
`plan.json` with checks and components also works. On `request_engineering_check`
add the following field to the ordinary check request. With a lower-level
contract use the same field in `completion`.

```json
{"measurement":{"plan_path":"plan.json","check_id":"bracket-offset"}}
```

The service pins the plan digest, check ID and report path on the input state.
If the report has a declared `verdict_file`, it must agree with the check.
A single matching report in the plan can also be identified automatically.
A recipe owner must still approve the recipe and its runtime. Only the
delegated worker can run it.

| Evidence on the pinned check | Core decision |
| --- | --- |
| Completed process alone | Execution history only |
| All required observations and the required label agree on success | Eligible to satisfy this check |
| Any measured criterion fails | Failure, including when another metric is missing |
| A positive label conflicts with a measured failure | Failure and a conflict reason |
| Positive value with missing scope, unknown label when required, or missing measurement | Unknown, withhold positive use |
| A previously measured failure remains valid on the same scope | A later positive submission cannot silently clear it |

Read `execution.inspection` for the label, numeric conclusion and reasons.
`engineering_verdict`, `submission.condition_met`, state-level verification,
requirement status, sharing and adoption have different meanings. A failed
measurement can remain useful evidence. An older observation should only guide
planning within its recorded scope. Use an explicit evaluation for the target
state and satisfy all its required checks for a state-level pass.

An authorized human session owner or administrator may correct an unknown
evaluation. Submit the successful retry with `record_state_evaluation`,
the same state and scope, plus `corrects` (old evaluation ID) and
`correction_reason`. The retry must belong to the same contract with unchanged
inputs and procedure, and matching observations for a measured check. The
original remains visible. A new contract, an incomplete observation or an
earlier failure requires its own investigation. Dependency checks include
earlier contracts reached through dependencies and reuse receipts.

## Recover report delivery

The Runner validates the completed local process and its receipt, persists
the raw observation, and registers a measurement step before publishing its
report. Keep the same journal, credential, ledger, recipe and contract when
retrying. After registration the worker can read back the saved observation
even if the temporary measurement workspace disappeared. Reuse requires a
current lease, accessible evidence and intact input and report bytes. Never
infer that an ambiguous launch completed. Reconcile interrupted processes with
the operator. A changed authority, revoked source or invalidated dependency
requires a new decision.

For a single declared report with complete inputs an upgraded Runner requests
`restore_artifact` with `metadata_only` and `check_inputs`. Only the plan and
bound input files need to reach that worker. The service verifies the parent
and records the report on the complete snapshot in the finish transaction.
A failed projected run can preserve the parent as unchanged without publishing
the old report as new evidence. General editing and legacy jobs retain the
ordinary full-workspace path. A file projection reduces transfer. It does not
sandbox an executable.

## Prove selective reuse

Start with a complete `evidence_scope` and per-branch `scope_observation` as
described in the Engineering brief. A check may declare `source_scope` to
recompute a specific feature from the immutable source and compare it with
the input consumed by the check.

```json
{
  "version":1,
  "features":[{
    "source":"mount.json","projection":"offset.json","feature":"offset",
    "extractor":"json-pointer-v1","selector":"/mount/offset",
    "unit":"mm","frame":"fixture","precision":"exact"
  }],
  "independent_sources":["indicator-board"],
  "archival_paths":["before/plate.stl"]
}
```

For `{"units":"mm","frame":"fixture","mount":{"offset":4}}` the projection must
contain the canonical JSON bytes for `{"v":1,"units":"mm","frame":"fixture","value":4}`.
The projection is a declared check input. Core uses built-in extractors only.

* `json-pointer-v1` checks the unit and frame in the source. Ambiguous JSON
  objects are rejected.
* `stl-xy-loops-v1` takes disjoint selectors such as `[[-4,-4,4,4]]` in the
  approved frame. It reads bounded ASCII plate extrusions with two levels,
  outward winding, convex boundaries and separated vertical through-holes.
  It returns the sorted XY outline points and their vertex mean per selected
  opening. A mesh has no intrinsic unit or calibration. Thickness, clamping,
  structural strength, arbitrary solids and native CAD features require
  separate checks.
* For an imported source, keep both files in its payload. Source revision,
  coverage and manifest must match. Only declare an independent source when
  the check owner can justify the exclusion. An explicit `acknowledged_limits`
  entry binds the source key to the digest of its exact missing-information
  list. Use it only when those omissions have been reviewed for this scope.
  Legacy files without a binding cannot demonstrate that a changed CAD source
  still yields the old projection.
* A stale projection, ambiguous source or incomplete history requires a hold.
  A changed feature or observed reassembly requires fresh checks. A declared
  branch trace cannot detect every uninstrumented physical change.

For a target-independent raw metric a scoped plan may declare
`raw_thresholds: true` on the check. Both approved recipes must match outside
the permitted threshold revision, with the same metrics, units, conditions and
other bindings. Inspect `reassessment` for the original outcome and both
criterion digests. This changes the interpretation only. No fresh run or
state verification is fabricated.

## Read the entire decision

Use `get_engineering_context` with an explicit `purpose`. When `next_page`
is present, repeat the request with the same principal, state, baseline and
purpose, passing that token as `page`. Do not combine page reads with
`since`, `with_cursor` or `progress_path`. On a changed basis discard all
pages and refresh. `remaining_sections` identifies undisplayed groups.
A complete decision can span multiple pages. An incomplete decision has
`partial: true`, omissions and no `engineering_basis`. Refresh on a stale
basis and never infer success from the visible rows.

The history reader walks parent links in indexed batches. It accounts for
incomparable parent measurements, later counterevidence and intermediate
changes of assembly. Bounds include 4,096 states, 2,048 measurement rows and
separate byte and traversal budgets. Hitting a coverage limit with work still
pending blocks a complete decision. Evidence checks share a bounded cache
within one view. Each evaluation refers to its own execution, even when a
newer attempt on the same check has intact files. A checksum or evidence
read budget error blocks positive use. Users must have access to the evidence.
Viewing a brief or replaying records grants no additional access.

## Track time and provenance

With a permitted engineering identity, call `record_work_phase` for a
specific change and state. The examples are the operation arguments.

```json
{"change_id":"change_1","state_id":"state_1","action":"start","phase":"inspect"}
```

Use the returned `id` as `span_id` with `pause`, `resume`, `finish` or
`abort`. A new child may name an open `parent_id` on the same change and
state. Close children first. Phases include `edit`, `decide`, `consult`,
`acquire`, `inspect`, `report`, `handoff`, `wait` and `recover`.
Only the original actor can update a span.

Read `get_change_trace` with exactly one of `change_id` or `state_id`.
Follow `next_offset` as `offset` with `limit` and restart on a changed
`as_of_seq`. Each page includes totals for the full set of explicit spans.
`active_union_ms` counts overlaps once. `wait_only_ms` excludes concurrent
active work. `unknown_ms` covers unobserved gaps within the sampled window.
Open tails and missing spans have no inferred duration. Per-run `timing_ms`
and `report_retries` are worker-reported and can overlap these intervals.
A trace omits prompt bodies and raw log text.

On `python -m gantry.integrations publish`, add both `--object-id` and
`--job-id` to separate the stable component from the import run. Keep the
native revision and source ID in the export. The optional `--attempts` accepts
a file containing a JSON array of up to 32 tool-reported attempts. Each
attempt records its ID, procedure, input digest, target, execution status and
target result. A known in-band or out-of-band claim needs the observation
with matching name and unit and a proof digest. See `external_attempts` in
the trace. These remain external reports. The service does not turn them
into Runner evidence. Preflight handles at most 100 distinct source keys.
Use a distinct stable key for each component, including same-name parts.

## Preserve the parent when saving a change

When `get_development_state` advertises `parent_capture_version: 1`,
`capture_artifact` can include `parent` alongside changed files.

```json
{
  "revision_id":"revision_1","change_id":"change_1","version":2,
  "manifest_sha256":"<digest of the complete parent file map>",
  "remove":["old/file.txt"],"receipt_only":true
}
```

Name the current authorized head and delete paths explicitly. A rename
requires both the added path and the removed path. `link_plain` can preserve
legacy assembly references when migrating a caller. Content and reference
edits are accounted for separately. Capture and checkpoint both check the
basis. Locally mutable storage still requires reading retained bytes to
detect corruption. Each referenced origin is checked independently. Within
one verification only, aliases of a single stored part can share its
verified contents if the full file digest and byte length match the part.
Multipart files still require checking the assembled contents. No immutable storage attestation is assumed.

## Compare goals without skipping verification

A check owner can declare a small deterministic scalar calculation with an
explicit input path, units, domain and relation.

```json
{"version":1,"kind":"pure","metric":"travel","parameter":"input.txt",
 "unit":"mm","relation":"direct","factor":"2","minimum":"1","maximum":"25","digits":3}
```

Put this object under `calculation` on a scoped check. The explicit formula
is either `y = factor * x` or `y = factor / x` for `inverse`. Inputs are
positive bounded decimal strings. Use `get_calculation_options` with
`state_id`, `plan_path`, `check_id`, `recipe`, a `strategy` and 1 to 16
`goals`, each shaped like `{"id":"G1","value":"10","tolerance":"0.1","unit":"mm"}`.
`fresh` requests a new observation, `formula` gives a starting estimate,
`history` uses a qualified supervised value, and `combined` offers both.
Record the goals by repeating the request with the returned `fingerprint`
as `if_fingerprint` on `record_calculation_comparison`.
In Python, pass the complete `agent.calculation_options(...)` response
to `agent.record_calculation_comparison(options, key=key)`. The service
recomputes the comparison and rejects an obsolete fingerprint.

Reusing an actual value requires the same state, recipe, authority and intact
scope. A value outside one target can inform another. Formula and history
suggestions are unverified. Always execute independent acceptance or required
physical tests. Nothing here authorizes equipment operation.
