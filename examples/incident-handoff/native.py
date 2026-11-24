"""Optional native build and reopen check using an installed FreeCAD interpreter."""
import json
from pathlib import Path
import runpy
import sys


def main(library_path, operation, folder):
    if library_path:
        sys.path.insert(0, library_path)
    import FreeCAD

    # The driver only calls this module with its freshly imported fixture.
    folder = Path(folder)
    native = folder / "mechanical/envelope.FCStd"
    if operation == "build":
        recipe = runpy.run_path(str(folder / "mechanical/rail.py"))
        document, _ = recipe["build"]()
        document.saveAs(str(native))
    elif operation == "open":
        document = FreeCAD.openDocument(str(native))
    else:
        raise ValueError(operation)
    solid = document.getObject("TravelEnvelope")
    result = {"engine": "FreeCAD " + ".".join(FreeCAD.Version()[:3]),
              "type": solid.TypeId, "length_mm": solid.Length.Value, "volume_mm3": solid.Shape.Volume}
    FreeCAD.closeDocument(document.Name)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main(*sys.argv[1:])
