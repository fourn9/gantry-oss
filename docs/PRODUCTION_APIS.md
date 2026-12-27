# Engineering and Platform APIs

[Use fast candidate checks from a local project or Engineering API client](EXTERNAL_AGENT_PROGRESS.md).

See [Engineering briefs and physical evidence](ENGINEERING_BRIEF.md) for versioned measurement decisions, delta reads and guarded handoffs.

Both APIs use the same ledger, immutable artifact revisions, project permissions and development sessions. Engineering serves people and agents doing the work. Platform serves teams embedding Gantry in their own tools. They also support projects with no factory or serial numbers.

## Try the production workflow locally

From this checkout on macOS or Linux with Python 3.11 or newer, run either command.

```sh
PYTHONPATH=. python3 examples/production_loop.py
PYTHONPATH=. python3 examples/production_loop.py --studio
```

The first prints a JSON report and exits. The second prints a loopback Studio URL and a path to a temporary token file. Open the URL and select that file in the sign-in form. Keep the terminal open. Ctrl+C shuts down the server and removes the disposable ledger and credentials. The token belongs to the sample workspace owner. Never give an owner token to an agent or station.

In Studio open **Work → Production** for a configured project. In the [example](../examples/production_loop.py), try the following.

* Open **045**, preview the target correction, and review the affected checks. The preview leaves the serial unchanged.
* Open its **detect** failure. Compare it with a passing unit, inspect the input versions and review previous findings. In **Propose action** choose a compatible prior finding if it guided the plan. The saved link opens the original case. **Review results** shows the old and new process revisions.
* Open **037** to see a resolved detection problem with an outstanding final inspection. Follow the history to the failed version.
* Open **047**, propose an investigation and request checks. The sample station has stopped after seeding. The request stays pending until an authorized station posts results.

All factory data, decisions, operator confirmations and the external installation receipt are scripted. The example uses real HTTP clients, delegated credentials, a local Runner, a real failing then passing file-based regression and a ledger replay. The fixture checks a mapping across three exported files. No CAD system, device, external model or factory is contacted.

## Routes and authorization

| Client | HTTP POST | Purpose |
| --- | --- | --- |
| `gantry.api.EngineeringClient` | `/v1/engineering/{operation}` | Inspect a selected state, compare changes, work on artifacts, request verification, investigate failures and propose improvements |
| `gantry.api.PlatformClient` | `/v1/platform/{operation}` | Connect project sources, compose versioned inputs, deliver events, administer delegated workflows, collect observations and run allowed checks |

Use the workspace base URL, including `/w/<workspace>` when using the gateway. HTTP is restricted to loopback by the Python client. Use HTTPS for remote access. Send one JSON argument object with `Content-Type: application/json`, `Authorization: Bearer <token>` and a distinct, stable `Idempotency-Key` for each write. Success wraps the value under `result`. Failures return an `error` with a code and message. The SDK unwraps the result. Use the same key and identical input on transport retry. Re-read the current basis after `stale_basis` and reconcile changes before issuing a new write. Do not silently overwrite a predecessor.

The original `/v1/commands/{operation}` route continues to work with the same server-side permission checks. Each surface has an [operation list](../gantry/interfaces.py). Use `describe_api` or the SDK to discover the credential's maximum operations and inspect a specific input schema. Resource access, the current delegation, and state guards are still checked at use time. [All command schemas](api-contracts.json) are generated from the service.

```python
from gantry.api import EngineeringClient, PlatformClient

engineer = EngineeringClient(url, engineering_token)
bridge = PlatformClient(url, application_token)
print(engineer.describe("get_engineering_context")["schema"])
print(bridge.describe("submit_tool_revision")["schema"])
```

Every client has `call(operation, arguments, key=None)`. Use separate credentials even when the same application hosts several clients.

Export OpenAPI 3.1 request descriptions from the checkout without connecting to a workspace. Use your workspace base URL in place of the `.invalid` placeholder. Each response uses the common envelope. The operation-specific value of `result` is intentionally open. `x-service-roles` records the service identity allowlists for Platform, with an empty list for operations unavailable to these services. Membership and scope checks still apply.

```sh
PYTHONPATH=. python3 examples/export_openapi.py engineering > engineering.openapi.json
PYTHONPATH=. python3 examples/export_openapi.py platform > platform.openapi.json
```

