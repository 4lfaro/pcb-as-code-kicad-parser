#!/usr/bin/env python3
"""
Generador Automático de Esquemático Ordenado (.kicad_sch + PDF/SVG),
Diagrama Visual de Conexiones (PNG a color) y Tablas de Pinout (.md)
para proyectos PCB-as-Code en KiCad 10 + SKiDL.
"""

from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from simp_sexp import Sexp


# ---------------------------------------------------------------------------
# 1. Generación de Esquemático Nativo KiCad 10 (.kicad_sch) Limpio y Ordenado
# ---------------------------------------------------------------------------

def generate_clean_kicad_schematic(
    skidl_circuit,
    project_dir: Path,
    previews_dir: Path,
    project_name: str,
    title: str = "Esquematico Generado con PCB-as-Code",
) -> Dict[str, str]:
    """
    Genera un archivo `<project_name>.kicad_sch` y `<project_name>.kicad_pro` con
    distribución limpia en cuadrícula, sin solapamiento de textos ni etiquetas,
    y exporta `<project_name>_schematic.pdf` y `<project_name>_schematic.svg` vía kicad-cli.
    """
    from skidl.schematic_netlist import build_generic_netlist
    from schematizer.loader import load_netlist
    from schematizer.geometry import Tx
    from schematizer.ir import NCNet
    from schematizer.engine import sexp_schematic as sx
    from schematizer.engine.labels import (
        FONT,
        GRID,
        _LABEL_ANGLE,
        _OUTWARD_DEG,
        _graphic_points,
        _net_name,
        _pin_dir,
        _snap,
        _units,
    )

    sx.TARGET_TOOL = "kicad10"
    sx.PROJECT_NAME = project_name
    sx.init_power_symbol_data()

    doc = build_generic_netlist(skidl_circuit, title=title, top_name=project_name)
    ir_circuit = load_netlist(doc, tool="kicad10")

    root_uuid = sx._gen_uuid(f"clean_sch:{project_name}:root")
    uuid_path = f"/{root_uuid}"

    def uid(*names) -> str:
        return sx._gen_uuid("clean_sch:" + ":".join(str(n) for n in (project_name,) + names))

    # Orden lógico de componentes para lectura de izquierda a derecha:
    # 1. Conectores de entrada (J1) -> 2. Capacitores de entrada (C1, C3) -> 3. ICs/Reguladores (U*)
    # -> 4. Capacitores de salida (C2, C4, C*) -> 5. Resistencias/LEDs (R*, D*) -> 6. Conectores salida (J2, J*) -> 7. Mecánicos (H*)
    def part_sort_key(part) -> Tuple[int, str]:
        ref = str(part.ref)
        if ref == "J1":
            return (0, ref)
        if ref in ("C1", "C3"):
            return (1, ref)
        if ref.startswith("U"):
            return (2, ref)
        if ref.startswith("C"):
            return (3, ref)
        if ref.startswith("R"):
            return (4, ref)
        if ref.startswith("D"):
            return (5, ref)
        if ref.startswith("J"):
            return (6, ref)
        if ref.startswith("H"):
            return (7, ref)
        return (8, ref)

    sorted_parts = sorted(ir_circuit.parts, key=part_sort_key)

    # Separar componentes eléctricos principales de agujeros mecánicos (sin pines)
    elec_units = []
    mech_units = []
    for part in sorted_parts:
        for unit_obj, unit_num, pins in _units(part):
            if len(pins) == 0 or str(part.ref).startswith("H"):
                mech_units.append((part, unit_obj, unit_num, pins))
            else:
                elec_units.append((part, unit_obj, unit_num, pins))

    # Seleccionar tamaño de hoja automáticamente según cantidad de unidades eléctricas
    if len(elec_units) <= 15:
        paper_size = "A4"
        cols_per_row = 5
        col_spacing = 43.18  # 34 pasos de 1.27 mm
        row_spacing = 50.80  # 40 pasos de 1.27 mm
        start_x = 45.72
        start_y = 66.04
    else:
        paper_size = "A1"
        cols_per_row = 9
        col_spacing = 78.74  # 62 pasos de 1.27 mm
        row_spacing = 66.04  # 52 pasos de 1.27 mm (espacio amplio incluso para conectores 1x15)
        start_x = 60.96
        start_y = 76.20

    lib_symbols = {}
    elements = []
    pwr_count = 0
    stub_len = 5.08  # 4 pasos de rejilla para dar amplio margen a etiquetas y símbolos de potencia

    def place_and_emit(part, unit_obj, unit_num, pins, cx: float, cy: float):
        nonlocal pwr_count
        X, Y = _snap(cx), _snap(cy)
        lib_id = f"{part.lib.filename}:{part.name}"
        lib_symbols.setdefault(lib_id, part)

        unit_obj.tx = Tx(dx=X, dy=Y)
        sym_sexp = sx.part_to_sexp(unit_obj, uuid_path, Tx())

        # Calcular caja gráfica del cuerpo del símbolo para ubicar Reference y Value sin colisiones
        cmds = list(part.draw_cmds.get(unit_num, [])) + list(part.draw_cmds.get(0, []))
        gpts = _graphic_points(cmds)
        if not gpts:
            gpts = [(-1.27, -1.27), (1.27, 1.27)]
        xs = [p[0] for p in gpts]
        ys = [p[1] for p in gpts]
        bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)

        # Detectar direcciones en que salen pines: (0, -1)=Arriba, (0, 1)=Abajo, (-1, 0)=Izq, (1, 0)=Der
        pin_dirs = {_pin_dir(p) for p in pins}
        has_top_or_bottom_pin = (0, -1) in pin_dirs or (0, 1) in pin_dirs
        has_right_pin = (1, 0) in pin_dirs

        # Ajustar posición de propiedades Reference y Value dentro de sym_sexp
        if has_top_or_bottom_pin and not has_right_pin:
            # Símbolos verticales (C, R, Q, MOSFET) o con pin inferior sin pin derecho: colocar texto a la derecha del cuerpo
            ref_x = _snap(X + bx1 + 2.54)
            ref_y = _snap(Y - 1.27)
            val_x = _snap(X + bx1 + 2.54)
            val_y = _snap(Y + 1.27)
            just = "left"
        else:
            # Símbolos con pines laterales (U1, D1, J1, J2) o mecánicos (H1..H4): colocar ambos arriba del cuerpo
            top_edge_sheet_y = Y - by1
            ref_x = _snap(X)
            ref_y = _snap(top_edge_sheet_y - 4.445)
            val_x = _snap(X)
            val_y = _snap(top_edge_sheet_y - 1.905)
            just = "left"

        for sub in sym_sexp:
            if isinstance(sub, list) and len(sub) >= 4 and sub[0] == "property":
                prop_name = sub[1]
                if prop_name == "Reference":
                    sub[3] = ["at", ref_x, ref_y, 0]
                    sub[4] = ["effects", ["font", ["size", FONT, FONT]], ["justify", just]]
                elif prop_name == "Value":
                    sub[3] = ["at", val_x, val_y, 0]
                    sub[4] = ["effects", ["font", ["size", FONT, FONT]], ["justify", just]]

        elements.append(sym_sexp)

        # Emitir cables (stubs), símbolos de potencia (+3V3, GND) y etiquetas de red
        # Evitar duplicar cables/etiquetas en pines apilados en la misma coordenada (ej. pines D1 7/8 o D2 5/6 en SOIC-8 MOSFET)
        ref = part.ref
        emitted_coords = set()
        for pin in pins:
            px, py = _snap(X + pin.x), _snap(Y - pin.y)
            dx, dy = _pin_dir(pin)
            coord_sig = (px, py, dx, dy)
            if coord_sig in emitted_coords:
                continue
            emitted_coords.add(coord_sig)

            key = (ref, unit_num, pin.num)
            net = pin.net
            if net is None:
                continue
            if isinstance(net, NCNet):
                elements.append(
                    Sexp(["no_connect", ["at", px, py], ["uuid", uid("nc", *key)]])
                )
                continue

            name = net.name
            # Si es un pin horizontal que va a GND, usar un stub horizontal más corto para no cruzar el pin superior
            curr_stub = 2.54 if (dx != 0 and name == "GND") else stub_len
            ex, ey = _snap(px + curr_stub * dx), _snap(py + curr_stub * dy)
            elements.append(
                Sexp(
                    [
                        "wire",
                        ["pts", ["xy", px, py], ["xy", ex, ey]],
                        ["stroke", ["width", 0], ["type", "default"]],
                        ["uuid", uid("wire", *key)],
                    ]
                )
            )
            if name in sx.pwr_symbol_names:
                pwr_count += 1
                is_gnd = "GND" in name.upper() or "VSS" in name.upper()
                if dx != 0 and dy == 0:
                    # En pines horizontales, doblar 2.54 mm hacia abajo para GND o hacia arriba para rieles positivos (+3V3)
                    turn_dy = 2.54 if is_gnd else -2.54
                    tx_end, ty_end = ex, _snap(ey + turn_dy)
                    elements.append(
                        Sexp(
                            [
                                "wire",
                                ["pts", ["xy", ex, ey], ["xy", tx_end, ty_end]],
                                ["stroke", ["width", 0], ["type", "default"]],
                                ["uuid", uid("wire_turn", *key)],
                            ]
                        )
                    )
                    ex, ey = tx_end, ty_end
                    angle = 0
                else:
                    angle = (_OUTWARD_DEG[(dx, dy)] - sx._power_symbol_pin_angle(name)) % 360

                pwr_inst = sx.power_symbol_instance_sexp(
                    name,
                    ex,
                    ey,
                    angle,
                    f"#PWR{pwr_count:03d}",
                    uuid_path,
                    uuid_seed=f"clean_sch:{project_name}:" + ":".join(map(str, key)),
                )
                # Ubicar el texto del símbolo de potencia debajo del triángulo para GND y arriba de la flecha para +3V3
                val_offset_y = 5.08 if is_gnd else -4.445
                for sub in pwr_inst:
                    if isinstance(sub, list) and len(sub) >= 4 and sub[0] == "property" and sub[1] == "Value":
                        sub[3] = ["at", ex, _snap(ey + val_offset_y), 0]
                elements.append(pwr_inst)
            else:
                angle = _LABEL_ANGLE[(dx, dy)]
                justify = "left" if angle in (0, 90) else "right"
                elements.append(
                    Sexp(
                        [
                            "label",
                            name,
                            ["at", ex, ey, angle],
                            ["fields_autoplaced", "yes"],
                            [
                                "effects",
                                ["font", ["size", FONT, FONT]],
                                ["justify", justify, "bottom"],
                            ],
                            ["uuid", uid("label", *key)],
                        ]
                    )
                )

        unit_obj.tx = Tx()

    # Colocar componentes eléctricos
    for idx, (part, unit_obj, unit_num, pins) in enumerate(elec_units):
        col = idx % cols_per_row
        row = idx // cols_per_row
        cx = start_x + col * col_spacing
        cy = start_y + row * row_spacing
        place_and_emit(part, unit_obj, unit_num, pins, cx, cy)

    # Colocar componentes mecánicos (H1..H4) en una fila inferior discreta
    mech_y = start_y + ((len(elec_units) - 1) // cols_per_row + 1) * row_spacing - 10.16
    for idx, (part, unit_obj, unit_num, pins) in enumerate(mech_units):
        cx = start_x + idx * 17.78
        place_and_emit(part, unit_obj, unit_num, pins, cx, mech_y)

    # Construir documento S-expression .kicad_sch
    schematic = Sexp(
        [
            "kicad_sch",
            ["version", sx.file_version("kicad10")],
            ["generator", "pcb_as_code_clean_sch"],
            ["generator_version", "1.0"],
            ["uuid", root_uuid],
            ["paper", paper_size],
        ]
    )
    schematic.append(Sexp(sx.create_title_block_sexp(title)))

    lib_sexp = Sexp(["lib_symbols"])
    for lib_id in sorted(lib_symbols):
        lib_sexp.append(Sexp(sx.part_to_lib_symbol_definition(lib_symbols[lib_id])))
    for pwr_lib_id in sorted(sx._power_lib_ids_in_elements(elements)):
        if pwr_lib_id not in lib_symbols:
            pwr = sx._extract_power_lib_symbol(pwr_lib_id.split(":", 1)[1])
            if pwr:
                lib_sexp.append(pwr)
    schematic.append(lib_sexp)

    for elem in elements:
        schematic.append(elem)

    schematic.append(Sexp(["sheet_instances", ["path", "/", ["page", "1"]]]))
    schematic.append(Sexp(["embedded_fonts", "no"]))

    sch_path = project_dir / f"{project_name}.kicad_sch"
    sx._write_sexp_schematic(schematic, str(sch_path))

    # Crear archivo de proyecto KiCad (.kicad_pro) para abrir esquemático + PCB juntos
    pro_path = project_dir / f"{project_name}.kicad_pro"
    pro_data = {
        "board": {"design_settings": {"defaults": {"board_outline_line_width": 0.15}}},
        "meta": {"filename": f"{project_name}.kicad_pro", "version": 1},
        "schematic": {"drawing": {"default_line_thickness": 6.0}},
        "sheets": [[root_uuid, ""]],
    }
    pro_path.write_text(json.dumps(pro_data, indent=2), encoding="utf-8")

    # Exportar Esquemático a PDF y SVG mediante kicad-cli
    sch_pdf = previews_dir / f"{project_name}_schematic.pdf"
    sch_svg = previews_dir / f"{project_name}_schematic.svg"

    subprocess.run(
        [
            "kicad-cli",
            "sch",
            "export",
            "pdf",
            "--output",
            str(sch_pdf),
            str(sch_path),
        ],
        check=True,
    )

    subprocess.run(
        [
            "kicad-cli",
            "sch",
            "export",
            "svg",
            "--output",
            str(previews_dir),
            str(sch_path),
        ],
        check=True,
    )
    # kicad-cli sch export svg nombra el archivo <project_name>.svg; renombrarlo a <project_name>_schematic.svg
    raw_svg = previews_dir / f"{project_name}.svg"
    if raw_svg.exists() and raw_svg != sch_svg:
        raw_svg.replace(sch_svg)

    return {
        "kicad_pro": str(pro_path),
        "kicad_sch": str(sch_path),
        "schematic_pdf": str(sch_pdf),
        "schematic_svg": str(sch_svg),
    }


# ---------------------------------------------------------------------------
# 2. Diagrama Visual de Conexiones y Buses a Color + Guía Markdown de Pinout
# ---------------------------------------------------------------------------

def generate_connection_diagram_and_docs(
    components: List[dict],
    nets: List[dict],
    project_dir: Path,
    previews_dir: Path,
    project_name: str,
    title: str = "Diagrama de Conexiones y Pinout",
) -> Dict[str, str]:
    """
    Genera a partir de los datos de la netlist:
      1. `previews/<project_name>_connections.png`: Diagrama visual de bloques y buses a color (300 DPI).
      2. `<project_name>_connections.md`: Documento con tablas ordenadas por Red y por Componente/Pin.
    """
    # Mapear (ref, pin) -> net_name
    pin_to_net: Dict[Tuple[str, str], str] = {}
    comp_pins: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for net in nets:
        nname = net["name"]
        for ref, pin in net["nodes"]:
            pin_to_net[(ref, str(pin))] = nname
            comp_pins[ref].append((str(pin), nname))

    # Filtrar componentes con conexiones eléctricas para el diagrama de buses
    active_comps = [c for c in components if c["ref"] in comp_pins]

    def comp_order_key(c: dict) -> Tuple[int, str]:
        ref = c["ref"]
        if ref == "J1":
            return (0, ref)
        if ref in ("C1", "C3"):
            return (1, ref)
        if ref.startswith("U"):
            return (2, ref)
        if ref.startswith("C"):
            return (3, ref)
        if ref.startswith("R"):
            return (4, ref)
        if ref.startswith("D"):
            return (5, ref)
        if ref.startswith("J"):
            return (6, ref)
        return (7, ref)

    active_comps.sort(key=comp_order_key)

    # Colores distintivos por tipo de red eléctrica
    net_palette = {
        "+24V": "#C0392B",      # Rojo intenso (Bus de potencia principal 24V)
        "VIN": "#D9381E",       # Rojo (Entrada de energía)
        "+5V": "#D35400",       # Naranja oscuro (Salida Buck 5V hacia ESP8266 VIN)
        "+3V3": "#E67E22",      # Naranja (Riel lógico/Wi-Fi 3.3V)
        "PHASE_U": "#1E8449",   # Verde esmeralda (Fase U Motor Delta)
        "PHASE_V": "#2874A6",   # Azul océano (Fase V Motor Delta)
        "PHASE_W": "#7D3C98",   # Púrpura (Fase W Motor Delta)
        "VBUS_SENSE": "#117A65",# Turquesa (Monitoreo ADC 24V en A0)
        "LED_A": "#27AE60",     # Verde (Señal de ánodo LED)
        "IR_ANODE": "#8E44AD",  # Violeta (Ánodo del LED IR desde R1 33Ω)
        "IR_CATHODE": "#2980B9",# Azul (Cátodo del LED IR hacia colector de 2N3904)
        "GPIO5_D1": "#16A085",  # Verde azulado (Señal de disparo IR desde D1 / GPIO5)
        "Q1_BASE": "#D35400",   # Ámbar (Base del 2N3904 protegida por R2 330Ω)
        "GND": "#2C3E50",       # Azul pizarra oscuro (Tierra común)
    }
    fallback_colors = ["#8E44AD", "#16A085", "#2980B9", "#C0392B", "#D35400", "#27AE60", "#2E4053"]

    ordered_nets = sorted(
        nets,
        key=lambda n: (
            0 if n["name"] in ("+24V", "VIN") else
            1 if n["name"] == "+5V" else
            2 if n["name"] == "+3V3" else
            3 if n["name"].startswith("PHASE_") else
            4 if n["name"] != "GND" else 5,
            n["name"],
        ),
    )

    net_colors: Dict[str, str] = {}
    for idx, net in enumerate(ordered_nets):
        nname = net["name"]
        net_colors[nname] = net_palette.get(nname, fallback_colors[idx % len(fallback_colors)])

    # --- Renderizar Diagrama Visual con Matplotlib ---
    num_comps = max(1, len(active_comps))
    num_nets = max(1, len(ordered_nets))
    fig_w = min(42.0, max(12.0, num_comps * 1.45))
    fig_h = min(24.0, max(7.2, num_nets * 0.52 + 4.8))
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=240 if num_comps > 20 else 300)
    ax.set_xlim(0, num_comps * 2.0 + 1.5)
    ax.set_ylim(0, num_nets * 0.9 + 5.2)
    ax.axis("off")

    # Fondo suave
    fig.patch.set_facecolor("#F8FAFC")
    ax.set_facecolor("#F8FAFC")

    # Título superior
    ax.text(
        (num_comps * 2.0 + 1.5) / 2.0,
        num_nets * 0.9 + 4.65,
        f"{title} — Proyecto: {project_name}",
        fontsize=14,
        fontweight="bold",
        ha="center",
        va="center",
        color="#0F172A",
    )
    ax.text(
        (num_comps * 2.0 + 1.5) / 2.0,
        num_nets * 0.9 + 4.2,
        "Flujo de izquierda a derecha: Entrada -> Filtrado -> Regulación -> Filtrado Salida -> Indicador -> Salida",
        fontsize=9.5,
        ha="center",
        va="center",
        color="#475569",
    )

    # Coordenadas Y de los buses horizontales inferiores
    bus_y_map: Dict[str, float] = {}
    bus_x_min = 0.9
    bus_x_max = num_comps * 2.0 + 0.6

    for idx, net in enumerate(reversed(ordered_nets)):
        nname = net["name"]
        by = 0.75 + idx * 0.78
        bus_y_map[nname] = by
        color = net_colors[nname]

        # Línea horizontal del bus
        ax.plot(
            [bus_x_min, bus_x_max],
            [by, by],
            color=color,
            linewidth=2.8,
            solid_capstyle="round",
            zorder=2,
        )
        # Etiqueta del bus a la izquierda y derecha
        bbox_props = dict(boxstyle="round,pad=0.25", facecolor=color, edgecolor="none")
        ax.text(
            bus_x_min - 0.15,
            by,
            nname,
            fontsize=8.5,
            fontweight="bold",
            color="white",
            ha="right",
            va="center",
            bbox=bbox_props,
            zorder=5,
        )
        ax.text(
            bus_x_max + 0.15,
            by,
            nname,
            fontsize=8.5,
            fontweight="bold",
            color="white",
            ha="left",
            va="center",
            bbox=bbox_props,
            zorder=5,
        )

    # Dibujar tarjetas de componentes en la franja superior y bajar líneas verticales de cada pin a su bus
    comp_box_bottom = num_nets * 0.9 + 1.25
    comp_box_h = 2.25
    comp_box_w = 1.68

    for c_idx, comp in enumerate(active_comps):
        ref = comp["ref"]
        val = comp["value"]
        if len(val) > 13:
            val = val[:12] + ".."
        fp_short = comp["footprint"].split(":")[-1]
        if len(fp_short) > 18:
            fp_short = fp_short[:16] + ".."

        cx = 1.4 + c_idx * 2.0
        x0 = cx - comp_box_w / 2.0
        y0 = comp_box_bottom

        # Sombra y caja del componente
        shadow = mpatches.FancyBboxPatch(
            (x0 + 0.04, y0 - 0.04),
            comp_box_w,
            comp_box_h,
            boxstyle="round,pad=0.06,rounding_size=0.12",
            facecolor="#CBD5E1",
            edgecolor="none",
            zorder=3,
        )
        ax.add_patch(shadow)

        card = mpatches.FancyBboxPatch(
            (x0, y0),
            comp_box_w,
            comp_box_h,
            boxstyle="round,pad=0.06,rounding_size=0.12",
            facecolor="#FFFFFF",
            edgecolor="#334155",
            linewidth=1.5,
            zorder=4,
        )
        ax.add_patch(card)

        # Cabecera del componente (Ref)
        header = mpatches.FancyBboxPatch(
            (x0, y0 + comp_box_h - 0.52),
            comp_box_w,
            0.52,
            boxstyle="round,pad=0.06,rounding_size=0.12",
            facecolor="#1E293B",
            edgecolor="#1E293B",
            linewidth=1.0,
            zorder=5,
        )
        ax.add_patch(header)

        ax.text(
            cx,
            y0 + comp_box_h - 0.24,
            ref,
            fontsize=10.5,
            fontweight="bold",
            color="#FFFFFF",
            ha="center",
            va="center",
            zorder=6,
        )
        ax.text(
            cx,
            y0 + comp_box_h - 0.85,
            val,
            fontsize=8.5,
            fontweight="bold",
            color="#0F172A",
            ha="center",
            va="center",
            zorder=6,
        )
        ax.text(
            cx,
            y0 + comp_box_h - 1.20,
            fp_short,
            fontsize=6.8,
            color="#64748B",
            ha="center",
            va="center",
            zorder=6,
        )

        # Pines del componente y sus bajadas al bus correspondiente
        pins = sorted(comp_pins[ref], key=lambda x: x[0])
        npins = len(pins)
        for p_idx, (pin_num, nname) in enumerate(pins):
            if npins == 1:
                px = cx
            else:
                span = min(1.0, 0.38 * (npins - 1))
                px = (cx - span / 2.0) + p_idx * (span / (npins - 1))

            py_pin = y0 - 0.06
            by = bus_y_map[nname]
            color = net_colors[nname]

            # Terminal del pin en la base de la tarjeta
            ax.plot(
                [px, px],
                [py_pin, by],
                color=color,
                linewidth=1.8,
                linestyle="-",
                zorder=3,
            )
            # Punto de soldadura (junction) en el bus
            ax.scatter(
                [px],
                [by],
                color=color,
                s=42,
                edgecolors="white",
                linewidths=0.8,
                zorder=6,
            )
            # Etiqueta del número de pin dentro de la parte baja de la tarjeta
            pin_badge = dict(
                boxstyle="round,pad=0.16",
                facecolor=color,
                edgecolor="none",
            )
            ax.text(
                px,
                y0 + 0.28,
                f"P{pin_num}",
                fontsize=7.2,
                fontweight="bold",
                color="white",
                ha="center",
                va="center",
                bbox=pin_badge,
                zorder=7,
            )

    conn_png = previews_dir / f"{project_name}_connections.png"
    fig.tight_layout()
    fig.savefig(str(conn_png), dpi=300, bbox_inches="tight")
    plt.close(fig)

    # --- Generar Documento Markdown de Conexiones (<project_name>_connections.md) ---
    md_lines = [
        f"# Diagrama y Guía de Conexiones: `{project_name}`",
        "",
        "Este documento resume todas las conexiones eléctricas del proyecto tanto de forma visual como tabular.",
        "",
        "## 1. Archivos Visuales Generados",
        f"- **Diagrama de Bloques y Buses a Color**: [`previews/{project_name}_connections.png`](previews/{project_name}_connections.png)",
        f"- **Esquemático Oficial KiCad (PDF)**: [`previews/{project_name}_schematic.pdf`](previews/{project_name}_schematic.pdf)",
        f"- **Esquemático Oficial KiCad (SVG)**: [`previews/{project_name}_schematic.svg`](previews/{project_name}_schematic.svg)",
        f"- **Archivo Esquemático Editable (KiCad 10)**: [`{project_name}.kicad_sch`]({project_name}.kicad_sch)",
        "",
        "---",
        "",
        "## 2. Diagrama de Flujo de Conexiones (Mermaid)",
        "",
        "```mermaid",
        "flowchart LR",
    ]

    for net in ordered_nets:
        nname = net["name"]
        safe_net = nname.replace("+", "POS_").replace("-", "NEG_")
        md_lines.append(f'    NET_{safe_net}(("Red: {nname}"))')
        for ref, pin in net["nodes"]:
            md_lines.append(f'    {ref}["{ref}"] -- "Pin {pin}" --- NET_{safe_net}')

    md_lines.extend([
        "```",
        "",
        "---",
        "",
        "## 3. Tabla de Conexiones por Red Eléctrica (Nets)",
        "",
        "| Red (Net) | Total de Pines | Nodos Conectados (`Componente.Pin`) | Función Principal |",
        "| :--- | :---: | :--- | :--- |",
    ])

    net_descriptions = {
        "+24V": "Bus principal de potencia DC de 24V (Inversor trifásico, entrada Buck y pull-ups de compuerta)",
        "VIN": "Entrada de alimentación DC no regulada (5V - 12V)",
        "+5V": "Riel de 5V DC proveniente de la salida del Buck Converter externo hacia VIN del ESP8266",
        "+3V3": "Riel lógico y de RF Wi-Fi de +3.3V DC del módulo QA010 ESP8266 V1.0",
        "PHASE_U": "Salida de potencia Fase U hacia el motor Brushless en configuración Delta (Δ)",
        "PHASE_V": "Salida de potencia Fase V hacia el motor Brushless en configuración Delta (Δ)",
        "PHASE_W": "Salida de potencia Fase W hacia el motor Brushless en configuración Delta (Δ)",
        "HIN_U": "Señal PWM de control lado alto Fase U desde ESP8266 (D1 / GPIO5)",
        "LIN_U": "Señal PWM de control lado bajo Fase U desde ESP8266 (D0 / GPIO16)",
        "HIN_V": "Señal PWM de control lado alto Fase V desde ESP8266 (D5 / GPIO14)",
        "LIN_V": "Señal PWM de control lado bajo Fase V desde ESP8266 (D2 / GPIO4)",
        "HIN_W": "Señal PWM de control lado alto Fase W desde ESP8266 (D7 / GPIO13)",
        "LIN_W": "Señal PWM de control lado bajo Fase W desde ESP8266 (D6 / GPIO12)",
        "GH_U": "Compuerta P-MOS (G2, Pin 4) de U1 (MOT4674S) con divisor resistivo 24V->12V (Vgs = -12V)",
        "GL_U": "Compuerta N-MOS (G1, Pin 2) de U1 (MOT4674S) con divisor resistivo 24V->12V (Vgs = +12V)",
        "GH_V": "Compuerta P-MOS (G2, Pin 4) de U2 (MOT4674S) con divisor resistivo 24V->12V (Vgs = -12V)",
        "GL_V": "Compuerta N-MOS (G1, Pin 2) de U2 (MOT4674S) con divisor resistivo 24V->12V (Vgs = +12V)",
        "GH_W": "Compuerta P-MOS (G2, Pin 4) de U3 (MOT4674S) con divisor resistivo 24V->12V (Vgs = -12V)",
        "GL_W": "Compuerta N-MOS (G1, Pin 2) de U3 (MOT4674S) con divisor resistivo 24V->12V (Vgs = +12V)",
        "CH_U": "Colector del BJT 2N2222 de lado alto Fase U (activa el divisor resistivo de GH_U)",
        "CH_V": "Colector del BJT 2N2222 de lado alto Fase V (activa el divisor resistivo de GH_V)",
        "CH_W": "Colector del BJT 2N2222 de lado alto Fase W (activa el divisor resistivo de GH_W)",
        "BL_U": "Base del BJT 2N2222 de lado bajo Fase U (limitada por resistencia 0805 de 2.2k)",
        "BH_U": "Base del BJT 2N2222 de lado alto Fase U (limitada por resistencia 0805 de 2.2k)",
        "BL_V": "Base del BJT 2N2222 de lado bajo Fase V (limitada por resistencia 0805 de 2.2k)",
        "BH_V": "Base del BJT 2N2222 de lado alto Fase V (limitada por resistencia 0805 de 2.2k)",
        "BL_W": "Base del BJT 2N2222 de lado bajo Fase W (limitada por resistencia 0805 de 2.2k)",
        "BH_W": "Base del BJT 2N2222 de lado alto Fase W (limitada por resistencia 0805 de 2.2k)",
        "VBUS_SENSE": "Divisor resistivo 100k/10k con filtro 100nF hacia pin A0 (ADC0) para telemetría de 24V",
        "LED_24V_A": "Ánodo del LED THT 5mm indicador de presencia de bus de 24V",
        "LED_5V_A": "Ánodo del LED THT 5mm indicador de salida 5V del Buck Converter",
        "LED_WIFI_A": "Ánodo del LED THT 5mm indicador de estado Wi-Fi / PWM",
        "WIFI_LED_K": "Cátodo del LED de estado controlado por D4 (GPIO2, activo en bajo, seguro en arranque)",
        "LED_A": "Nodo intermedio entre resistencia limitadora R1 y ánodo del LED D1",
        "IR_ANODE": "Nodo entre resistencia limitadora R1 (33Ω 1/2W) y ánodo del LED IR D1 (5mm)",
        "IR_CATHODE": "Nodo entre cátodo del LED IR D1 y colector del transistor NPN Q1 (2N3904)",
        "GPIO5_D1": "Salida digital D1 (GPIO5) del ESP8266 LoLin V3 para modulación IR (38 kHz)",
        "Q1_BASE": "Base del transistor 2N3904 limitada en corriente por R2 (330Ω 1/4W)",
        "GND": "Referencia común de tierra (0V) y planos de cobre de blindaje/disipación",
    }

    for net in ordered_nets:
        nname = net["name"]
        nodes_str = ", ".join(f"`{r}.{p}`" for r, p in net["nodes"])
        desc = net_descriptions.get(nname, "Interconexión eléctrica del circuito")
        md_lines.append(f"| **`{nname}`** | {len(net['nodes'])} | {nodes_str} | {desc} |")

    md_lines.extend([
        "",
        "---",
        "",
        "## 4. Tabla de Pinout Detallado por Componente",
        "",
        "| Componente (`Ref`) | Valor | Footprint KiCad | Pin | Red Conectada (`Net`) |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ])

    for comp in components:
        ref = comp["ref"]
        val = comp["value"]
        fp = comp["footprint"]
        pins = sorted(comp_pins.get(ref, []), key=lambda x: x[0])
        if not pins:
            md_lines.append(f"| **`{ref}`** | `{val}` | `{fp}` | — | *(Mecánico / Sin red)* |")
        else:
            for pnum, nname in pins:
                md_lines.append(f"| **`{ref}`** | `{val}` | `{fp}` | **Pin `{pnum}`** | **`{nname}`** |")

    md_path = project_dir / f"{project_name}_connections.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return {
        "connections_png": str(conn_png),
        "connections_md": str(md_path),
    }
