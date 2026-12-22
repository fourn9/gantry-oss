# Hand off a field incident

Use this workflow when one engineer receives a unit report and a colleague needs to reproduce it against a particular design and controller. Have a saved project state or project upload, a monitoring connection, and an authorized workspace account for each participant.

1. Open the project's **Work** tab, then **Field reports**. In **Incoming**, record or open an observation. Enter the unit, the time the symptom occurred and the configuration the source reported. Leave missing fields empty. An adapter can submit the same data with `ingest_signal`.
2. Choose **Investigate**. Inspect the hardware, firmware and settings with their source revisions. Independent reports that disagree appear together. If the deployed state is unknown, explicitly choose a saved state or upload for reproduction. The investigation retains the report revision, the evidence available when it opened, and the chosen working reference. Subsequent reports can inform a new investigation.
3. Use **Settings** to grant a workspace member the session and file scope they need. Select **New incident work**. Capture the editable design, its linked files, the controller and the check using the connected workspace. **Share update** publishes an unfinished version.
4. In that work's **Checks** view, select **Record integration finding**. Choose a requirement revision, select at least two different files on the shared version, describe what agrees or differs, and optionally notify a teammate. Gantry verifies the file hashes and records the finding and mention together.
5. The recipient opens **Inbox**, selects the mention and sees that same work, state and requirement. **More → Connect / continue** supplies the command to restore into a fresh directory. The restored `context.json` includes the investigation basis under `state.incident`, findings and remaining checks. The recipient reruns the check with the restored sources, shares a correction and can notify the original engineer.
6. Inspect **Requirements → Related** to compare the findings and their source files. The original finding remains on its shared version. A passing check applies to its declared inputs. Other required checks and the human adoption decision retain their own status.

## Integration details

- `get_signal` returns the current evidence packet for a unit observation. Pass `source_revision` and `incident_basis` to `create_product_session` to start against what the reviewer actually read. If the basis changed, fetch it again before selecting a state.
- A registered unit can have observations from multiple sources. Gantry uses the latest applicable observation per source at or before the incident time. Matching labels are reported values. Only an explicit, resolvable reference can identify the saved state. A project baseline on its own supplies no evidence of deployment.
- `studio_record_requirement_review` accepts a work, shared state, pinned requirement revision, finding, disposition, exact source paths and hashes, and optional recipients (supply an empty `mentions` list for none). Work, Requirements and restored context show the latest 50 applicable findings and flag truncation. Earlier discussions remain on the original work. Informational reviews use existing session, recording and command permissions. A mention confers no access.
- Existing ledgers need no migration. Cases without a unit report use the existing workflow. New cases retain evidence from the point of capture; historical reports can only establish facts their sources actually recorded.

For instrumented work, [configure Runner measurement capture](RUNNER-MEASUREMENTS.md) so the next reviewer can see which measured inputs still apply.

## Try it locally

The [two-engineer example](../examples/incident-handoff/README.md) provisions a disposable workspace and reproduces a failed command-limit check. The optional FreeCAD step saves and reopens native geometry. Physical testing, installed CAD extensions and dependencies outside the captured files require their respective environments.
