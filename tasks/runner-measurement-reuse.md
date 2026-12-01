# Open a revised design with its measurement evidence

A reviewer opening a saved revision needs to know which earlier observations still cover the current inputs and which tests require a fresh execution. The Runner records evidence at completion so a later reviewer can recover the measurement, origin and dependency comparison from a single state read. An observation's narrow scope and its evidence remain visible independently of formal evaluation, adoption and physical confirmation.

## Acceptance and implementation plan

1. Extend the existing authorized execution/Runner collection path. Bind the registered measurement definition, immutable source state/snapshot, its complete versioned file inputs, evaluator, environment, requirement and output to a completed execution. An interrupted or malformed operation cannot create a reusable result. Preserve existing recipes and retry behaviour.
2. On the normal state/Studio work read, compare trusted input identities to the selected version. Return the prior result and its origin, a reason including specific changed or unavailable inputs, and whether to reuse or rerun. Fail closed for missing dependencies or authority, unknown environment and conflicting or incomplete evidence. A historical result cannot set the selected state's formal verification or adoption.
3. Display these recommendations and their evidence in the existing Checks view on the selected revision. Test isolated paths with disjoint and changed dependencies, missing evidence, legacy history, failures, retries and ordinary Studio/API entry points.
4. Exercise the shipping Runner, HTTP service and native instrument. Compare real work in fresh independent local reviewer contexts on the same two updates with and without these additions. Count explicit cross-version evidence lookups, unnecessary measurements, accepted first submissions and elapsed time, including time taken by the capture path. Report setup and rollout limits separately.

Use the previously reviewed Addy Osmani agent-skills revision 2686b620fc1fed2e8f60c704839c766b8594c6b6. Use synthetic examples in the repository. Keep trial ledgers, role identities and private timing data outside the source checkout.
