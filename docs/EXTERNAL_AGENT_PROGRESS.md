# Checking a draft with an external agent

These operations are available in this source revision. Follow the [source setup](../README.md#connect-your-local-agent) and check which tools your installed version and credentials expose.

A Claude, Codex or custom client can choose normal file operations, check a saved candidate, or combine small edits with a check. These calls do not start a model, choose a design, share it or adopt it. Clients decide when to reason about evidence. Delivery and unchanged polling alone trigger no learning or replanning in Gantry.

## Local project MCP and CLI

Review the exact file scopes and command at connection time. For example, in a project with these files and an approved interpreter, run the following.

```sh
gantry connect . --client claude \
  --path geometry.json --path control.json --path plan.json --path constraints.txt --path tests/ \
  --write-path geometry.json --write-path control.json \
  --goal 'Prepare an unadopted assembly draft' --done 'Return measured gap and limitations' \
  --progress-path plan.json \
  --test-command 'fit=["/usr/bin/python3","-I","-B","tests/fit.py"]'
```

For Codex use `--client codex`. Use a work-capable connection. The optional `--progress-path` goes with a custom goal and completion conditions. Pin the [scenario document and its premises](CREW_PROGRESS.md) outside the write scope. Omit that option when no planning model exists. Reconnect with the owner's consent to change the delegation.

| MCP tool | CLI action after `gantry project` | Effect |
|---|---|---|
| `project_work` | `work` | Read editable text, delegation, planning results, approved command names, available actions and `work_basis` on the clean main checkpoint. |
| `project_prepare_candidate` | `prepare-candidate` | Validate replacements, edit under the project lock, checkpoint a draft and run one approved local command in an isolated scratch copy. |
| `project_check_saved` | `check-saved` | Check the exact saved main checkpoint without editing. |

Example MCP arguments follow. Use the returned basis in place of the placeholder, the same set of paths and complete replacement contents. For a saved check omit `edits`. Pass JSON on stdin with `--input -` for CLI actions.

```json
{"paths":["geometry.json","control.json"]}
```

```json
{
  "paths": ["geometry.json", "control.json"],
  "work_basis": "<64-character work_basis from project_work>",
  "command": "fit",
  "rationale": "Measure the full travel envelope",
  "request_id": "slot-fit-01",
  "edits": [{"path":"geometry.json","content":"{\"slot_mm\":6}"}]
}
```

Check `scope=command_exit_only`, receipt ID, input and result hashes, time and up to 8,192 characters of output. Evaluate the measurement criteria separately. A timeout, cancellation or output limit is incomplete. The draft still needs any required independent check and review. Linked requirements outside this scoped adapter and blocked sources require the ordinary review path.

Use one to four existing UTF-8 inputs, each at most 16,384 bytes. Serialized inputs and edits each have a 48,000-byte limit. Reuse a request ID only for the same intent. A completed operation returns the same receipt while its basis remains current. Inspect dirty workspaces and explicitly checkpoint or restore them. File edits, checkpoints and execution span separate systems. An interruption can leave partial edits or a saved draft without evidence. Inspect the files, journal and receipts before issuing a new ID. An interrupted operation never relaunches a command on retry.

## Engineering API and remote MCP

Use the existing authenticated [API envelope](PRODUCTION_APIS.md) at `/v1/engineering/<operation>`, the Python client or `gantry mcp --profile engineering --require-agent`. MCP wraps a payload in `arguments` and requires `idempotency_key` on writes. Grant a scoped engineering identity explicitly. Existing tokens with older allowlists do not gain commands automatically. Never give an agent owner or Runner credentials.

An owner includes this optional field in the **complete** `configure_development` policy for an execute-mode session. Register the trusted recipe digest, pin an active state, scope the inputs and new verdict path for writing, authorize the engineering principal and bind a separate `service-runner` to the session. Exclude the final field when there is no forecast.

```json
{
  "candidate_check": {
    "recipe": "fit",
    "inputs": ["geometry.json", "control.json"],
    "verdict_file": "fit-result.json",
    "progress_path": "plan.json"
  }
}
```

A replacement policy omitting or clearing this field removes that delegation. Active-state checks, incident workflows, automated sessions and required review teams retain their existing routes. A proposal cannot change the recipe, add a file, modify a premise or use someone else's draft.

```python
from gantry.api import EngineeringClient

client = EngineeringClient(server_url, scoped_agent_token)
work = client.work(state_id)
if "prepare_engineering_candidate" in work["actions"]:
    request = client.prepare_candidate(
        work, edits=[{"path": "geometry.json", "content": '{"slot_mm":6}'}],
        rationale="Check full travel", key="slot-fit-01")
    result = client.check_result(request["contract_id"])
```

| Operation | Meaning |
|---|---|
| `get_engineering_work` | Exact editable inputs and basis for the selected state or the head of your unshared draft. |
| `prepare_engineering_candidate` | Save a change and propose verification in one ledger transaction. Keep the current selection. |
| `request_saved_engineering_check` | With `client.request_saved_check(work, rationale=..., key=...)`, propose verification of an existing eligible changed head. |
| `get_engineering_check_result` | Revalidate authority, delegation, sources, requirements and head. Return the bounded Runner report, explicit status and evidence references. |

The Runner polls the existing scheduler with its trusted recipe registry. Use an isolated Runner for untrusted data. Separate job directories alone do not sandbox a recipe. Treat inputs as data. The recipe must write the expected JSON verdict and exit normally even when reporting a failed measurement. Without an eligible Runner, a proposal stays pending.

Use `continuation` to wait for the Runner, review evidence, revise or refresh. Keep the last full reply. On both work surfaces `if_work_basis` suppresses repeated content after revalidation. On result reads `if_result_basis` does the same for a matching eligible result. On `unchanged=true` reuse only your own matching cached reply. Ordinary client code can handle unchanged polls without another model decision. A stale response cannot validate a past verdict.

A saved-only check can remain available for a common preparatory prefix where a full plan would be premature. Unresolved mandatory consultation, stale inputs and missing evidence never grant approval. A recipe verdict applies to the specific draft alone. Submit, review and adopt separately.