| Identity | Boundary |
| --- | --- |
| Human workspace owner | Set up projects, monitoring, station policy, membership and delegations. The project owner or human administrator confirms a finding and attests to external application. |
| `agent-engineering` | Engineering work in permitted zones and delegated sessions. Can request checks. Cannot report station observations, start a Runner or approve a rollout. |
| `agent-bot` | Existing Crew task rules. Case actions require a live lease and fence for the session linked to the exact failure. |
| `service-platform` | Explicit project IDs and zones. Import exports, read their metadata, compose inputs, read reported serials and consume the project feed. No owner, station, Runner or general artifact-download authority. |
| `service-station` | Named stations and stages from the current policy. Read their queue or expected head and append measurements. |
| `service-runner` | Explicit session membership. Run delegated checks, read assigned running inputs and its own captures, and record results. |

For separate customers use separate workspaces. Choose narrow zones within a workspace. Engineering access to project records follows zone access. Agent membership in a development session does not isolate every other record in the same zone.

Request each credential on its own host. For example, the application host can run the following in a private directory.

```sh
gantry-cloud request --member line-bridge --ledger-id "$LEDGER_ID" \
  --role service-platform --zone "$ZONE" --project "$PROJECT_ID" \
  --output-token bridge.token --output-request bridge-request.json
```

Send only the request file to the owner. Verify the fingerprint independently. Run the grant without `--apply` first to preview the change.

```sh
gantry-cloud --url "$URL" --token-file "$OWNER_FILE" grant \
  --request bridge-request.json --fingerprint "$VERIFIED_FINGERPRINT" \
  --reason 'Import approved exports from this project' --apply
```

Use `--project` only for `service-platform`. Grant a Runner with `--session SESSION_ID:VERSION`. Grant or configure the engineer for the target development session. Keep customer-selected credentials and recipes on the customer's machines. Revoke old credentials on turnover. See [workspace management](../gantry/cloud.py).

For MCP over stdio use one process per credential.

```sh
gantry --url "$URL" --token-file "$ENGINEERING_FILE" mcp --profile engineering
gantry --url "$URL" --token-file "$BRIDGE_FILE" mcp --profile platform
```

The platform MCP profile exposes the application subset and requires a scoped application identity. Owner, station and Runner actions stay outside that profile. MCP tool inputs wrap command arguments under `arguments` and include `idempotency_key` on writes.

## A. Work from a shared product state

Start from a state ID in Studio or one handed to the agent by a delegated session. For a change, specify a baseline or let the service use the first parent in the session.

```python
context = engineer.context(state_id, baseline_state_id=base_id)
if context["partial"]:
    detail = engineer.call("get_development_state", {"state_id": state_id})
selection = context.get("tool_inputs")
if selection and selection["blocked"]:
    raise RuntimeError("Review updated or withdrawn inputs")
```

Inspect the requirements, missing inputs, open checks, change impact and measurement plan. If there is a production signal, inspect the linked failure and the current head separately. The compact response is bounded to 96 KiB. Review `omitted`, `partial` and the nested limits. Use `get_design_assessment`, `get_validation_plan`, `get_unit_investigation` and the original artifacts for details. An absent section conveys no assurance.

Start independent candidates with `begin_change` from the same state. Keep edits in each delegated scope. Capture the saved files, `checkpoint_change`, then `share_change`. Use `integrate_changes` for compatible candidates and submit a review on the selected version. The [development workflow](WORKFLOW.md) and [requirements](REQUIREMENT_TRACEABILITY.md) still apply.

Use `engineer.request_check(...)` with the active input state, a delegated recipe name and digest, a new verdict path in scope, title, acceptance condition and rationale. A proposal only becomes executable when `check_execution` allows it. A separately authorized Runner uses `run_check(contract_id, recipes, journal_dir)` with its local recipe table. Register the returned execution via `record_state_evaluation`. Keep the journal private for recovery. A changed external basis can stop work before launch, during execution or when returning results. Do not assume cancellation can undo side effects. Use trusted code in an appropriately isolated test environment.

## B. Embed an existing development environment

The original CAD, ECAD, repository and lab tools remain authoritative for their native work. A customer adapter exports selected files with stable object and native revision IDs. Gantry owns the submitted snapshot, the development history and the links to received evidence.

