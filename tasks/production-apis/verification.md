# Local acceptance evidence

2026-12-22. Production runtime through `61433c9`, HTTP scenario through `22b3888`, offline contract export through `6ac1c8d`. The package version is unchanged. This work has no release or deployment step.

| Check | Local outcome |
| --- | --- |
| Production cases | 39 Python tests passed, including the offline export test. The 100-serial test sends 302 observations and retries three failures twice each. It finds the first confirmed case, compares the 100th serial with the 99th, excludes the repaired unit from the stale-configuration list and checks replay. |
| Full Python suite | 2,056 discovered at start, 2,053 passed in the main environment with CAD enabled. Two optional NumPy checks and one optional ONNX check passed in a separate existing Python environment. The export test was added after full discovery and ran separately in the production suite. |
| JavaScript | 110 Studio and client tests and 32 website tests passed. |
| Wheel | Built locally. Matched the 213 packaged Gantry files to the checkout. Ran the example and original development workflow with the installed package and isolated imports. |
| HTTP and MCP | Local HTTP and gateway tests, independent member grants, credential restrictions, exact operation lists, stale writes, event retries and cursor recovery passed. Ran separate CLI processes for both stdio MCP profiles. A scoped application imported data and the engineering agent could read its delegated session. Neither profile could change inspection policy. |
| Studio | Local Chrome loaded the packaged Studio URL and token file. Exercised unit lookup, a failure, comparison, preview, prior finding selection, original evidence, requests, history and process counts. Automated accessibility and horizontal overflow checks on the selected panels and dialogs passed across 17 states including widths down to 320 CSS pixels. |
| Runtime metadata | `gantry.security_check` passed its dated package baseline in the isolated environment. `pip check` reported no dependency conflicts. This covers neither a comprehensive security audit nor factory qualification. |

## Scope

The [example](../../examples/production_loop.py) registers three synthetic engineering exports and real ledger records. A fixed local program fails on the wrong profile table and passes on the correction. A human action is simulated to report a fictitious rollout against that exact evaluation. The three subsequent synthetic serials include a recurrence and a missing result. A separate [Crew test](../../tests/test_production_crew.py) uses the actual BotWorker and a scripted inference callback. No live model, native CAD session, plant integration, hardware operation, shipment, or formal adoption is involved. Real-world diagnostic accuracy and time savings are unmeasured.

## Reproduce

Use a private test environment and the [setup guide](../../docs/PRODUCTION_APIS.md). The tests bind to loopback. Set `GANTRY_CAD_PYTHON` to the installed CAD-enabled interpreter for the optional geometry test.

```sh
python -m unittest discover -s tests -p 'test_production*.py'
python -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_*.mjs
node --test website/tests/*.mjs
python -I examples/production_loop.py
```

Review the station mapping, procedure, mandatory inspections, test equipment, evidence provenance and operator authority with the customer before any live use.
