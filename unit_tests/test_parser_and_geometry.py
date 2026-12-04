#!/usr/bin/env python3
"""
Pruebas unitarias ligeras del parser de netlist, utilidades geométricas y generadores VRML.
Diseñadas para ejecutarse en CI sin requerir una instalación completa de KiCad/pcbnew.
"""

import py_compile
import sys
import tempfile
import types
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _ensure_pcbnew_stub() -> None:
    """Inyecta un stub mínimo de `pcbnew` solo cuando KiCad no está instalado en el entorno (ej. CI)."""
    if "pcbnew" in sys.modules:
        return
    try:
        import pcbnew  # noqa: F401
        return
    except ImportError:
        pass

    stub = types.ModuleType("pcbnew")
    stub.F_Cu = 0
    stub.B_Cu = 31
    stub.Eco1_User = 40
    stub.Edge_Cuts = 44
    stub.Cmts_User = 41
    stub.F_SilkS = 37
    stub.B_SilkS = 36
    stub.PAD_ATTRIB_NPTH = 3
    stub.ZONE_CONNECTION_FULL = 2
    stub.FromMM = lambda v: int(round(float(v) * 1_000_000))
    stub.ToMM = lambda v: float(v) / 1_000_000.0

    class _Dummy:
        pass

    for attr in ("BOARD", "VECTOR2I", "ZONE", "NETINFO_ITEM", "PAD", "PCB_VIA", "PCB_TRACK"):
        setattr(stub, attr, _Dummy)
    sys.modules["pcbnew"] = stub


_ensure_pcbnew_stub()

import pcb_autoroute as pa  # noqa: E402


SAMPLE_NETLIST = """(export (version "E")
  (components
    (comp (ref "R1")
      (value "1k")
      (footprint "Resistor_SMD:R_0805_2012Metric"))
    (comp (ref "D1")
      (value "LED")
      (footprint "LED_SMD:LED_0805_2012Metric")))
  (nets
    (net (code "1") (name "+3V3")
      (node (ref "R1") (pin "1")))
    (net (code "2") (name "LED_A")
      (node (ref "R1") (pin "2"))
      (node (ref "D1") (pin "2")))
    (net (code "3") (name "GND")
      (node (ref "D1") (pin "1")))))
"""


class TestPcbAutorouteCore(unittest.TestCase):
    def test_parse_kicad_netlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            net_file = Path(tmpdir) / "sample.net"
            net_file.write_text(SAMPLE_NETLIST, encoding="utf-8")
            components, nets = pa.parse_kicad_netlist(str(net_file))

        self.assertEqual(len(components), 2)
        self.assertEqual(components[0]["ref"], "R1")
        self.assertEqual(components[0]["value"], "1k")
        self.assertEqual(components[1]["footprint"], "LED_SMD:LED_0805_2012Metric")

        net_map = {n["name"]: n["nodes"] for n in nets}
        self.assertIn("LED_A", net_map)
        self.assertEqual(net_map["LED_A"], [("R1", "2"), ("D1", "2")])
        self.assertEqual(net_map["GND"], [("D1", "1")])

    def test_rect_from_bottom_left_mm(self) -> None:
        rect = pa.rect_from_bottom_left_mm(52.5, 19.50, 14.85, 8.50, 23.00)
        self.assertEqual(rect, pa.CARVERA_51X52_5_FCU_NO_COPPER_RECT_MM)
        self.assertEqual(rect, (19.5, 14.65, 28.0, 37.65))

    def test_router_geometry_helpers(self) -> None:
        d_seg = pa.MultiLayerAStarRouter._dist_point_to_segment(5.0, 3.0, 0.0, 0.0, 10.0, 0.0)
        self.assertAlmostEqual(d_seg, 3.0, places=5)

        d_inside = pa.MultiLayerAStarRouter._dist_point_to_rect(5.0, 5.0, 0.0, 0.0, 10.0, 10.0)
        self.assertAlmostEqual(d_inside, 0.0, places=5)

        d_outside = pa.MultiLayerAStarRouter._dist_point_to_rect(13.0, 14.0, 0.0, 0.0, 10.0, 10.0)
        self.assertAlmostEqual(d_outside, 5.0, places=5)

        simplified = pa.MultiLayerAStarRouter._simplify_collinear([(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (2.0, 3.0)])
        self.assertEqual(simplified, [(0.0, 0.0), (2.0, 0.0), (2.0, 3.0)])

    def test_vrml_generators(self) -> None:
        box = pa.vrml_box(0.0, 0.0, 1.0, 2.54, 2.54, 2.54, (0.2, 0.4, 0.6))
        self.assertIn("geometry Box { size 1.00000 1.00000 1.00000 }", box)

        cyl = pa.vrml_cyl_mesh(0.0, 0.0, 0.0, 1.27, 2.54, (0.5, 0.5, 0.5), axis="z", segments=8)
        self.assertIn("IndexedFaceSet", cyl)

    def test_get_project_paths_creates_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = pa.get_project_paths("demo_proj", output_root=tmpdir)
            self.assertTrue(paths["project_dir"].is_dir())
            self.assertTrue(paths["gerbers_dir"].is_dir())
            self.assertTrue(paths["previews_dir"].is_dir())
            self.assertTrue(paths["logs_dir"].is_dir())

    def test_python_files_compile_cleanly(self) -> None:
        for rel_path in ("pcb_autoroute.py", "pcb_diagrams.py", "examples/minimal_ldo_example.py"):
            py_compile.compile(str(PROJECT_ROOT / rel_path), doraise=True)


if __name__ == "__main__":
    unittest.main()