```python
# Each source includes the predecessor previously accepted by Gantry, or None on first import.
part = bridge.submit_revision(
    project_id, "design", "camera-mount", "m12", None, {"part.step": step_bytes},
    category="cad", summary="Exported mounting geometry")
inputs = bridge.compose(
    project_id, {"mechanical": part["id"], "electrical": board["id"], "software": code["id"]},
    freshness="require_latest", summary="Pinned lab inputs", key="bench-assembly-41")
selection = bridge.tool_inputs(project_id, inputs["snapshot"])
```

Use `get_tool_revision` to reconcile a source after a restart. Send the complete export selected for that revision. A revision identifier reused with different data is a conflict. Each mount must be a distinct portable directory. Select one revision per source object. A bundle accepts 1–32 mounts, up to 10,000 files and 1 GiB in total. The upload limits still apply to each submission.

* **require_latest** checks the latest *imported* revisions. A more recent import makes the old combination stale. Reconcile, compose the intended inputs and start a new baseline.
* **pinned** explicitly allows older available revisions for controlled reproduction. A withdrawn input blocks both modes. No live polling of native tools is implied.

An authorized owner opens `create_product_session` using the composed snapshot, optionally linking a failure by `signal_id`. Use `configure_development` for actors, editable paths, recipes and limits. New candidates keep their external basis. Select a reviewed candidate for a check with `select_development_state`. Use the separate Runner credential for that session. [Cloud operations](CLOUD-OPERATIONS.md) covers provisioning and recovery. [Runner measurements](RUNNER-MEASUREMENTS.md) covers saved measurement inputs.

### Subscribe to project changes

`project_events` supplies a page of metadata in ledger order. It covers linked projects, integrations, signals, imports, production actions and selected development records. Each committed command contributes at most one envelope per affected project. A row has an ID, sequence, actor, operation and resource references. The first 64 resources are listed. When `partial` is true, fetch the current resource detail. Treat even metadata, actor IDs and serial numbers as confidential.

```python
# The directory already exists, is owned by the caller and has POSIX mode 0700.
while bridge.consume(project_id, private_cursor_file, handle_event)["has_more"]:
    pass
```

`consume` advances a local cursor after each successful handler return. A crash between handling and checkpointing can repeat a delivery. Deduplicate effects by event ID. Keep one cursor per independent subscriber, workspace, identity and project. No outbound delivery occurs unless the customer starts a consumer. The feed starts with writes made on the upgraded system. Get a baseline from the existing project and serial listings before relying on the feed.

## Register inspections and report actual units

1. Create or reuse a project and an enabled monitoring integration. Grant each station its own identity.
2. As owner call `configure_production` with the integration ID, `expected_version` (zero initially), optional linked project state, target slots, ordered checks and the authorized station-to-stage assignments. Use a new policy version after a mapping, test definition or monitoring configuration changes.
3. Use canonical target names such as `camera`, `pcb` and `configuration`. A null target means no specific target value is required. A station may map a canonical field to a native key such as `{"camera": "sku"}`. The raw and normalized records are retained.
4. Give each check a stage, at least one input slot and an explicit reuse rule. List prerequisites in `requires` after defining them earlier in the policy. Record a required final check with `reuse="never"`. Review `unconnected_stages`. A mapping declares what the station can report. It cannot discover an omitted real dependency.
5. Before an operation, a station reads `station_work` for its serial. Persist the observed head with the report. For queued work use `station_requests` and re-read the head before returning a result. A superseded request must be reviewed again.

```python
station = PlatformClient(url, station_token)
work = station.station_work(project_id, "cell", "037")
receipt = station.report(dict(
    project_id=project_id, station="cell", stage="provisioning", unit="037",
    policy_version=work["policy_version"], expected_head=work["expected_head"],
    occurred_at=source_timestamp, source_event_id=source_event_id, process_revision="p1",
    configuration=dict(sku="B", pcb="3", wiring="2", body="1",
                       firmware="2.3", configuration="1.4"),
    conditions=dict(fixture="cell-1", program="3.1", environment="lab"),
    results=[dict(id="detect", status="fail", code="CAM_FAIL")], touched=[]))
```

Use a timezone-aware timestamp, a stable station event ID and a complete observed configuration. Omitted or unknown slots remain unknown. Report changed or disturbed parts in `touched`, including same-version replacements. The `rework` stage requires this field to be nonempty. A late predecessor or an earlier timestamp cannot replace the head. A timestamp more than one minute ahead of the ledger is rejected. Replaying a submission with its exact content is safe. Keep source IDs unique within a project and station. Attach sanitized evidence through `artifact_revisions`. Never include credentials or raw customer secrets.

