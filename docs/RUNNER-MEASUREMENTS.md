# Carry measurement evidence into a design revision

See [Engineering briefs and physical evidence](ENGINEERING_BRIEF.md) for versioned measurement decisions, delta reads and guarded handoffs. The [evidence guide](LEDGER_CORE_EVIDENCE.md) covers scoped transfer, interrupted reports, retries, corrections and change traces.

Open the shared revision in Studio and select the **Measurements** summary beside the revision note, or open **Checks**. Each recorded check has an action for the selected version. Expand **Evidence** to see the source result and the reason for reuse or re-execution. A CAD length can still describe an unchanged CAD file after a controller edit. A travel-limit check that also reads the controller needs to run on the new combination. The source's numerical result can be a failing observation.

API clients receive the same guidance in `get_development_state.measurement_plan` and `studio_work.selected.measurement_plan`. Use the target state ID on the plan and the source state ID on each observation. Handle an empty plan as lack of recorded Runner evidence. A partial plan indicates incomplete history or a bounded response. A missing source must be treated as requiring evidence. Formal verification and adoption use their own fields.

## Configure an instrument once

1. Save the [version 1 physical plan](HARDWARE-ADAPTER.md) with the design. Each check names its input files, evaluator and version, environment, test conditions, metrics and units, criteria, and output report. Bind the applicable requirement revisions. Include the measurement program itself and its project dependencies among the input files. Use distinct check IDs for a dimensional observation and a cross-discipline invariant.
2. Add a `measurement` object to the local recipe used by the development worker. Supply `plan_path`, the SHA-256 of the exact plan bytes in `plan_sha256`, the plan's `check_id`, `runtime_files` and `input_coverage`. Pin the absolute executable in the recipe's argv and in `runtime_files`; include the tools/libraries on which the measurement depends. Values in `runtime_files` are SHA-256 digests of the corresponding files. For example, a Python measurement can use the following structure with the local values filled in.

   ```json
   {
     "recipes": {
       "rail-length": {
         "argv": [
           "/opt/tools/python",
           "-I",
           "-B",
           "checks/measure.py"
         ],
         "measurement": {
           "plan_path": "checks/physical-plan.json",
           "plan_sha256": "<sha256 of the saved plan>",
           "check_id": "rail-length",
           "input_coverage": "declared_complete",
           "runtime_files": {
             "/opt/tools/python": "<sha256 of the executable>"
           }
         }
       }
     }
   }
   ```

   Use `declared_complete` only if the recipe owner can account for its project files, runtime and external conditions. Use `partial` for a tool that consults additional unbound files, a live service, a changing device or an unknown calibration. The working directory contains just the selected check's declared inputs and the plan. The trusted local executable still runs with its OS account.
3. Authorize the digest of the individual recipe (the object under `recipes.rail-length`) through the session's existing delegation. The work contract must pin the input state and snapshot and permit the report path as an expected output in its write scope. Have the tool write the plan's JSON report, including input digests, conditions, environment, evaluator, measurements, units and limitations. A completed tool can validly report a value outside the criterion. A failed process or invalid report cannot establish a reusable observation.
4. Execute the existing contract through the worker. Retain its journal for retries. A retry of the same finish resumes delivery. To measure again, request a new execution with the installed recipe matching its authorized digest.

   ```sh
   gantry development-worker --session-id "$SESSION" --contract-id "$CONTRACT" \
     --config recipes.json --journal "$JOURNAL"
   ```

The worker captures the evidence when it collects the run. The ledger binds it to the exact execution, input state, snapshot, approved recipe and result artifact. Opening a later state recomputes the applicability from the recorded identities and current inputs. Preserve the historical receipt when a measurement must run again. Older sessions and recipes without measurement capture continue to work; their free-text findings do not backfill these records.

## Reuse across plan revisions

A physical plan can include the top-level field `"runner_plan_scope": "check"`. The Runner verifies the entire saved plan against the approved recipe and creates a working copy at the same path containing the selected check, its referenced component definitions and every common plan field. The probe reads this working copy. Its canonical SHA-256 digest is stored as `check_plan_sha256` in the measurement receipt alongside the full saved plan digest. This mode suits tools that can execute one check independently.

For a changed saved plan, approve the recipe for the new pin through the session policy. Core derives the expected digest from the archived recipe by replacing only its full plan digest. An approved alias matching that exact digest identifies the equivalent launch command and its runtime, including the coverage declaration. No special alias naming is required. A check whose executable inputs, projected plan and contextual bindings still match can reuse its old measured value and original pass or fail. A changed condition, referenced component, common plan field, criterion, runtime or input requires another run. A new required check in the compared scoped plan is listed as awaiting measurement. The state and Studio views include the target plan and projected digests, the equivalent authorized recipe if present, and any changed conditions that fit in the bounded response.

Existing operators can continue to use whole-plan execution. Historical receipts without a projected digest require a fresh measurement for changed plans. Enabling the field and making fresh captures establishes this binding for later revisions. An operation that needs sibling check definitions must use whole-plan execution. Record pose or other physical calibration dependencies in the check's versioned conditions or input artifacts. Stable source code alone does not establish an unchanged external environment. A view describes the applicability of the historic observation to the named procedure. The target's verification and adoption states remain separate.

For positive use, Core verifies the saved plan, direct inputs, recipe, report, measurement receipt and terminal process receipt against their SHA-256 digests. This includes older measurements without a physical scope. A state view shares a 4 MiB budget for distinct evidence chunks and a 32 MiB logical verification budget. Only the exact execution that was checked can use the result. If a checksum or budget prevents a complete read, withhold positive use and resolve the reported cause. A full file preview or restore can also return an integrity error. Keep independent physical confirmation separate from file integrity.

A reusable observation establishes only the measured quantity under its declared conditions. Together with a formal test and on-device evidence it can inform a review. It does not identify which drawing was installed in a particular machine or establish physical performance under a different load.
