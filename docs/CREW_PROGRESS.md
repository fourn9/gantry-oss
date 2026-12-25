# Scoped work assistance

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
