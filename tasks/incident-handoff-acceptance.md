# Field incident handoff acceptance

Implementation follows the repository workflow and the Addy Osmani agent-skills
revision 2686b620fc1fed2e8f60c704839c766b8594c6b6.

Use anonymous editable design sources, a referenced mechanical dimension file,
controller code and a fixed check in an isolated ledger. Two local human
principals with different credentials represent mechanical and controls engineers.

1. Record a unit-specific incident. Preserve conflicting or unknown observations
   and require an explicit investigation baseline.
2. Share the mechanical engineer's unfinished edits and a discrepancy review
   against one requirement revision and two actual source hashes.
3. The controls engineer starts from their own Inbox item and restores the exact
   referenced state into a clean directory. Compare restored bytes to the
   published manifest and run the check there. Record the reproducible failure.
4. Save a controller correction, rerun the same check, and review the new shared
   state. The older finding remains attached to the original version. A local
   check pass does not certify physical behavior or adopt the candidate.
5. Record elapsed intervals, independent identities, evidence and scope. An
   automated acceptance on one host cannot measure an engineer's time savings.

## Local acceptance results

Two separately authenticated accounts ran the complete case through the
loopback HTTP server. The incoming report and service card disagreed on firmware.
The system held the initial start and recorded the mechanical engineer's explicit
selection of a working baseline. Unavailable on-unit settings remained unknown.

The controls account followed the Inbox mention and restored six files into
an empty directory. SHA-256 matched the manifest for every file. This included
a native FreeCAD document, editable construction source, external dimensions,
controller, fixed check and saved result. In FreeCAD 1.1.3 the reopened box had
a length of 12 mm and a volume of 288 mm³. The receiver independently downloaded
the 104-byte unit log from the reference in the restored context and verified
its complete contents. The offline context contained the original symptom,
requirement revision, review and pending physical check.

The receiver reproduced the 14 mm controller command exceeding the 12 mm travel
limit. A new shared version commanded 12 mm and passed the same static check.
Its review linked to the new files. The discrepancy could still be opened on
the old version. Physical-load coverage was unverified and the candidate was
unadopted. Ledger replay matched.

Browser checks used headless Chrome and the actual local server. A reviewer
created a field observation, selected the investigation basis, opened work and
submitted a finding. Another account opened its Inbox item, checked the cited
requirement and artifacts, and retrieved the continue command for that version.

The [runnable case](../examples/incident-handoff/README.md) generates private
credentials and a separate `results.json` with hashes and elapsed intervals.
The evidence covers a synthetic field incident, a single CAD fixture and a
static controller test. End-user time savings and physical performance remain
unmeasured.
