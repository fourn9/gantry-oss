"""A local, two-principal handoff from a unit incident to a version-bound review."""
import argparse
import base64
from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from gantry.adapters import restore_files
from gantry.client import Client
from gantry.cloud import provision, make_request
from gantry.continuity_adapter import restore_development_state
from gantry.learning_evaluation_setup import LocalClient
from gantry.model import Fault
from gantry.server import CloudServer
from gantry.service import Service
from gantry.workspace import Workspace, continue_workspace, import_workspace


FIXTURE = Path(__file__).resolve().with_name("fixture")
PATHS = ["mechanical/", "control/", "checks/"]
INPUTS = ["mechanical/rail.py", "mechanical/dimensions.json", "control/target.py", "checks/reproduce.py"]
RESULT = "checks/result.json"
UNIT = "bench-carriage-07"
OCCURRED = "2026-01-19T10:00:00Z"
LOG_PATH = "carriage-stop.log"
FIELD_LOG = b"2026-01-19T10:00:00Z unit=bench-carriage-07 hardware=rail-A firmware=fw2 drive=travel_stop target_mm=14\n"
SYMPTOM = "Drive reached the mechanical stop before the commanded position. Settings absent from this unit log."


def manifest(root, paths):
    return {path: hashlib.sha256((root / path).read_bytes()).hexdigest() for path in paths}


@contextmanager
def clients(output, workspace, http):
    if not http:
        service = Service(workspace["directory"])
        yield lambda token: LocalClient(service, token)
        return
    server = CloudServer(("127.0.0.1", 0), output / "cloud")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/w/team"
        yield lambda token: Client(url, token)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def adopt_definition(client, change):
    p = client.call("propose", {"title": "Register " + change["id"], "changes": [change]})
    args = {"proposal_id": p["id"], "version": p["version"]}
    client.call("submit", args)
    client.call("endorse", {**args, "reason": "Definition reviewed"})
    client.call("review_adoption", {**args, "verdict": "approve", "reason": "Baseline definition"})
    client.call("commit", args)
    return p["changes"][0]["revision_id"]


def ingest_case(client, project):
    adopt_definition(client, {"id": UNIT, "type": "unit", "zone": "root",
                             "expected_revision": None, "data": {"serial": "07", "project_id": project}})
    bench_config = client.call("record", {"type": "configuration", "data": {"slots": {"firmware": "fw1"}}})
    client.call("record", {"type": "configuration_observation", "data": {"unit": UNIT, "source": "service card",
                "occurred_at": OCCURRED, "configuration": bench_config["revision_id"]}})
    integration = client.call("configure_integration", {"project_id": project, "name": "Bench monitor",
                              "provider": "monitoring", "enabled": True})
    upload = client.call("upload_project_files", {"project_id": project, "summary": "Original bench carriage export",
                         "category": "logs", "files": {LOG_PATH: base64.b64encode(FIELD_LOG).decode("ascii")}})
    incoming = client.call("ingest_signal", {"integration_id": integration["id"], "source_event_id": "carriage-stop-01",
                           "unit": UNIT, "title": "Controller requests travel beyond mechanical stop",
                           "body": SYMPTOM, "occurred_at": OCCURRED, "artifact_revisions": [upload["snapshot"]],
                           "observed_configuration": {"hardware": "rail-A", "firmware": "fw2"}})
    return client.call("get_signal", {"signal_id": incoming["id"]})


def run_check(folder):
    # This example executes only the bundled, fixed check and imported source files.
    # All restored files are verified against the published manifest by the caller.
    process = subprocess.run([sys.executable, "-I", "-B", str(folder / "checks/reproduce.py")],
                             cwd=folder, capture_output=True, text=True, timeout=10)
    result = json.loads(process.stdout)
    assert (result["status"], process.returncode) in {("pass", 0), ("fail", 1)}, process.stderr
    return result


