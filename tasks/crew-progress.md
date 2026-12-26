# Scoped progress and verification

This extends the Crew organization and engineering evidence specifications. The goal is to shorten the path from an assigned change to an independently checked delivery. The owner and the assigned Bots retain their existing responsibilities. Addy Osmani agent-skills revision 702dac3bb2282d8c88c003acb15070e21331cd08 is pinned for this task.

## Capability map and acceptance

1. **verified-progress** depends on the existing task, physical plan, execution journal and delivery receipt. A Worker can perform a narrowly pre-authorized first check on an exact delegated candidate. Offer exact hashes for the small files actually shown and let a manager explicitly send a saved edit for verification without an extra model turn for ID copying. Journal deterministic actions separately. An invalid edit, changed authority, wrong file set, stale plan, unreviewed tool or unresolved discussion cannot trigger an automatic continuation. Review, independent submission, rechecking, refusal and correction remain in the usual path.
2. **conditional-work** uses a versioned optional planning file on the selected snapshot. Calculate common work and conditional options across finite alternatives, including the difference between possible now and possible only after an observation. Incomplete declarations and stale inputs cannot support progress claims. Expose the same advisory result through the Engineering API and Crew.
3. **consultation** builds on conditional-work. Compare expected avoidable rework with marginal delay for each supplied question. Give evidence, units and tie behavior. Required review and hard constraints take precedence over expected values. A Bot chooses whom to ask and whether to act.
4. **future-coverage** builds on conditional-work. Search combinations of declared alternatives covering the required scenarios. Show a witness, modifications, verification and coordination burden, feasibility and assumptions. Missing feasibility cannot imply coverage. This is planning support, not automatic modification.
5. **Validation** covers algorithmic counterexamples, API authorization, real Worker transitions, failure/restart boundaries and full regressions. Live comparisons use separate, non-repository fixtures. No live data or model logs belong in this repository.

## Boundaries and checks

Use Python 3.11+ standard library and existing Gantry contracts, e.g. `require(condition, 'invalid_input', message)`. Keep changes additive, opt in to local execution and pin policy in the runtime definition. Restrict work, byte counts and identifiers. Do not add a DB migration, provider, permissions, hardware operations, or routes for automatic approval. Treat model commands, documents and measurements as separate trust domains. Roll back by removing the optional Worker policy and using the existing single-action calls. Retain all issued records.

- [x] Run focused red/green tests for each capability with `python -m unittest discover -s tests -p 'test_crew_progress*.py'` and `python -m unittest discover -s tests -p 'test_engineering_progress*.py'`.
- [x] Exercise saved-candidate verification, plan changes, interruptions, no authorization and the legacy path.
- [x] Compare bounded searches to independent small enumerations. Confirm API and Worker parity.
- [x] Run `python -m unittest discover -s tests -p 'test_*.py' -q`, `python -m gantry.security_check`, `node --test tests/test_*.mjs`, `node --test website/tests/*.mjs`, and a package smoke check.
- [x] Review documentation, performance boundaries, defensive validation and owner-facing fallback.

### Follow-up in this task · request a check without editing

An uncertain future variant may allow only common preparation. Keep the batch edit path closed. A Bot that has explicitly saved a candidate can request the independent check on the current saved bytes with one new choice. No edits, fabricated success, new approval rights, implicit verification, inferred candidate or change to the old policy by default. Use the existing work assistance, frozen-plan, receipt and explicit submission path.

- [x] Offer only on an independently checked, changed snapshot with a valid, pinned preparation-only forecast. Require current, fully declared input versions and an approved verifier. No blocked discussions or mandatory questions.
- [x] Test positive and negative paths through the real worker. Reject editing, a wrong state, a changed discussion, stale sources, duplicate checking of the same candidate and wrong authority. Replay interrupted operations.
- [x] Check payload and API compatibility, regressions and setup documentation. Keep operational studies and private inputs outside the source repository.

The focused Worker suite includes loss and redelivery of the verification receipt. The caller still owns the proposal, the recipient, interpretation and submission. Revert to explicit delegation by omitting the optional forecast in the Worker configuration.
