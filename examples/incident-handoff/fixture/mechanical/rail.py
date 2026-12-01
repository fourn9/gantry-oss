"""Editable FreeCAD construction for a rectangular linear travel envelope (mm)."""
import json
from pathlib import Path


def dimensions():
    return json.loads(Path(__file__).with_name("dimensions.json").read_text())


def build():
    import FreeCAD
    import Part

    spec = dimensions()
    doc = FreeCAD.newDocument("Rail")
    travel = doc.addObject("Part::Box", "TravelEnvelope")
    travel.Length = spec["travel_mm"]
    travel.Width = spec["width_mm"]
    travel.Height = spec["height_mm"]
    doc.recompute()
    return doc, travel
