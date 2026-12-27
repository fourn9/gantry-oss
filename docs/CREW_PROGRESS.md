# Scoped work assistance

[Use fast candidate checks from a local project or Engineering API client](EXTERNAL_AGENT_PROGRESS.md).

Crew actions remain Bot decisions. A customer can enable mechanical steps in the approved private configuration for a development Worker with `agent_loop: true`. Existing Workers keep their usual behavior. The policy is part of the environment digest. Review and renew the runtime registration after changing it.

## Request one check

Add this member to the verifier's configuration, replacing the sample hash with the SHA-256 of the exact frozen plan file.

```json
{
  "work_assist": {
    "auto_check": {
      "tool": "bench",
      "plan_sha256": "1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef"
    }
  }
}
```

The owner must already have installed the same tool in `local_tools` and mapped its `tool_evidence` to a plan path. Use a sandboxed, repeatable, offline check with no physical effects. Never enable this policy for a physical actuator or a privileged command. A hash identifies the reviewed plan, not its truth.

A manager with independent `submission_checks` can include `request_measurement: true` on a direct `verify` assignment. Select the current saved candidate, inherit all its assigned requirements, include the plan and all inputs in dependencies, assign exactly the report paths as write scope, and omit prerequisites and child submission checks. The manager must wait. The receiver checks the scope, discussion, candidate, full plan, owner policy and lease before the first measurement. Disagreement or a partial request prevents automatic execution. A matching tool runs through the normal sandbox, checkpoint and evidence path. The verifying Bot reviews even a passing measurement. Tool failure returns control for diagnosis. The manager decides whether to revise or submit with a verification task ID. The existing independent evidence checks run again on submission. There is no adoption.

The tool action receipt records provider kind `guarded_progress`, the reason and the digest of the intent. These steps do not spend a model turn. Unknown execution outcomes remain held for reconciliation. Remove the policy and renew the registration to disable it.

## Save a candidate and ask for verification

Set `work_assist: {}` on the manager Worker to enable the following action. This does not enable automatic tool execution. The owner must separately opt the receiving Worker into the pinned check.

```json
{
  "action": "prepare_candidate",
  "arguments_json": "{\"edits\":[{\"path\":\"part.txt\",\"content\":\"3\"}],\"verify_with\":\"lab\",\"question\":\"Check the new support over the full load range.\"}",
  "rationale": "The support thickness changes the load margin."
}
```

Only complete, byte-matching text previews of existing, writable frozen-plan inputs are eligible. The Worker checks all proposed edits before starting. It executes at most four chosen edits with exact hashes, each separately checkpointed. It requests the independent check and waits on the new state. The Bot names the changes, the verifier and the question. Core retains authorization and submission control. The Worker does not invent an engineering solution or accept a result.

The sequence is interruptible. Each successful checkpoint survives interruption. An objection, assignment change, required reassessment, mismatched version, rejected action or unknown outcome stops automatic progress. Review the saved prefix and latest discussion before deciding again. Ordinary edit and delegation actions remain available for larger changes, binary or partially displayed inputs, manual work and subset plans. Every deterministic step links to the choice via an intent hash. A task can finish as completed only through the normal report path.

## Check a saved proposal while future choices are open

When a declared forecast permits only shared preparation (`prefix_only`), the Worker keeps batch edits disabled. A manager may still make ordinary, explicit edits to a digital proposal. After saving all intended changes, the manager can choose `request_saved_check` with exactly `{"verify_with":"lab","question":"Check the saved proposal against the assigned load cases."}`. The Worker binds a single independent verification to the current saved state and waits. This action accepts no edits, state override, command or approval. A measurement of a proposal cannot settle an unknown installation condition.