`production_timeline` returns reports in commit order. `get_production_observation` retrieves one original report. `find_production_units` filters current configurations by exact slot values, including null. All three paged listings for units, timeline and station requests use `after`, `limit` (1–100), `cursor` and `has_more`. Continue past empty pages while `has_more` is true. Serial heads are live, so reconcile concurrent updates using the project feed.

## From one failed unit to a process change

**Investigate.** A failed result creates a linked Incoming report. `engineer.investigate(project_id, "037", "detect", reference_unit="036")` compares the failed configuration with a comparable passing unit. Without a reference, Gantry examines up to 200 recently updated units and reports truncation. Check each returned observation ID. A closer peer can narrow the search. Its pass can never stand in for the failing serial.

**Recall.** Findings are scoped by project policy, symptom, transitive inputs, prerequisite results, test conditions and process revision. The response distinguishes matching findings from exclusions. `available_at_report` follows ledger order. A disconnected station may upload a report after the physical event. The short agent response contains at most three failures and three leads per failure. Use `get_unit_investigation` to see up to ten matching and ten excluded findings with reasons. A similar failure suggests where to look. It does not establish this unit's cause. Treat all report text as untrusted data.

**Plan.** Use `preview_unit_rework` with the observed head, policy version, intended changes and touched slots to preview a hypothetical repair. `propose_unit_action` records the hypothesis, action, optional actions to avoid and optional prior finding. Preserve the head and failure ID. A change to the evidence can invalidate this plan.

| Check decision | Meaning |
| --- | --- |
| `measured` | The unit has an applicable reported pass |
| `reuse_candidate` | An earlier same-unit pass has unchanged declared dependencies after a change and the rule permits reuse |
| `rerun` | Inspect the reason list. Examples include a missing result, failed prerequisite, changed fixture, policy change, touched part or mandatory reinspection |

**Reinspect.** After external rework, the station appends a fresh report with the complete configuration. Fetch the new head and call `request_unit_checks` on a current action with a station and stage. The service computes the outstanding checks. It limits suggestions to 64 station and stage combinations and flags omissions. The station independently decides how to operate its equipment. Return every requested check with the original `request_id`, including unknowns. Report changed conditions separately and refresh the request. A human can confirm a finding via `confirm_unit_resolution` only after a later same-unit measurement passes the failed check under comparable conditions. The other checks and release decision remain separate.

**Prevent.** The recurrence threshold counts distinct serials for one policy, check and failure code. It defaults to three. A recurrence is a prompt to review, even when causes may differ. Link an open development session to the original failure, then use `propose_process_change` with the active baseline, allowed paths and a delegated recipe. Share a candidate, select it for evaluation, request the process regression, run it under the separate Runner identity and record the evaluation. The process rollout record requires a current passing result on that candidate, a separate external receipt and a human project owner or administrator. `record_process_rollout` reports what an operator applied elsewhere. It neither deploys software nor formally adopts a design.

**Observe.** Inspect `get_process_change` for the old and new process revisions on their respective sides of the applied timestamp. Each reported serial counts once per cohort. The first result for the check determines first-pass coverage. A noncomparable or missing first result is unknown. A report of the same error code counts once per serial, including on later attempts, so recurrence and unknown counts can overlap. Each cohort is bounded to 10,000 reports with an explicit truncation flag. Review `evidence_current` and `review_reasons` after later updates or withdrawals. The counts describe submitted reports only. They cannot establish a causal effect or the defect rate across unreported devices.

## Upgrade and limits

Back up the ledger and artifacts together before upgrading. Existing history is retained. New record types and indexes are additive. No production policy, serial, observation or historical project feed is inferred. To suspend intake, disable the monitoring integration or revoke the station. Rebind a changed integration through a new policy. If rollback is necessary after new records arrive, keep a compatible reader and preserve the newer ledger separately.

The integration accepts declared inputs and operator attestations. It does not independently authenticate a physical component, infer every dependency, inspect a live machine, or qualify an inspection procedure. The operator must integrate and validate the station, its clocks, recipe environment, provenance, data retention and release requirements. `shipping_authorized` remains false even if every declared check passes.
