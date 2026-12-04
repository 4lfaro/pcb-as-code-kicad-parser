#!/usr/bin/env python3
"""
Plantilla base reproducible para el motor PCB-as-Code (KiCad 10 + SKiDL + pcbnew).

Este ejemplo genérico demuestra cómo definir un circuito regulador lineal LDO de 3.3V
(AMS1117-3.3) en Python, validarlo con ERC(), ejecutar el parser de netlist + autorouter A*
multicapa, rellenar planos GND, correr DRC oficial con `kicad-cli` y generar todos los
archivos de manufactura (Gerbers, Excellon Drill, Pick & Place, STEP 3D, SVG y esquemático).

Uso:
    .venv/bin/python3 examples/minimal_ldo_example.py
    .venv/bin/python3 examples/minimal_ldo_example.py mi_proyecto_ldo
"""

import json
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("KICAD10_SYMBOL_DIR", "/usr/share/kicad/symbols")
os.environ.setdefault("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")
os.environ.setdefault("KICAD10_3DMODEL_DIR", "/usr/share/kicad/3dmodels")

from skidl import ERC, KICAD10, Net, POWER, Part, generate_netlist, set_default_tool
from pcb_autoroute import generate_and_route_pcb, get_project_paths, relocate_skidl_artifacts


def build_minimal_ldo_circuit(project_name: str = "minimal_ldo_example") -> Path:
    """Define el circuito en SKiDL, ejecuta ERC() y exporta la netlist KiCad."""
    set_default_tool(KICAD10)
    paths = get_project_paths(project_name=project_name)

    j_in = Part(
        "Connector_Generic", "Conn_01x02",
        ref="J1", tag="J1", value="VIN_5V",
        footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
    )
    j_out = Part(
        "Connector_Generic", "Conn_01x02",
        ref="J2", tag="J2", value="VOUT_3V3",
        footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
    )
    u1 = Part(
        "Regulator_Linear", "AMS1117-3.3",
        ref="U1", tag="U1", value="AMS1117-3.3",
        footprint="Package_TO_SOT_SMD:SOT-223-3_TabPin2",
    )
    c1 = Part("Device", "C", ref="C1", tag="C1", value="10uF", footprint="Capacitor_SMD:C_0805_2012Metric")
    c3 = Part("Device", "C", ref="C3", tag="C3", value="100nF", footprint="Capacitor_SMD:C_0805_2012Metric")
    c2 = Part("Device", "C", ref="C2", tag="C2", value="22uF", footprint="Capacitor_SMD:C_0805_2012Metric")
    c4 = Part("Device", "C", ref="C4", tag="C4", value="100nF", footprint="Capacitor_SMD:C_0805_2012Metric")
    r1 = Part("Device", "R", ref="R1", tag="R1", value="1k", footprint="Resistor_SMD:R_0805_2012Metric")
    d1 = Part("Device", "LED", ref="D1", tag="D1", value="PWR_LED", footprint="LED_SMD:LED_0805_2012Metric")

    for idx in range(1, 5):
        Part(
            "Mechanical", "MountingHole",
            ref=f"H{idx}", tag=f"H{idx}", value="M2",
            footprint="MountingHole:MountingHole_2.2mm_M2",
        )

    vin = Net("VIN")
    v3v3 = Net("+3V3")
    gnd = Net("GND")
    led_a = Net("LED_A")

    vin.drive = POWER
    gnd.drive = POWER

    vin += j_in[1], c1[1], c3[1], u1["VI"]
    v3v3 += u1["VO"], c2[1], c4[1], r1[1], j_out[1]
    led_a += r1[2], d1["A"]
    gnd += j_in[2], c1[2], c3[2], u1["GND"], c2[2], c4[2], d1["K"], j_out[2]

    ERC()
    netlist_file = paths["netlist"]
    generate_netlist(file_=str(netlist_file))
    relocate_skidl_artifacts(PROJECT_ROOT, paths["logs_dir"])
    return netlist_file


if __name__ == "__main__":
    proj_name = sys.argv[1] if len(sys.argv) > 1 else "minimal_ldo_example"
    netlist_path = build_minimal_ldo_circuit(project_name=proj_name)
    print(f"[1/2] Netlist validada por ERC() -> {netlist_path}")

    outputs = generate_and_route_pcb(project_name=proj_name, netlist_path=str(netlist_path))
    drc = json.loads(Path(outputs["drc_json"]).read_text(encoding="utf-8"))
    print(f"[2/2] PCB generada y enrutada   -> {outputs['pcb']}")
    print(f"      Violaciones DRC           -> {len(drc.get('violations', []))}")
    print(f"      Pistas sin conectar       -> {len(drc.get('unconnected_items', []))}")