Use the manager's existing `work_assist.planning_path`. Include that forecast in the independent plan inputs. Declare the plan, all inputs and forecast sources in the assignment dependencies. Keep the plan, forecast and its sources unchanged. At least one check input must have changed and every changed input must be fully visible and writable. A stale or incomplete forecast, mandatory consultation, active objection, out-of-scope reviewer or previous review of the same state prevents the shortcut. Missing information may require a new assignment or the ordinary manual path. The verifier needs their own pinned policy for automatic measurement. Review and submission still require separate decisions.

## Decide how far to proceed with missing information

For an authorized full read use `EngineeringClient.context(state_id, purpose="plan", progress_path="planning.json")`. For the same projection in a Worker set `work_assist.planning_path` to that path. Save the plan as an ordinary versioned input. This advisory projection is separate from the engineering submission basis. The command requires artifact read access. Deltas intentionally exclude optional plans.

```json
{
  "version": 1,
  "complete": true,
  "sources": [
    {"path":"offset.txt","sha256":"6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b"}
  ],
  "requirement_refs": [],
  "scenarios": [
    {"id":"left","signals":["L"]},
    {"id":"right","signals":["R"]}
  ],
  "designs": [
    {"id":"left-bracket","steps":["make-blank","drill-left"],"responses":{"left":["fit"],"right":[]}},
    {"id":"right-bracket","steps":["make-blank","drill-right"],"responses":{"left":[],"right":["fit"]}}
  ]
}
```

Here the source is one ASCII byte `1`. List every declared premise with its SHA-256, the current requirement ID and revision pairs, and the possible observation labels per scenario. Reuse step and response IDs **only** for identical operations and conditions. The caller supplies the finite feasibility table. Gantry cannot infer the completeness of real-world assumptions from it. An empty response list explicitly means infeasible. An omitted scenario or `complete: false` means unknown. Multiple signals per world are allowed.

`work_progress.frontier` gives maximal common prefixes with a feasible continuation for each distinguishable observation. The example supports making the blank and waiting before drilling. `commitments` lists early choices that each admit a consistent response for every signal. If both sides produce the same signal, a response must work for both. The Worker offers no automatic candidate steps for unknown, ambiguous or stale advice. No command is executed from a planning file.

Statuses are `common` for a design with a uniform response, `conditional` for an early design needing a later observation, `prefix_only` for shared preparation, `wait` for no shared steps, `observation_insufficient` when the signals cannot disambiguate, and `infeasible` if any scenario lacks even an individual solution. `incomplete`, `invalid_plan`, `stale_inputs`, `stale_requirements`, `source_unavailable` and `scope_too_large` require review. Limited to 64 KiB of UTF-8, 64 sources, 16 scenarios, 32 distinct signals, 12 candidate designs and 20,000 bytes of projected advice. The result labels its source and explicitly carries no verification or adoption.

## Estimate optional consultation

The optional `consultation` member uses declared scenario weights and the wall-time cost of redoing **reversible preparation** for each design in each scenario. For example, insert this object under the key `consultation` in the plan above.

```json
{
  "weights":{"left":1,"right":1},
  "rework_ms":{"left-bracket":{"left":0,"right":10000},"right-bracket":{"left":10000,"right":0}},
  "questions":[{"id":"side","to":"mechanical","mandatory":false,"wait_ms":3500,"overlap_ms":2000,
    "responses":{"left":{"L":800,"R":200},"right":{"L":200,"R":800}}}]
}
```

Each row of possible replies is a conditional distribution in thousandths. Gantry compares the least expected rework before asking with the sum of the best attainable losses for each possible reply, weighted by the joint distribution. Subtract only the non-overlapping wait. The example saves an estimated 1,500 ms. The integer numerator and denominator preserve the exact net result. Costs and probabilities are customer estimates. There is no hidden default accuracy or inferred speedup.

Compare one proposed question at a time. Treat `ask`, `defer` and `tie` as guidance for the Bot. Recalculate after an answer. A missing estimate yields `unknown`; mandatory questions retain `required` even when expensive. Required reviews, safety checks and live authority always apply. A probability is never evidence of a physical pass.