def capture_check(workspace, context, ref, check, note):
    folder = workspace.root
    (folder / RESULT).write_text(json.dumps(check, sort_keys=True) + "\n")
    updated = copy.deepcopy(context)
    inputs = manifest(folder, INPUTS)
    updated["environment"]["engineering"] = {"version": 1,
        "components": [{"id": "rail", "assembly": "bench", "role": "travel limit", "inputs": inputs}],
        "checks": [{"id": "command-limit", "scope": "motion",
                    "components": ["rail"], "required": True, "status": check["status"], "inputs": inputs,
                    "evidence": manifest(folder, [RESULT]), "requirement_refs": [ref]}]}
    workspace.sync(note, "Fixed command-limit check executed on saved inputs",
                   unfinished=["Physical load verification remains open"], context=updated)
    return workspace.share(note)["state_id"]


def review(client, work_id, state_id, ref, disposition, finding, mention):
    args = {"work_id": work_id, "state_id": state_id}
    state = client.call("studio_work", args)
    bindings = state["selected"]["manifest"]
    sources = [{"role": role, "path": path, "hash": bindings[path]["hash"]} for role, path in
               [("design", INPUTS[1]), ("control", INPUTS[2]), ("test", RESULT)]]
    return client.call("studio_record_requirement_review", {**args, **ref, "disposition": disposition,
                       "finding": finding, "sources": sources, "mentions": [mention]})


def native_check(interpreter, library, operation, folder):
    command = [interpreter, "-I", "-B", str(FIXTURE.parent / "native.py"), library or "", operation, str(folder)]
    proc = subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE, timeout=60)
    # FreeCAD also prints its document and file-loading progress to stdout.
    record = next(json.loads(line) for line in proc.stdout.splitlines() if line.startswith('{"engine":'))
    assert record["type"] == "Part::Box" and abs(record["volume_mm3"] - 288) < 1e-7
    assert record["length_mm"] == 12
    return record


