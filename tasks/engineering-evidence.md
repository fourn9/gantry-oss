# Measurement applicability and purpose-specific engineering reads

Addy Osmani agent-skills fixed for this change at 702dac3bb2282d8c88c003acb15070e21331cd08
from the shared addyosmani-agent-skills/revisions cache. Baseline tree 5670c5e86d852657029a80090e5e8d9e0aadad60.
Use small red/green slices, contract tests through Service, adversarial access and bounded reads,
replay checks, complete suite and a separate private paired experiment. Do not commit experiment material.

1. P0. An approved check can describe physical state and per-branch dependencies. Keep the
   approved declaration, observed coverage, counterevidence, revisions and report reference distinct.
   Verify the projection against immutable inputs. Expose reusable, rerun and hold separately.
   A valid failing result remains a failure. Missing, partial, unauthorized or legacy observations
   cannot authorize use on the strict path. Keep legacy reads and recorded events replayable.
2. P0. A single scoped engineering read exposes the chosen version, changes, the exact checked
   version(s), evidence, unresolved work, blockers and source handles. Keep independent review,
   write authority and adoption separate. Recheck freshness at use. Exercise SDK, service and Crew.
3. P1. Delta refresh must invalidate on late evidence and changed dependencies even without a design
   change. Never serve one principal's past rows to another. Fall back to a fresh view on bad cursors.
4. P1. Separate candidate discovery from material changes to an adopted basis before and after plan
   registration. Unknown impact and corrections must still stop stale actions.
5. P1. Maintain rebuildable parent-derived projections of engineering dependencies. Compare to a
   full build, including deletions and corruption. Do not move data to another database engine.
6. P2. Use authorized primary sources alongside scoped, versioned lessons. No inferred memories
   can become verification facts. Bound all model-facing data and surface uncertainty.

Compare exactly matched synthetic tasks privately, with correctness gates, resource accounting,
failed attempts and timing to independent receipt. No physical validation or production adoption.