## Compare alternative assemblies

Add a `portfolio` to the same plan to compare future work after the signal is observed.

```json
{
  "existing":["left-bracket","right-bracket"],
  "unit_ms":{"variants":10,"changes":8,"checks":5,"handoffs":3},
  "burden":{
    "left-bracket":{"setup_ms":0,"changes":["left-part"],"checks":["program"],"handoffs":["design"]},
    "right-bracket":{"setup_ms":0,"changes":["right-part"],"checks":["program"],"handoffs":["assembly"]}
  }
}
```

Declare one row for every design. Only reuse a work ID in the same category when it denotes the same piece of work, such as writing a common test program once. Give actual measurements against different variants different IDs. Gantry enumerates at most 4,095 nonempty subsets. It charges setup per selected design plus the declared unit rates times distinct counts. It requires a design and a compatible response for every observation. It reports witnesses for the existing and minimum-cost sets, and the number tied. Ties favor fewer variants and then sorted IDs. An infeasible reference has no savings estimate. This is a work estimate. It does not compute elapsed critical-path time or alter verification obligations.

For a new adjustable dimension use `sizing` independently of the design library.

```json
{
  "unit":"um","origin":-1,"pitch":2,"margin":1,
  "ranges":{"left":[-5,3],"right":[1,7]}
}
```

Use integers in the same unit. Intersect the closed acceptable intervals by observation, shrink both ends by the margin and snap inwards on the grid. The example needs two positions, 1 and 5. The algorithm takes the right endpoint of the earliest-ending remaining interval, then discards intervals containing that point. The disjoint witness intervals are a lower bound equal to the number of settings returned. An empty interval blocks coverage. Unknown inputs return `incomplete`. This independent one-dimensional estimate cannot establish feasibility across coupled dimensions or override the top-level status.

## Keep current handoffs separate from learning

For an automatic, single independent measurement dispatch, the Worker declares `dispatch_only` on its finish call. Core validates the exact waiting receipt including the typed request. It retains the task, authored rationale, actions, handoff, working state and role-local receipt. The delivery acknowledgement alone is not promoted to an organization lesson and does not start a speculative reflection. Other reports, explicit observations and corrections retain their ordinary learning lifecycle. No text matching classifies developer reports.

With `work_assist` a manager sees the latest matching verifier's actual report when its serialized size fits 8,000 bytes and the prompt budget allows. If truncated, use the explicit references in the existing context. An authored report does not supersede the evidence assessment or the submission-time checks.

A verifier with `auto_check` may additionally set `work_assist.reflection_delay_seconds` to an integer from 1 through 300. This option only affects automatic processing of the queued reflection for a completed requested check. The report, evidence, faults and explicit corrections go to the parent immediately. The verifier defers generating a new hypothesis until the parent leaves its active review cycle or the delay expires, whichever happens first. The reflection remains listed and may be processed explicitly. The next worker poll processes eligible records even after restart. No configured delay means immediate processing. Distinguish delivery latency from the cost of finishing all reflections when measuring this option.

## Explain unresolved branches and the latest useful reply

For each blocked signal, `conflicts` returns one inclusion-minimal incompatible set of scenarios. Removing any one member restores a feasible design and common response **for that subset**. A conflict can involve more than two scenarios. Resolve the ambiguity or change the available designs before relying on the result.

If a distinguishing observation is possible, an optional `timing` estimate can reserve the remaining work. Insert the following member value under `timing` in the first planning example.

```json
{
  "available_ms":10000,"after_ms":6500,"expected_reply_ms":4100,
  "steps_ms":{"make-blank":2500}
}
```

Start the observation and the common prefix together. Include remaining critical-path work and mandatory verification in `after_ms`. Using the maximal prefix in this example allows 3,500 ms for a reply. The estimated overrun is 600 ms. A missing duration for a prefix step disables the estimate. No meeting, timeout, check or deadline is created automatically.