def run(output, http=True, freecad_python=None, freecad_library=None):
    output = Path(output).resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    provisioned = provision(output / "cloud", "team", "mechanical")
    source = output / "import"
    shutil.copytree(FIXTURE, source, ignore=shutil.ignore_patterns("__pycache__"))
    with clients(output, provisioned, http) as connect:
        mechanical = connect(Path(provisioned["token_file"]).read_text().strip())
        requirement = "travel-limit"
        revision = adopt_definition(mechanical, {"id": requirement, "type": "requirement", "zone": "root",
            "expected_revision": None, "data": {"description": "Command stays within the usable travel under load",
            "verification_checks": ["command-limit", "physical-load"]}})
        ref = {"requirement_id": requirement, "revision_id": revision}
        context = {"requirements": ["Command stays within usable travel"], "requirement_refs": [ref],
            "constraints": ["Bench files only"], "decisions": [], "open_questions": ["Physical load test outstanding"],
            "environment": {"cad": "FreeCAD parametric design source", "check": "Python standard library",
                            "incident": "Baseline import note from the customer"}}
        project = import_workspace(mechanical, source, {"name": "Bench carriage", "description": "Synthetic incident case",
            "paths": PATHS, "hierarchy": [{"id": "rail", "title": "Travel rail", "kind": "assembly",
            "paths": PATHS, "editable": True}], "context": context, "title": "Import carriage", "purpose": "Set baseline",
            "write_scope": PATHS, "dependencies": [], "actors": [], "missing": ["Physical telemetry"]}, True)
        signal = ingest_case(mechanical, project["project_id"])
        incident = signal["incident"]
        fields = incident["fields"]
        assert fields["hardware"]["value"] == "rail-A" and fields["firmware"]["status"] == "conflict"
        assert fields["configuration"]["status"] == "unknown" and incident["observed_state_id"] is None
        case = {"project_id": project["project_id"], "title": "Reproduce travel discrepancy",
                "goal": "Reproduce the reported stop", "signal_id": signal["id"],
                "source_revision": signal["revision_id"], "incident_basis": incident["basis_id"]}
        try:
            mechanical.call("create_product_session", case)
        except Fault as error:
            assert error.code == "baseline_missing"
            no_observed_baseline = error.code
        else:
            raise AssertionError("Ambiguous unit evidence silently selected a baseline")
        accepted = mechanical.call("create_product_session", {**case, "state_id": project["state_id"]})
        assert accepted["link"]["basis_kind"] == "working_reference"
        clocks = {"accepted": time.perf_counter()}
        sid = accepted["session"]["id"]
        req_path = output / "join.json"
        token_path = output / "controls.token"
        request = make_request("controls", provisioned["ledger_id"], "contributor", ["root"], token_path, req_path)
        session = mechanical.call("development_state", {"session_id": sid})["session"]
        mechanical.call("grant_workspace_member", {"request": json.loads(req_path.read_text()),
            "fingerprint": request["fingerprint"], "sessions": [{"session_id": sid, "version": session["version"]}],
            "reason": "Controls engineer reproduces handed-off evidence"})
        controls = connect(token_path.read_text().strip())
        principals = [client.call("identity")["id"] for client in (mechanical, controls)]
        assert principals == ["mechanical", "controls"]
        state = accepted["state"]
        first = mechanical.call("begin_change", {"state_id": state["id"], "title": "Shorten travel envelope",
            "purpose": "Evaluate shorter rail", "write_scope": PATHS, "dependencies": [], "assignee": "mechanical"})
        restored = restore_development_state(mechanical, state["id"], output / "mechanical", "inspect-baseline")
        local = Workspace(mechanical, restored["workspace"])
        local.bind(first["id"])
        limit = local.root / INPUTS[1]
        dimensions = json.loads(limit.read_text())
        dimensions["travel_mm"] = 12
        limit.write_text(json.dumps(dimensions) + "\n")
        native = native_check(freecad_python, freecad_library, "build", local.root) if freecad_python else None
        failure = run_check(local.root)
        assert failure == {"status": "fail", "check": "command-limit", "target_mm": 14, "travel_mm": 12}
        shared = capture_check(local, state["context"], ref, failure, "Share shortened envelope and failing check")
        discrepancy = review(mechanical, first["id"], shared, ref, "discrepancy",
                             "Target 14 mm exceeds the shortened 12 mm travel envelope.", "controls")
        clocks["handoff"] = time.perf_counter()
        item, = controls.call("studio_inbox")["items"]
        assert item["message_id"] == discrepancy["message"]["id"]
        assert item["anchor"] == {"kind": "requirement", **ref}
        assert (item["state_id"], item["work_id"]) == (shared, first["id"])
        continued = continue_workspace(controls, item["work_id"], item["state_id"], output / "controls",
            "Correct the target", write_scope=["control/", "checks/"], dependencies=INPUTS[:2])
        destination = Path(continued["workspace"])
        snapshot = json.loads(Path(continued["context"]).read_text())
        assert snapshot["state"]["id"] == item["state_id"]
        published = controls.call("get_development_state", {"state_id": item["state_id"]})
        assert snapshot["manifest"] == published["manifest"]
        published_hashes = {p: data["hash"] for p, data in published["manifest"].items()}
        assert set(published_hashes) == set(INPUTS + [RESULT] + (["mechanical/envelope.FCStd"] if native else []))
        assert manifest(destination, published_hashes) == published_hashes
        assert (destination / RESULT).read_text() == json.dumps(failure, sort_keys=True) + "\n"
        assert snapshot["state"]["unfinished"] == ["Physical load verification remains open"]
        assert snapshot["state"]["incident"] == accepted["link"]["incident"]
        assert snapshot["state"]["context"]["environment"]["incident"] == "Baseline import note from the customer"
        disk_review, = snapshot["requirement_reviews"]
        assert disk_review == discrepancy["review"]
        assert {key: disk_review[key] for key in ref} == ref
        assert all(published_hashes[source["path"]] == source["hash"] for source in disk_review["sources"])
        report = snapshot["incident_report"]
        assert report["body"] == SYMPTOM and report["revision_id"] == signal["revision_id"] and not report["body_truncated"]
        field_log_revision, = snapshot["state"]["incident"]["artifact_revisions"]
        assert report["artifact_revisions"] == [field_log_revision]
        evidence_dir = output / "controls-evidence"
        restore_files(controls, field_log_revision, evidence_dir)
        saved_log = (evidence_dir / LOG_PATH).read_bytes()
        assert saved_log == FIELD_LOG and hashlib.sha256(saved_log).digest() == hashlib.sha256(FIELD_LOG).digest()
        original_coverage, = snapshot["requirement_coverage"]["items"]
        assert original_coverage["status"] == "unmet"
        clocks["restored"] = time.perf_counter()
        if native:
            assert native_check(freecad_python, freecad_library, "open", destination) == native
        reproduced = run_check(destination)
        assert reproduced == failure
        clocks["reproduced"] = time.perf_counter()
        (destination / INPUTS[2]).write_text("def command_mm():\n    return 12\n")
        corrected = run_check(destination)
        assert corrected == {**failure, "status": "pass", "target_mm": 12}
        fixed = capture_check(Workspace(controls, destination), snapshot["state"]["context"], ref, corrected,
                              "Share corrected target and fixed-check result")
        target = {"work_id": continued["work_id"], "state_id": fixed}
        assert controls.call("studio_work", target)["requirement_reviews"] == []
        reviewed = review(controls, continued["work_id"], fixed, ref, "reviewed",
                          "Static command and editable geometry dimensions agree. Physical load test pending.", "mechanical")
        original = mechanical.call("studio_work", {"work_id": first["id"], "state_id": shared})
        assert [r["id"] for r in original["requirement_reviews"]] == [discrepancy["review"]["id"]]
        current = mechanical.call("studio_work", target)
        assert [r["id"] for r in current["requirement_reviews"]] == [reviewed["review"]["id"]]
        followup, = mechanical.call("studio_inbox")["items"]
        assert followup["state_id"] == fixed and followup["message_id"] == reviewed["message"]["id"]
        coverage, = current["selected"]["requirement_coverage"]["items"]
        gaps = {c["check_id"]: c["status"] for c in coverage["checks"]}
        assert gaps == {"command-limit": "pass", "physical-load": "unverified"}
        assert current["selected"]["status"]["adoption"] == "unadopted"
        assert mechanical.call("replay")["matched"]
        clocks["reviewed"] = time.perf_counter()
        elapsed = {name: round(clocks[name] - clocks["accepted"], 4) for name in clocks}
        report = {"transport": "local HTTP" if http else "authenticated local service", "principals": principals,
            "signal_revision": signal["revision_id"], "unit": UNIT, "incident_basis": incident["basis_id"],
            "session_id": sid, "baseline_required_error": no_observed_baseline, "basis_kind": accepted["link"]["basis_kind"],
            "disputed_firmware": sorted({ev["value"] for ev in fields["firmware"]["evidence"]}),
            "configuration_status": fields["configuration"]["status"], "requirement": ref,
            "native_geometry": native, "first": {"work_id": first["id"], "state_id": shared, "review_id": discrepancy["review"]["id"]},
            "restored_context": {"incident_basis": snapshot["state"]["incident"]["basis_id"],
                                 "review_id": disk_review["id"], "requirement": ref},
            "unit_log": {"artifact_revision": field_log_revision, "sha256": hashlib.sha256(saved_log).hexdigest(),
                         "bytes": len(saved_log), "path": LOG_PATH},
            "restored_hashes": published_hashes, "reproduced": reproduced, "corrected": corrected,
            "second": {**target, "review_id": reviewed["review"]["id"]}, "physical_validation": gaps["physical-load"],
            "adoption": current["selected"]["status"]["adoption"], "elapsed_since_acceptance_seconds": elapsed,
            "scope": "Scripted local participants, synthetic incident, dimensional check only"}
        (output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New private output directory")
    parser.add_argument("--freecad-python", help="Optional FreeCAD-enabled Python executable")
    parser.add_argument("--freecad-library", help="Optional directory containing the FreeCAD Python module")
    options = parser.parse_args()
    print(json.dumps(run(options.output, freecad_python=options.freecad_python,
                         freecad_library=options.freecad_library), indent=2))
