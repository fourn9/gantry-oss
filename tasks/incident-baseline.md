# Field investigation baseline

- A monitoring report identifies a project, unit, event time and source revision. Project-scoped unit observations at or before that instant can corroborate or contradict its hardware, firmware and configuration. Keep the reporting source, revision and observation time per claim.
- A unique reported state can launch an investigation. Unknown or conflicting evidence requires an explicit project state or uploaded snapshot. Project defaults are never deployment evidence.
- Starting work checks the reviewed source revision and evidence digest when provided, validates project/actor access, and freezes the evidence and working baseline across checkpoints and handoff.
- Verify equivalent inputs, corrections, stale reads, late observations, other project/actor access, ambiguous and missing data, replay, and existing GitHub and monitoring behavior.

Implemented in the existing signal, project session and continuity commands. Use `get_signal.incident.basis_id` as `incident_basis` together with `source_revision` when starting from a reviewed report. A new unit observation can change the comparison basis without changing the source revision. `session_details.investigated_source` and `mentor_context.investigated_source` identify the frozen original. Fresh reports remain independently accessible.

The Core writes immutable `state.incident` for a bound investigation. The caller retains its free-form `context.environment`, including any properties named `incident`. A working state or uploaded snapshot is explicitly labelled when deployment cannot be resolved. Attaching evidence requires a project upload or a readable saved project state. For automatic triage a missing deployment or mixed field events are held; later unit evidence reopens analysis of a held field event. Project membership of historical unit observations is established with `unit.data.project_id`.

The restored `context.json` includes `incident_report` with the first 4,000 characters of the original symptom, truncation status and immutable references. The stored development state carries the evidence packet, and the report body is retrieved from the original signal revision.
