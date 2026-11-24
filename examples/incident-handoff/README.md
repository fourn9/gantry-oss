# Reproduce a field handoff

Run from the repository root with Gantry's supported Python 3.11+ environment.
Choose a new directory for an isolated ledger, private local tokens and the two
engineers' restored workspaces.

```sh
PYTHONPATH=. python examples/incident-handoff/acceptance.py --output /tmp/rail-handoff
```

The example starts a loopback HTTP server. A synthetic incident for unit
`bench-carriage-07` has conflicting firmware reports and missing settings.
The mechanical engineer selects a working baseline and shares an unfinished
travel-envelope change. Their requirement review cites actual design, control
and check file hashes. The recipient follows a mention into that version,
restores the files to a new directory and reads the original symptom and
requirement review in the local context file. With their own credentials they
retrieve the attached unit log separately and verify its bytes. They then
rerun the bundled check. A 14 mm
command exceeds the revised 12 mm travel limit. The controls engineer changes
the command, reruns the check and sends back a review on the new shared state.
The load test stays open.

The two roles use distinct credentials and one local machine. The bundled check
exercises the controller function and reads the design's declared dimensions.
For a native editable solid, add `--freecad-python /path/to/freecad/python` and,
if necessary, `--freecad-library /path/to/freecad/lib`. This also builds a
parametric FreeCAD document, saves its bytes in the shared state, reopens it
in the second workspace, and checks the box length and volume.

`results.json` gives each work, state and review ID, restored file hashes,
outcomes and elapsed intervals since case acceptance. The private output also
contains credentials. Use the report alone when sharing results. Timings
describe this scripted local workflow. Actual operator effort and physical
load performance require separate measurements.
