# Reusing a measured check across a physical plan revision

Follow the reviewed Addy Osmani agent-skills revision `2686b620fc1fed2e8f60c704839c766b8594c6b6`.

## Acceptance and implementation sequence

1. Opt a saved v1 plan into single-check execution with its `runner_plan_scope` field set to `check`. Verify the whole plan against its authorized recipe and snapshot. Give the operation only its check, its referenced component definitions, and all common plan fields. Capture exactly which projected bytes were executed. An old Runner receipt without this binding continues to use the whole-plan rule.
2. Given a changed plan, compare the projection against an authenticated source receipt and the authorized recipe for the new plan pin. A sibling edit may reuse historical observations, including failure. A changed condition, criterion, component, common field, evaluator, environment, input, required revision or command must require remeasurement. Missing or ambiguous bindings and damaged evidence must yield a conservative result.
3. Exercise both a real subprocess and the same state/Studio query used by reviewers. Return original results with their execution and state, changed inputs/conditions, and the compared pins. Do not transfer formal verification or adoption status. Keep reads bounded and preserve authorization, current delegations, and old record formats.
4. Compare actual reviewer decisions and latency on two saved variants outside the public repository.
