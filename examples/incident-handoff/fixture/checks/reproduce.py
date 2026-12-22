"""Compare the fixed controller command to the restored design dimension."""
import json
from pathlib import Path
import runpy


root = Path(__file__).resolve().parents[1]
recipe = runpy.run_path(str(root / "mechanical/rail.py"))
controller = runpy.run_path(str(root / "control/target.py"))
limit = recipe["dimensions"]()["travel_mm"]
target = controller["command_mm"]()
result = {"check": "command-limit", "target_mm": target, "travel_mm": limit,
          "status": "pass" if 0 <= target <= limit else "fail"}
print(json.dumps(result, sort_keys=True))
raise SystemExit(0 if result["status"] == "pass" else 1)
