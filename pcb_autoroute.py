#!/usr/bin/env python3
"""
Motor de Automatización de Layout, Autorouting A* Multicapa, Planos de Cobre y
Exportación de Manufactura (Gerbers/Drill/STEP/DRC) para KiCad 10 (pcbnew + kicad-cli).
"""

import heapq
import json
import math
import os
from pathlib import Path
import subprocess
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union

import pcbnew
import simp_sexp


# ---------------------------------------------------------------------------
# 1. Utilidades de conversión de unidades y carga de librerías de Footprints
# ---------------------------------------------------------------------------

# Especificación geométrica de las placas CNC pre-cortadas de 51.0 x 52.5 mm (vista desde TOP / F.Cu):
#   - Contorno exterior Edge.Cuts: 51.0 mm de ancho (derecha, X) x 52.5 mm de alto (arriba, Y).
#   - F.Cu (TOP): cara con máscara antisoldante y cobre debajo, EXCEPTO un recuadro central donde
#     únicamente hay máscara (NO existe cobre debajo -> prohibidos pads THT/SMD en F.Cu, vías y pistas/planos F.Cu;
#     SÍ se permiten cuerpos físicos de componentes y serigrafía).
#   - B.Cu (BOTTOM): cara con cobre descubierto continuo en toda la superficie 51.0 x 52.5 mm.
#   - Medidas exactas del recuadro sin cobre en F.Cu contando desde la esquina inferior-izquierda (vista TOP):
#       * Esquina inferior-izquierda: 19.50 mm a la derecha (X) y 14.85 mm hacia arriba
#       * Tamaño del recuadro:        8.50 mm a la derecha (X: 19.50 .. 28.00 mm)
#                                     23.00 mm hacia arriba (Y_abajo: 14.85 .. 37.85 mm)
#       * Conversión a coordenadas locales KiCad (origen en esquina superior-izquierda, Y hacia abajo):
#           x1 = 19.50 mm, y1 = 52.50 - (14.85 + 23.00) = 14.65 mm
#           x2 = 28.00 mm, y2 = 52.50 - 14.85           = 37.65 mm
CARVERA_51X52_5_BOARD_SIZE: Tuple[float, float] = (51.0, 52.5)
CARVERA_51X52_5_FCU_NO_COPPER_RECT_MM: Tuple[float, float, float, float] = (19.50, 14.65, 28.00, 37.65)


def mm_to_nm(val_mm: float) -> int:
    return pcbnew.FromMM(float(val_mm))


def nm_to_mm(val_nm: int) -> float:
    return pcbnew.ToMM(int(val_nm))


def pt_mm(x_mm: float, y_mm: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm_to_nm(x_mm), mm_to_nm(y_mm))


def rect_from_bottom_left_mm(
    board_h_mm: float,
    x_left_mm: float,
    y_bottom_mm: float,
    width_mm: float,
    height_mm: float,
) -> Tuple[float, float, float, float]:
    """
    Convierte un rectángulo medido desde la esquina inferior-izquierda (vista TOP)
    a coordenadas locales de KiCad `(x1, y1, x2, y2)` medidas desde la esquina superior-izquierda.
    """
    x1 = round(float(x_left_mm), 4)
    x2 = round(float(x_left_mm) + float(width_mm), 4)
    y1 = round(float(board_h_mm) - (float(y_bottom_mm) + float(height_mm)), 4)
    y2 = round(float(board_h_mm) - float(y_bottom_mm), 4)
    return (x1, y1, x2, y2)


def add_fcu_no_copper_keepout(
    board: pcbnew.BOARD,
    origin_x_mm: float,
    origin_y_mm: float,
    rect_mm: Tuple[float, float, float, float] = CARVERA_51X52_5_FCU_NO_COPPER_RECT_MM,
    draw_user_guide: bool = True,
) -> pcbnew.ZONE:
    """
    Agrega una zona de restricción (Rule Area Keepout) en `F.Cu` para regiones donde el sustrato
    físico solo tiene máscara y carece de cobre debajo:
      - Prohíbe pads en `F.Cu` (incluidos todos los pads THT `*.Cu`), vías, pistas en `F.Cu` y relleno de cobre en `F.Cu`.
      - Permite cuerpos de componentes (`SetDoNotAllowFootprints(False)`) y paso normal de pistas/planos en `B.Cu`.
    """
    rx1, ry1, rx2, ry2 = rect_mm
    x1, y1 = origin_x_mm + rx1, origin_y_mm + ry1
    x2, y2 = origin_x_mm + rx2, origin_y_mm + ry2

    ko = pcbnew.ZONE(board)
    ko.SetIsRuleArea(True)
    ko.SetLayer(pcbnew.F_Cu)
    ko.SetDoNotAllowPads(True)
    ko.SetDoNotAllowVias(True)
    ko.SetDoNotAllowTracks(True)
    ko.SetDoNotAllowZoneFills(True)
    ko.SetDoNotAllowFootprints(False)
    poly = ko.Outline()
    idx = poly.NewOutline()
    for vx, vy in [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]:
        poly.Append(mm_to_nm(vx), mm_to_nm(vy), idx)
    board.Add(ko)

    if draw_user_guide:
        guide_corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        for i in range(4):
            gx1, gy1 = guide_corners[i]
            gx2, gy2 = guide_corners[(i + 1) % 4]
            gseg = pcbnew.PCB_SHAPE(board)
            gseg.SetShape(pcbnew.SHAPE_T_SEGMENT)
            gseg.SetLayer(pcbnew.Eco1_User)
            gseg.SetStart(pt_mm(gx1, gy1))
            gseg.SetEnd(pt_mm(gx2, gy2))
            gseg.SetWidth(mm_to_nm(0.12))
            board.Add(gseg)

        gtxt = pcbnew.PCB_TEXT(board)
        gtxt.SetText("NO F.Cu COPPER (MASK ONLY)")
        gtxt.SetLayer(pcbnew.Eco1_User)
        gtxt.SetPosition(pt_mm((x1 + x2) / 2.0, (y1 + y2) / 2.0))
        gtxt.SetTextAngleDegrees(90.0)
        gtxt.SetTextSize(pt_mm(0.85, 0.85))
        gtxt.SetTextThickness(mm_to_nm(0.14))
        board.Add(gtxt)

    return ko


def validate_fcu_no_copper_keepout(
    board: pcbnew.BOARD,
    origin_x_mm: float,
    origin_y_mm: float,
    rect_mm: Tuple[float, float, float, float] = CARVERA_51X52_5_FCU_NO_COPPER_RECT_MM,
    pad_margin_mm: float = 0.0,
) -> List[str]:
    """
    Verifica geométricamente que ningún pad con presencia en `F.Cu` (THT o SMD Top), ninguna vía
    y ninguna pista en `F.Cu` invada el rectángulo sin cobre `[x1..x2] x [y1..y2]` (más `pad_margin_mm`).
    """
    rx1 = rect_mm[0] - pad_margin_mm
    ry1 = rect_mm[1] - pad_margin_mm
    rx2 = rect_mm[2] + pad_margin_mm
    ry2 = rect_mm[3] + pad_margin_mm
    issues: List[str] = []

    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            is_on_fcu = pad.IsOnLayer(pcbnew.F_Cu) or pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH
            if not is_on_fcu:
                continue
            bb = pad.GetBoundingBox()
            px1 = nm_to_mm(bb.GetLeft()) - origin_x_mm
            py1 = nm_to_mm(bb.GetTop()) - origin_y_mm
            px2 = nm_to_mm(bb.GetRight()) - origin_x_mm
            py2 = nm_to_mm(bb.GetBottom()) - origin_y_mm
            if not (px2 <= rx1 or px1 >= rx2 or py2 <= ry1 or py1 >= ry2):
                issues.append(
                    f"Pad {ref}[{pad.GetNumber()}] invade zona sin cobre F.Cu: "
                    f"X=[{px1:.2f}..{px2:.2f}], Y=[{py1:.2f}..{py2:.2f}] vs [{rx1:.2f}..{rx2:.2f}]x[{ry1:.2f}..{ry2:.2f}]"
                )

    for item in board.GetTracks():
        if isinstance(item, pcbnew.PCB_VIA):
            pos = item.GetPosition()
            rad = nm_to_mm(item.GetWidth()) / 2.0
            vx = nm_to_mm(pos.x) - origin_x_mm
            vy = nm_to_mm(pos.y) - origin_y_mm
            if not (vx + rad <= rx1 or vx - rad >= rx2 or vy + rad <= ry1 or vy - rad >= ry2):
                issues.append(f"Vía en ({vx:.2f}, {vy:.2f}) invade zona sin cobre F.Cu")
        elif item.IsOnLayer(pcbnew.F_Cu):
            bb = item.GetBoundingBox()
            tx1 = nm_to_mm(bb.GetLeft()) - origin_x_mm
            ty1 = nm_to_mm(bb.GetTop()) - origin_y_mm
            tx2 = nm_to_mm(bb.GetRight()) - origin_x_mm
            ty2 = nm_to_mm(bb.GetBottom()) - origin_y_mm
            if not (tx2 <= rx1 or tx1 >= rx2 or ty2 <= ry1 or ty1 >= ry2):
                issues.append(f"Pista F.Cu ({item.GetNetname()}) invade zona sin cobre F.Cu")

    return issues


def resolve_footprint_lib_dir(
    lib_nickname: str,
    extra_lib_dirs: Optional[Sequence[Union[str, Path]]] = None,
) -> str:
    """
    Localiza el directorio .pretty correspondiente al nickname de librería de KiCad.
    Prioridad de búsqueda:
      1. Directorios locales provistos en `extra_lib_dirs` (acepta la carpeta `.pretty` directa o su padre).
      2. Carpeta `<workspace_root>/footprints/<lib_nickname>.pretty`.
      3. Librería global del sistema (`KICAD10_FOOTPRINT_DIR` / `/usr/share/kicad/footprints`).
    """
    pretty_name = f"{lib_nickname}.pretty"
    search_roots: List[Path] = []

    if extra_lib_dirs:
        for raw_dir in extra_lib_dirs:
            p = Path(raw_dir).resolve()
            if p.name == pretty_name and p.is_dir():
                return str(p)
            search_roots.append(p)

    search_roots.append(Path(__file__).resolve().parent / "footprints")
    search_roots.append(Path(os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")))

    for root in search_roots:
        candidate = root / pretty_name
        if candidate.is_dir():
            return str(candidate)

    raise FileNotFoundError(
        f"No se encontró la librería de footprints '{pretty_name}' en: {[str(r) for r in search_roots]}"
    )


def ensure_project_fp_lib_table(project_dir: Path, local_libs: Dict[str, Path]) -> Optional[Path]:
    """
    Genera o actualiza `<project_dir>/fp-lib-table` para que KiCad resuelva librerías `.pretty`
    locales del proyecto sin advertencias al abrir el `.kicad_pcb`.
    """
    if not local_libs:
        return None
    proj_resolved = project_dir.resolve()
    lines = ["(fp_lib_table", "  (version 7)"]
    for lib_name, lib_path in sorted(local_libs.items()):
        resolved = lib_path.resolve()
        try:
            rel = resolved.relative_to(proj_resolved)
            uri = f"${{KIPRJMOD}}/{rel.as_posix()}"
        except ValueError:
            uri = str(resolved)
        lines.append(
            f'  (lib (name "{lib_name}")(type "KiCad")(uri "{uri}")(options "")(descr "Local project footprint library"))'
        )
    lines.append(")")
    table_path = project_dir / "fp-lib-table"
    table_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return table_path


def vrml_box(
    cx_mm: float,
    cy_mm: float,
    cz_mm: float,
    sx_mm: float,
    sy_mm: float,
    sz_mm: float,
    rgb: Tuple[float, float, float],
) -> str:
    """Genera un nodo VRML 2.0 Box en unidades KiCad (1 unidad = 2.54 mm) para modelos 3D ligeros."""
    s = 1.0 / 2.54
    r, g, b = rgb
    return f"""Transform {{
  translation {cx_mm * s:.5f} {cy_mm * s:.5f} {cz_mm * s:.5f}
  children [
    Shape {{
      appearance Appearance {{ material Material {{ diffuseColor {r:.3f} {g:.3f} {b:.3f} specularColor 0.25 0.25 0.25 shininess 0.35 }} }}
      geometry Box {{ size {sx_mm * s:.5f} {sy_mm * s:.5f} {sz_mm * s:.5f} }}
    }}
  ]
}}"""


def vrml_cyl_mesh(
    cx_mm: float,
    cy_mm: float,
    cz_mm: float,
    radius_mm: float,
    length_mm: float,
    rgb: Tuple[float, float, float],
    axis: str = "z",
    segments: int = 24,
) -> str:
    """Genera un cilindro poligonal IndexedFaceSet 100% compatible con el raytracer 3D nativo de KiCad."""
    s = 1.0 / 2.54
    r_col, g_col, b_col = rgb
    rad = radius_mm * s
    half_l = (length_mm * s) / 2.0
    cx, cy, cz = cx_mm * s, cy_mm * s, cz_mm * s

    pts = []
    for half_sign in (-1.0, 1.0):
        u = half_sign * half_l
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            ca, sa = rad * math.cos(ang), rad * math.sin(ang)
            if axis == "z":
                pts.append((cx + ca, cy + sa, cz + u))
            elif axis == "y":
                pts.append((cx + ca, cy + u, cz + sa))
            else:
                pts.append((cx + u, cy + ca, cz + sa))

    if axis == "z":
        pts.append((cx, cy, cz - half_l))
        pts.append((cx, cy, cz + half_l))
    elif axis == "y":
        pts.append((cx, cy - half_l, cz))
        pts.append((cx, cy + half_l, cz))
    else:
        pts.append((cx - half_l, cy, cz))
        pts.append((cx + half_l, cy, cz))

    idx_bot_c = 2 * segments
    idx_top_c = 2 * segments + 1
    faces = []
    for i in range(segments):
        jn = (i + 1) % segments
        faces.append(f"{i} {jn} {segments + jn} {segments + i} -1")
        faces.append(f"{idx_bot_c} {jn} {i} -1")
        faces.append(f"{idx_top_c} {segments + i} {segments + jn} -1")

    pts_str = ", ".join(f"{px:.5f} {py:.5f} {pz:.5f}" for px, py, pz in pts)
    faces_str = " ".join(faces)
    return f"""Shape {{
  appearance Appearance {{ material Material {{ diffuseColor {r_col:.3f} {g_col:.3f} {b_col:.3f} specularColor 0.32 0.32 0.32 shininess 0.40 }} }}
  geometry IndexedFaceSet {{
    solid FALSE
    coord Coordinate {{ point [ {pts_str} ] }}
    coordIndex [ {faces_str} ]
  }}
}}"""


# ---------------------------------------------------------------------------
# 2. Parseo de Netlist (.net) de SKiDL / KiCad
# ---------------------------------------------------------------------------

def parse_kicad_netlist(netlist_path: str) -> Tuple[List[ dict ], List[ dict ]]:
    """Extrae la lista de componentes y redes desde un archivo .net en formato KiCad."""
    text = Path(netlist_path).read_text(encoding="utf-8")
    parsed = simp_sexp.Sexp(text)

    components = []
    for comp in parsed.search("export/components/comp"):
        ref_node = comp.search("ref")
        val_node = comp.search("value")
        fp_node = comp.search("footprint")
        ref = ref_node.value if ref_node else ""
        val = val_node.value if val_node else ""
        fp = fp_node.value if fp_node else ""
        if ref and fp:
            components.append({"ref": ref, "value": val, "footprint": fp})

    nets = []
    for net_node in parsed.search("export/nets/net"):
        name_node = net_node.search("name")
        net_name = name_node.value if name_node else ""
        if not net_name:
            continue
        nodes = []
        for n in net_node.search("node"):
            r = n.search("ref")
            p = n.search("pin")
            if r and p:
                nodes.append((r.value, str(p.value)))
        nets.append({"name": net_name, "nodes": nodes})

    return components, nets


# ---------------------------------------------------------------------------
# 3. Motor de Autorouting A* Multicapa con Evasión de Obstáculos DRC
# ---------------------------------------------------------------------------

class MultiLayerAStarRouter:
    """
    Enrutador automático en rejilla 2D/Multicapa (F.Cu y B.Cu) basado en A* (Octilinear/Manhattan).
    Respeta despejes (clearance) de pads, pistas previas, agujeros NPTH y soporta creación
    automática de vías (PCB_VIA) cuando se requiere cambio de capa.
    """

    def __init__(
        self,
        board: pcbnew.BOARD,
        origin_x_mm: float,
        origin_y_mm: float,
        width_mm: float,
        height_mm: float,
        grid_mm: float = 0.25,
        clearance_mm: float = 0.25,
        layers: Optional[List[int]] = None,
        edge_margin_mm: float = 0.4,
    ):
        self.board = board
        self.ox = origin_x_mm
        self.oy = origin_y_mm
        self.w = width_mm
        self.h = height_mm
        self.grid = grid_mm
        self.clearance = clearance_mm
        self.edge_margin = edge_margin_mm

        self.cols = int(round(width_mm / grid_mm)) + 1
        self.rows = int(round(height_mm / grid_mm)) + 1
        self.layers = layers if layers is not None else [pcbnew.F_Cu, pcbnew.B_Cu]

        # Registro de obstáculos dinámicos por pistas ya trazadas:
        # lista de (layer_idx, x1, y1, x2, y2, half_width_mm, net_name)
        self.routed_segments: List[Tuple[int, float, float, float, float, float, str]] = []
        # Registro de vías: (x_mm, y_mm, radius_mm, net_name)
        self.routed_vias: List[Tuple[float, float, float, str]] = []
        self.register_existing_tracks()

    def register_existing_tracks(self) -> None:
        """Registra pistas y vías preexistentes en `self.board` (p. ej. buses manuales de potencia) como obstáculos."""
        layer_to_idx = {layer_id: idx for idx, layer_id in enumerate(self.layers)}
        for item in self.board.GetTracks():
            net_name = item.GetNetname()
            if isinstance(item, pcbnew.PCB_VIA):
                pos = item.GetPosition()
                rad = nm_to_mm(item.GetWidth()) / 2.0
                via_rec = (nm_to_mm(pos.x), nm_to_mm(pos.y), rad, net_name)
                if via_rec not in self.routed_vias:
                    self.routed_vias.append(via_rec)
            else:
                l_id = item.GetLayer()
                if l_id not in layer_to_idx:
                    continue
                s = item.GetStart()
                e = item.GetEnd()
                hw = nm_to_mm(item.GetWidth()) / 2.0
                seg_rec = (
                    layer_to_idx[l_id],
                    nm_to_mm(s.x),
                    nm_to_mm(s.y),
                    nm_to_mm(e.x),
                    nm_to_mm(e.y),
                    hw,
                    net_name,
                )
                if seg_rec not in self.routed_segments:
                    self.routed_segments.append(seg_rec)

    def mm_to_cell(self, x_mm: float, y_mm: float) -> Tuple[int, int]:
        c = int(round((x_mm - self.ox) / self.grid))
        r = int(round((y_mm - self.oy) / self.grid))
        c = max(0, min(self.cols - 1, c))
        r = max(0, min(self.rows - 1, r))
        return c, r

    def cell_to_mm(self, c: int, r: int) -> Tuple[float, float]:
        return (
            round(self.ox + c * self.grid, 4),
            round(self.oy + r * self.grid, 4),
        )

    def _build_blocked_grid(self, target_net: str, track_width_mm: float) -> List[List[List[bool]]]:
        """Construye mapa booleano [layer][col][row] de celdas bloqueadas para `target_net`."""
        blocked = [
            [[False] * self.rows for _ in range(self.cols)]
            for _ in range(len(self.layers))
        ]
        margin = (track_width_mm / 2.0) + self.clearance
        edge_margin_cells = max(2, int(math.ceil((self.edge_margin + track_width_mm / 2.0) / self.grid)))

        # 1. Bloquear perímetro cercano a Edge.Cuts
        for l_idx in range(len(self.layers)):
            for c in range(self.cols):
                for r in range(self.rows):
                    if (
                        c < edge_margin_cells
                        or c >= self.cols - edge_margin_cells
                        or r < edge_margin_cells
                        or r >= self.rows - edge_margin_cells
                    ):
                        blocked[l_idx][c][r] = True

        # 2. Bloquear pads de otras redes y agujeros de montaje (NPTH)
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                pad_net = pad.GetNetname()
                # Si el pad pertenece a la misma red (y no es un NPTH sin red), no es obstáculo
                if pad_net == target_net and target_net != "":
                    continue

                bbox = pad.GetBoundingBox()
                x1 = nm_to_mm(bbox.GetLeft()) - margin
                y1 = nm_to_mm(bbox.GetTop()) - margin
                x2 = nm_to_mm(bbox.GetRight()) + margin
                y2 = nm_to_mm(bbox.GetBottom()) + margin

                c1, r1 = self.mm_to_cell(x1, y1)
                c2, r2 = self.mm_to_cell(x2, y2)

                is_npth = pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH
                for l_idx, layer_id in enumerate(self.layers):
                    if is_npth or pad.IsOnLayer(layer_id):
                        for c in range(c1, c2 + 1):
                            for r in range(r1, r2 + 1):
                                blocked[l_idx][c][r] = True

        # 3. Bloquear segmentos ya enrutados de otras redes
        for seg_l, sx1, sy1, sx2, sy2, shw, snet in self.routed_segments:
            if snet == target_net:
                continue
            req_dist = shw + margin
            min_x = min(sx1, sx2) - req_dist
            max_x = max(sx1, sx2) + req_dist
            min_y = min(sy1, sy2) - req_dist
            max_y = max(sy1, sy2) + req_dist
            c1, r1 = self.mm_to_cell(min_x, min_y)
            c2, r2 = self.mm_to_cell(max_x, max_y)
            for c in range(c1, c2 + 1):
                for r in range(r1, r2 + 1):
                    px, py = self.cell_to_mm(c, r)
                    if self._dist_point_to_segment(px, py, sx1, sy1, sx2, sy2) <= req_dist:
                        blocked[seg_l][c][r] = True

        # 4. Bloquear vías de otras redes en todas las capas
        for vx, vy, vrad, vnet in self.routed_vias:
            if vnet == target_net:
                continue
            req_dist = vrad + margin
            c1, r1 = self.mm_to_cell(vx - req_dist, vy - req_dist)
            c2, r2 = self.mm_to_cell(vx + req_dist, vy + req_dist)
            for c in range(c1, c2 + 1):
                for r in range(r1, r2 + 1):
                    px, py = self.cell_to_mm(c, r)
                    if math.hypot(px - vx, py - vy) <= req_dist:
                        for l_idx in range(len(self.layers)):
                            blocked[l_idx][c][r] = True

        # 5. Bloquear zonas de restricción (Rule Areas / Keepout Zones) que prohíban pistas en su capa
        for zone in self.board.Zones():
            if not zone.GetIsRuleArea() or not zone.GetDoNotAllowTracks():
                continue
            bb = zone.GetBoundingBox()
            zx1 = nm_to_mm(bb.GetLeft()) - margin
            zy1 = nm_to_mm(bb.GetTop()) - margin
            zx2 = nm_to_mm(bb.GetRight()) + margin
            zy2 = nm_to_mm(bb.GetBottom()) + margin
            c1, r1 = self.mm_to_cell(zx1, zy1)
            c2, r2 = self.mm_to_cell(zx2, zy2)
            for l_idx, layer_id in enumerate(self.layers):
                if zone.IsOnLayer(layer_id):
                    for c in range(c1, c2 + 1):
                        for r in range(r1, r2 + 1):
                            blocked[l_idx][c][r] = True

        return blocked

    @staticmethod
    def _dist_point_to_segment(
        px: float, py: float, x1: float, y1: float, x2: float, y2: float
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(px - x1, py - y1)
        t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    @staticmethod
    def _dist_point_to_rect(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        """Distancia euclidiana desde un punto (px, py) al rectángulo [x1..x2] x [y1..y2] (0 si está dentro)."""
        dx = max(x1 - px, 0.0, px - x2)
        dy = max(y1 - py, 0.0, py - y2)
        return math.hypot(dx, dy)

    def route_net(
        self,
        net_name: str,
        track_width_mm: float = 0.4,
        via_diam_mm: float = 0.8,
        via_drill_mm: float = 0.4,
        preferred_layer_idx: int = 0,
        neck_down_width_mm: Optional[float] = None,
        neck_down_radius_mm: float = 2.2,
    ) -> bool:
        """
        Enruta todos los pads pertenecientes a `net_name` usando A* incremental (Steiner tree aproximado).
        Soporta *neck-down* automático (`neck_down_width_mm`) al entrar/salir de pads estrechos
        (p. ej. pines de paso fino de `TO-263-5` o `SOIC` conectados a buses anchos de potencia).
        """
        net_item = self.board.FindNet(net_name)
        if not net_item:
            return False

        # Recolectar pads de esta red
        pads: List[pcbnew.PAD] = []
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                if pad.GetNetname() == net_name:
                    pads.append(pad)

        if len(pads) < 2:
            return True

        use_neck_down = neck_down_width_mm is not None and 0.1 < neck_down_width_mm < track_width_mm
        blocked = self._build_blocked_grid(net_name, track_width_mm)
        blocked_neck = self._build_blocked_grid(net_name, neck_down_width_mm) if use_neck_down else None

        # Identificar celdas cercanas a pads SMD (donde no se debe perforar una vía)
        # y celdas de pads THT de la propia red (donde el cambio de capa es directo sin vía adicional)
        smd_pad_keepout: Set[Tuple[int, int]] = set()
        tht_same_net_cells: Set[Tuple[int, int]] = set()
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                ppos = pad.GetPosition()
                px_p, py_p = nm_to_mm(ppos.x), nm_to_mm(ppos.y)
                pc, pr = self.mm_to_cell(px_p, py_p)
                is_tht = pad.IsOnLayer(pcbnew.F_Cu) and pad.IsOnLayer(pcbnew.B_Cu)
                if is_tht:
                    if pad.GetNetname() == net_name:
                        tht_same_net_cells.add((pc, pr))
                else:
                    bbox = pad.GetBoundingBox()
                    x1 = nm_to_mm(bbox.GetLeft()) - 0.55
                    y1 = nm_to_mm(bbox.GetTop()) - 0.55
                    x2 = nm_to_mm(bbox.GetRight()) + 0.55
                    y2 = nm_to_mm(bbox.GetBottom()) + 0.55
                    c1, r1 = self.mm_to_cell(x1, y1)
                    c2, r2 = self.mm_to_cell(x2, y2)
                    for cc in range(c1, c2 + 1):
                        for rr in range(r1, r2 + 1):
                            smd_pad_keepout.add((cc, rr))

        # Bloquear vías dentro de cualquier Rule Area que prohíba vías (ej. ventana sin cobre en F.Cu)
        via_margin = (via_diam_mm / 2.0) + self.clearance
        for zone in self.board.Zones():
            if zone.GetIsRuleArea() and zone.GetDoNotAllowVias():
                bb = zone.GetBoundingBox()
                c1, r1 = self.mm_to_cell(nm_to_mm(bb.GetLeft()) - via_margin, nm_to_mm(bb.GetTop()) - via_margin)
                c2, r2 = self.mm_to_cell(nm_to_mm(bb.GetRight()) + via_margin, nm_to_mm(bb.GetBottom()) + via_margin)
                for cc in range(c1, c2 + 1):
                    for rr in range(r1, r2 + 1):
                        smd_pad_keepout.add((cc, rr))

        # Determinar para cada pad su punto exacto, celdas válidas de conexión y si requiere neck-down
        pad_terminals = []
        narrow_pad_boxes: List[Tuple[float, float, float, float]] = []
        for pad in pads:
            pos = pad.GetPosition()
            px, py = nm_to_mm(pos.x), nm_to_mm(pos.y)
            c, r = self.mm_to_cell(px, py)
            valid_layers = [
                l_idx
                for l_idx, layer_id in enumerate(self.layers)
                if pad.IsOnLayer(layer_id)
            ]
            if not valid_layers:
                valid_layers = [0]

            bbox = pad.GetBoundingBox()
            bx1, by1 = nm_to_mm(bbox.GetLeft()), nm_to_mm(bbox.GetTop())
            bx2, by2 = nm_to_mm(bbox.GetRight()), nm_to_mm(bbox.GetBottom())
            pw = bx2 - bx1
            ph = by2 - by1
            is_narrow_pad = use_neck_down and (min(pw, ph) < track_width_mm * 0.95)
            if is_narrow_pad:
                narrow_pad_boxes.append((bx1, by1, bx2, by2))
                # Relajar el mapa de obstáculos al ancho de neck-down hasta `neck_down_radius_mm` desde el borde del pad
                if blocked_neck is not None:
                    c1, r1 = self.mm_to_cell(bx1 - neck_down_radius_mm, by1 - neck_down_radius_mm)
                    c2, r2 = self.mm_to_cell(bx2 + neck_down_radius_mm, by2 + neck_down_radius_mm)
                    for l_idx in valid_layers:
                        for cc in range(c1, c2 + 1):
                            for rr in range(r1, r2 + 1):
                                gx, gy = self.cell_to_mm(cc, rr)
                                if self._dist_point_to_rect(gx, gy, bx1, by1, bx2, by2) <= neck_down_radius_mm:
                                    blocked[l_idx][cc][rr] = blocked_neck[l_idx][cc][rr]

            # Asegurar que la celda central del propio pad esté desbloqueada en sus capas válidas
            # En pads de paso fino (ej. SOIC-8 o pines de TO-263), desbloquear solo sobre el eje mayor
            # del pad para no invadir el margen lateral del pin vecino.
            for l_idx in valid_layers:
                if min(pw, ph) < 0.85 or is_narrow_pad:
                    if pw >= ph:
                        dc_range, dr_range = (-2, -1, 0, 1, 2), (0,)
                    else:
                        dc_range, dr_range = (0,), (-2, -1, 0, 1, 2)
                else:
                    dc_range, dr_range = (-1, 0, 1), (-1, 0, 1)
                for dc in dc_range:
                    for dr in dr_range:
                        nc, nr = c + dc, r + dr
                        if 0 <= nc < self.cols and 0 <= nr < self.rows:
                            blocked[l_idx][nc][nr] = False
            pad_terminals.append(
                {
                    "pad": pad,
                    "exact": (px, py),
                    "cell": (c, r),
                    "layers": valid_layers,
                }
            )

        # Ordenar terminales de izquierda a derecha para crear un árbol limpio
        pad_terminals.sort(key=lambda t: (t["exact"][0], t["exact"][1]))

        # Nodos ya conectados en el árbol de la red: dict de (layer_idx, col, row) -> exact_coord_override
        tree_nodes: Dict[Tuple[int, int, int], Tuple[float, float]] = {}
        first = pad_terminals[0]
        start_layer = (
            preferred_layer_idx
            if preferred_layer_idx in first["layers"]
            else first["layers"][0]
        )
        for l_idx in first["layers"]:
            tree_nodes[(l_idx, first["cell"][0], first["cell"][1])] = first["exact"]

        unconnected = pad_terminals[1:]

        while unconnected:
            # Buscar camino de menor costo desde cualquier nodo de tree_nodes hacia cualquier terminal en unconnected
            target_cells: Dict[Tuple[int, int, int], int] = {}
            for idx, term in enumerate(unconnected):
                tc, tr = term["cell"]
                for l_idx in term["layers"]:
                    target_cells[(l_idx, tc, tr)] = idx

            path, hit_idx = self._astar_multi_source_multi_target(
                tree_nodes=set(tree_nodes.keys()),
                target_cells=target_cells,
                blocked=blocked,
                preferred_layer_idx=start_layer,
                smd_pad_keepout=smd_pad_keepout,
                tht_same_net_cells=tht_same_net_cells,
            )

            if path is None or hit_idx is None:
                raise RuntimeError(f"No se pudo encontrar ruta libre de colisiones para la red '{net_name}'.")

            target_term = unconnected.pop(hit_idx)
            # Asegurar que el extremo final registre la coordenada exacta del pad
            for l_idx in target_term["layers"]:
                tree_nodes[(l_idx, target_term["cell"][0], target_term["cell"][1])] = target_term["exact"]

            # Materializar el camino en pistas PCB_TRACK (con neck-down donde aplique) y vías PCB_VIA
            self._commit_path(
                path=path,
                tree_nodes=tree_nodes,
                net_item=net_item,
                net_name=net_name,
                track_width_mm=track_width_mm,
                via_diam_mm=via_diam_mm,
                via_drill_mm=via_drill_mm,
                neck_down_width_mm=neck_down_width_mm if use_neck_down else None,
                neck_down_radius_mm=neck_down_radius_mm,
                narrow_pad_boxes=narrow_pad_boxes,
            )

            # Agregar todos los nodos del nuevo camino al árbol actual para permitir T-junctions
            for node in path:
                if node not in tree_nodes:
                    tree_nodes[node] = self.cell_to_mm(node[1], node[2])

        return True

    def _astar_multi_source_multi_target(
        self,
        tree_nodes: Set[Tuple[int, int, int]],
        target_cells: Dict[Tuple[int, int, int], int],
        blocked: List[List[List[bool]]],
        preferred_layer_idx: int,
        smd_pad_keepout: Optional[Set[Tuple[int, int]]] = None,
        tht_same_net_cells: Optional[Set[Tuple[int, int]]] = None,
    ) -> Tuple[Optional[List[Tuple[int, int, int]]], Optional[int]]:
        """Ejecuta búsqueda A* octilinear + cambio de capa por vía."""
        # Lista de coordenadas destino para heurística
        targets_list = list(target_cells.keys())
        smd_keepout = smd_pad_keepout or set()
        tht_cells = tht_same_net_cells or set()

        def heuristic(c: int, r: int) -> float:
            best = float("inf")
            for _, tc, tr in targets_list:
                dx = abs(c - tc)
                dy = abs(r - tr)
                # Distancia octilinear
                d = (dx + dy) + (math.sqrt(2) - 2) * min(dx, dy)
                if d < best:
                    best = d
            return best

        pq: List[Tuple[float, float, Tuple[int, int, int], Tuple[int, int]]] = []
        g_score: Dict[Tuple[int, int, int], float] = {}
        parent: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}

        for node in tree_nodes:
            l_idx, c, r = node
            g_score[node] = 0.0
            heapq.heappush(pq, (heuristic(c, r), 0.0, node, (0, 0)))

        # Movimientos octilineares en el mismo plano: (dc, dr, base_cost)
        moves_2d = [
            (1, 0, 1.0),
            (-1, 0, 1.0),
            (0, 1, 1.0),
            (0, -1, 1.0),
            (1, 1, math.sqrt(2)),
            (1, -1, math.sqrt(2)),
            (-1, 1, math.sqrt(2)),
            (-1, -1, math.sqrt(2)),
        ]

        while pq:
            _, g, curr, prev_dir = heapq.heappop(pq)
            if curr in target_cells:
                # Reconstruir camino
                hit_idx = target_cells[curr]
                path = [curr]
                while curr in parent:
                    curr = parent[curr]
                    path.append(curr)
                path.reverse()
                return path, hit_idx

            if g > g_score.get(curr, float("inf")):
                continue

            l_idx, c, r = curr

            # 1. Movimientos en la misma capa
            layer_penalty = 1.0 if l_idx == preferred_layer_idx else 1.15
            for dc, dr, step_cost in moves_2d:
                nc, nr = c + dc, r + dr
                if not (0 <= nc < self.cols and 0 <= nr < self.rows):
                    continue
                if blocked[l_idx][nc][nr]:
                    continue
                # Evitar cruce diagonal apretado entre dos celdas bloqueadas
                if dc != 0 and dr != 0:
                    if blocked[l_idx][c + dc][r] or blocked[l_idx][c][r + dr]:
                        continue

                bend_penalty = 0.08 if (prev_dir != (0, 0) and prev_dir != (dc, dr)) else 0.0
                ng = g + step_cost * layer_penalty + bend_penalty
                nxt = (l_idx, nc, nr)
                if ng < g_score.get(nxt, float("inf")):
                    g_score[nxt] = ng
                    parent[nxt] = curr
                    heapq.heappush(pq, (ng + heuristic(nc, nr), ng, nxt, (dc, dr)))

            # 2. Cambio de capa mediante pad THT de la misma red o mediante vía libre en ambas capas
            if len(self.layers) > 1:
                other_l = 1 - l_idx
                if (c, r) in tht_cells:
                    via_ok = True
                    via_cost = 1.0
                elif (c, r) in smd_keepout:
                    via_ok = False
                    via_cost = 18.0
                else:
                    via_ok = True
                    via_cost = 14.0
                    for dc in (-1, 0, 1):
                        for dr in (-1, 0, 1):
                            vc, vr = c + dc, r + dr
                            if (
                                not (0 <= vc < self.cols and 0 <= vr < self.rows)
                                or blocked[0][vc][vr]
                                or blocked[1][vc][vr]
                            ):
                                via_ok = False
                                break
                        if not via_ok:
                            break

                if via_ok:
                    nxt = (other_l, c, r)
                    ng = g + via_cost
                    if ng < g_score.get(nxt, float("inf")):
                        g_score[nxt] = ng
                        parent[nxt] = curr
                        heapq.heappush(pq, (ng + heuristic(c, r), ng, nxt, (0, 0)))

        return None, None

    def _commit_path(
        self,
        path: List[Tuple[int, int, int]],
        tree_nodes: Dict[Tuple[int, int, int], Tuple[float, float]],
        net_item: pcbnew.NETINFO_ITEM,
        net_name: str,
        track_width_mm: float,
        via_diam_mm: float,
        via_drill_mm: float,
        neck_down_width_mm: Optional[float] = None,
        neck_down_radius_mm: float = 2.2,
        narrow_pad_boxes: Optional[List[Tuple[float, float, float, float]]] = None,
    ) -> None:
        """Convierte la secuencia de celdas A* en objetos PCB_TRACK (con neck-down opcional) y PCB_VIA."""
        if len(path) < 2:
            return

        def node_xy(node: Tuple[int, int, int]) -> Tuple[float, float]:
            if node in tree_nodes:
                return tree_nodes[node]
            return self.cell_to_mm(node[1], node[2])

        def seg_width_for(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
            if neck_down_width_mm is None or not narrow_pad_boxes:
                return track_width_mm
            mx = (p1[0] + p2[0]) / 2.0
            my = (p1[1] + p2[1]) / 2.0
            for bx1, by1, bx2, by2 in narrow_pad_boxes:
                if (
                    self._dist_point_to_rect(p1[0], p1[1], bx1, by1, bx2, by2) <= neck_down_radius_mm
                    or self._dist_point_to_rect(p2[0], p2[1], bx1, by1, bx2, by2) <= neck_down_radius_mm
                    or self._dist_point_to_rect(mx, my, bx1, by1, bx2, by2) <= neck_down_radius_mm
                ):
                    return neck_down_width_mm
            return track_width_mm

        # Detectar cambios de capa (vías) y agrupar sub-caminos por capa
        i = 0
        while i < len(path) - 1:
            curr = path[i]
            nxt = path[i + 1]
            if curr[0] != nxt[0]:
                # Crear vía si no es ya un pad THT en tree_nodes
                vx, vy = node_xy(curr)
                # Verificar si en esa coordenada hay un pad THT que ya une capas
                is_tht_pad = False
                for fp in self.board.GetFootprints():
                    for pad in fp.Pads():
                        if pad.IsOnLayer(pcbnew.F_Cu) and pad.IsOnLayer(pcbnew.B_Cu):
                            ppos = pad.GetPosition()
                            if math.hypot(nm_to_mm(ppos.x) - vx, nm_to_mm(ppos.y) - vy) < 0.35:
                                is_tht_pad = True
                                break
                if not is_tht_pad:
                    via = pcbnew.PCB_VIA(self.board)
                    via.SetPosition(pt_mm(vx, vy))
                    via.SetWidth(mm_to_nm(via_diam_mm))
                    via.SetDrill(mm_to_nm(via_drill_mm))
                    via.SetNet(net_item)
                    self.board.Add(via)
                    self.routed_vias.append((vx, vy, via_diam_mm / 2.0, net_name))
                i += 1
                continue

            # Agrupar nodos consecutivos en la misma capa `layer_idx`
            layer_idx = curr[0]
            sub_nodes = [curr]
            while i < len(path) - 1 and path[i + 1][0] == layer_idx:
                i += 1
                sub_nodes.append(path[i])

            coords = [node_xy(n) for n in sub_nodes]

            # Agrupar aristas consecutivas con el mismo ancho (permite transición limpia neck-down -> bus ancho)
            width_runs: List[Tuple[float, List[Tuple[float, float]]]] = []
            for k in range(len(coords) - 1):
                p1, p2 = coords[k], coords[k + 1]
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 1e-4:
                    continue
                sw = seg_width_for(p1, p2)
                if width_runs and abs(width_runs[-1][0] - sw) < 1e-4:
                    width_runs[-1][1].append(p2)
                else:
                    width_runs.append((sw, [p1, p2]))

            for seg_w, run_pts in width_runs:
                simplified = self._simplify_collinear(run_pts)
                for k in range(len(simplified) - 1):
                    x1, y1 = simplified[k]
                    x2, y2 = simplified[k + 1]
                    if math.hypot(x2 - x1, y2 - y1) < 1e-4:
                        continue
                    trk = pcbnew.PCB_TRACK(self.board)
                    trk.SetStart(pt_mm(x1, y1))
                    trk.SetEnd(pt_mm(x2, y2))
                    trk.SetWidth(mm_to_nm(seg_w))
                    trk.SetLayer(self.layers[layer_idx])
                    trk.SetNet(net_item)
                    self.board.Add(trk)
                    self.routed_segments.append(
                        (layer_idx, x1, y1, x2, y2, seg_w / 2.0, net_name)
                    )

    @staticmethod
    def _simplify_collinear(pts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
        """Fusiona segmentos colineales consecutivos para reducir el número de PCB_TRACKs."""
        if len(pts) <= 2:
            return pts
        out = [pts[0]]
        for p in pts[1:-1]:
            prev = out[-1]
            dx1, dy1 = p[0] - prev[0], p[1] - prev[1]
            # lo miramos contra el siguiente en la segunda pasada
            out.append(p)
        out.append(pts[-1])

        merged = [out[0]]
        for idx in range(1, len(out) - 1):
            x0, y0 = merged[-1]
            x1, y1 = out[idx]
            x2, y2 = out[idx + 1]
            cross = abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1))
            dot = (x1 - x0) * (x2 - x1) + (y1 - y0) * (y2 - y1)
            if cross < 1e-5 and dot >= 0:
                continue
            merged.append((x1, y1))
        merged.append(out[-1])
        return merged


# ---------------------------------------------------------------------------
# 4. Gestión de Carpetas de Salida por Proyecto y Construcción Completa de PCB
# ---------------------------------------------------------------------------

def get_project_paths(
    project_name: str = "test_board",
    output_root: Optional[str] = None,
) -> Dict[str, Path]:
    """
    Crea y retorna la estructura estandarizada de directorios para un proyecto dentro de `output/<project_name>/`:
      output/<project_name>/
      ├── <project_name>.kicad_pcb
      ├── <project_name>.net
      ├── manufacturing/
      │   ├── gerbers/
      │   ├── pos_all.csv
      │   └── <project_name>.dsn
      ├── previews/
      │   ├── <project_name>_3d_top.png
      │   ├── <project_name>_3d_bottom.png
      │   ├── <project_name>.svg
      │   └── <project_name>.step
      └── logs/
          ├── drc_report.json
          └── (archivos .erc, .log y _sklib.py de SKiDL)
    """
    workspace_root = Path(__file__).resolve().parent
    base_out = Path(output_root).resolve() if output_root else (workspace_root / "output")
    proj_dir = base_out / project_name
    mfg_dir = proj_dir / "manufacturing"
    gerbers_dir = mfg_dir / "gerbers"
    previews_dir = proj_dir / "previews"
    logs_dir = proj_dir / "logs"

    for d in (proj_dir, mfg_dir, gerbers_dir, previews_dir, logs_dir):
        d.mkdir(parents=True, exist_ok=True)

    return {
        "workspace_root": workspace_root,
        "project_dir": proj_dir,
        "netlist": proj_dir / f"{project_name}.net",
        "pcb": proj_dir / f"{project_name}.kicad_pcb",
        "manufacturing_dir": mfg_dir,
        "gerbers_dir": gerbers_dir,
        "dsn": mfg_dir / f"{project_name}.dsn",
        "pos_csv": mfg_dir / "pos_all.csv",
        "previews_dir": previews_dir,
        "svg": previews_dir / f"{project_name}.svg",
        "render_top": previews_dir / f"{project_name}_3d_top.png",
        "render_bottom": previews_dir / f"{project_name}_3d_bottom.png",
        "step": previews_dir / f"{project_name}.step",
        "logs_dir": logs_dir,
        "drc_json": logs_dir / "drc_report.json",
    }


def relocate_skidl_artifacts(workspace_root: Path, logs_dir: Path) -> None:
    """Mueve los archivos temporales de SKiDL (.erc, .log, .rpt, _sklib.py) de la raíz a `logs/`."""
    for pattern in ("*.erc", "*.log", "*.rpt", "*_sklib.py"):
        for fpath in workspace_root.glob(pattern):
            if fpath.is_file():
                target = logs_dir / fpath.name
                fpath.replace(target)


def generate_and_route_pcb(
    project_name: str = "test_board",
    netlist_path: Optional[str] = None,
    output_root: Optional[str] = None,
    board_size: Optional[Tuple[float, float]] = None,
    placement_plan: Optional[Dict[str, Tuple]] = None,
    ref_label_offsets: Optional[Dict[str, Tuple[Optional[float], Optional[float]]]] = None,
    routing_rules: Optional[List[Tuple]] = None,
    stitching_coords: Optional[List[Tuple[float, float]]] = None,
    silk_labels: Optional[List[Tuple[str, float, float, float, float]]] = None,
    grid_mm: float = 0.25,
    clearance_mm: float = 0.25,
    single_layer_cnc: bool = False,
    stock_margin_mm: Optional[float] = None,
    inner_keepout_margin_mm: Optional[float] = None,
    zone_clearance_mm: float = 0.3,
    allowed_drill_sizes_mm: Optional[List[float]] = None,
    custom_footprint_dirs: Optional[Sequence[Union[str, Path]]] = None,
    custom_3d_models: Optional[Dict[str, str]] = None,
    solid_zone_pads: Optional[Sequence[Tuple]] = None,
    manual_tracks: Optional[Sequence[Tuple[str, float, int, Sequence[Tuple[float, float]]]]] = None,
    top_antipad_zone_clearance_mm: Optional[float] = None,
    copper_text_labels: Optional[Sequence[Tuple]] = None,
    bsilk_labels: Optional[List[Tuple[str, float, float, float, float]]] = None,
    export_iso_renders: bool = False,
    fcu_no_copper_rects_mm: Optional[Sequence[Tuple[float, float, float, float]]] = None,
    carvera_51x52_5_blank: bool = False,
) -> Dict[str, str]:
    """
    Flujo completo PCB-as-Code organizado por proyecto en `output/<project_name>/`:
      1. Crea placa en pcbnew a partir de la netlist del proyecto (soporta librerías `.pretty` locales).
      2. Define el contorno físico en `Edge.Cuts`, serigrafía (`F.SilkS`/`B.SilkS`) y texto grabado en cobre.
      3. Posiciona componentes en `F.Cu` o volteados a `B.Cu` (`(x, y, rot, flip_bcu)`) y soporta unión térmica
         sólida (`ZONE_CONNECTION_FULL`) en tabs disipadores (`solid_zone_pads`).
      4. Exporta Specctra DSN (`manufacturing/<project_name>.dsn`) compatible con Freerouting.
      5. Aplica pistas manuales opcionales (`manual_tracks`) y ejecuta el Autorouter A* con soporte de
         *neck-down* automático (`(net, width, pref_layer, neck_down_width)`).
      6. Crea y rellena planos de tierra (`GND` Copper Zones) en `B.Cu` y `F.Cu` (o antipads en `F.Cu`).
      7. Ejecuta validación DRC oficial con `kicad-cli pcb drc` y exporta Gerbers, Drill, POS, STEP y Renders.
    """
    paths = get_project_paths(project_name=project_name, output_root=output_root)
    net_file = Path(netlist_path).resolve() if netlist_path else paths["netlist"]
    relocate_skidl_artifacts(paths["workspace_root"], paths["logs_dir"])

    # Directorios adicionales de búsqueda de footprints locales (incluye `<project_dir>/footprints`)
    extra_fp_dirs: List[Path] = []
    proj_fp_root = paths["project_dir"] / "footprints"
    if proj_fp_root.is_dir():
        extra_fp_dirs.append(proj_fp_root)
    if custom_footprint_dirs:
        for d in custom_footprint_dirs:
            extra_fp_dirs.append(Path(d).resolve())

    components, nets = parse_kicad_netlist(str(net_file))
    board = pcbnew.CreateEmptyBoard()

    # Configurar espesor de placa y reglas básicas de diseño
    ds = board.GetDesignSettings()
    ds.SetBoardThickness(mm_to_nm(1.6))

    # Dimensiones del contorno de la placa (origen en (100, 100) mm para centrar en hoja KiCad)
    origin_x, origin_y = 100.0, 100.0
    board_w, board_h = board_size if board_size is not None else (38.0, 22.0)

    # 1. Dibujar contorno de placa (Edge.Cuts) y contorno opcional de placa virgen CNC (Cmts.User)
    corners = [
        (origin_x, origin_y),
        (origin_x + board_w, origin_y),
        (origin_x + board_w, origin_y + board_h),
        (origin_x, origin_y + board_h),
    ]
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetStart(pt_mm(x1, y1))
        seg.SetEnd(pt_mm(x2, y2))
        seg.SetWidth(mm_to_nm(0.15))
        board.Add(seg)

    if stock_margin_mm is not None and stock_margin_mm > 0:
        m = stock_margin_mm
        stock_corners = [
            (origin_x - m, origin_y - m),
            (origin_x + board_w + m, origin_y - m),
            (origin_x + board_w + m, origin_y + board_h + m),
            (origin_x - m, origin_y + board_h + m),
        ]
        for i in range(4):
            sx1, sy1 = stock_corners[i]
            sx2, sy2 = stock_corners[(i + 1) % 4]
            sseg = pcbnew.PCB_SHAPE(board)
            sseg.SetShape(pcbnew.SHAPE_T_SEGMENT)
            sseg.SetLayer(pcbnew.Cmts_User)
            sseg.SetStart(pt_mm(sx1, sy1))
            sseg.SetEnd(pt_mm(sx2, sy2))
            sseg.SetWidth(mm_to_nm(0.15))
            board.Add(sseg)

    if inner_keepout_margin_mm is not None and inner_keepout_margin_mm > 0:
        km = inner_keepout_margin_mm
        keepout_corners = [
            (origin_x + km, origin_y + km),
            (origin_x + board_w - km, origin_y + km),
            (origin_x + board_w - km, origin_y + board_h - km),
            (origin_x + km, origin_y + board_h - km),
        ]
        for i in range(4):
            kx1, ky1 = keepout_corners[i]
            kx2, ky2 = keepout_corners[(i + 1) % 4]
            kseg = pcbnew.PCB_SHAPE(board)
            kseg.SetShape(pcbnew.SHAPE_T_SEGMENT)
            kseg.SetLayer(pcbnew.Cmts_User)
            kseg.SetStart(pt_mm(kx1, ky1))
            kseg.SetEnd(pt_mm(kx2, ky2))
            kseg.SetWidth(mm_to_nm(0.12))
            board.Add(kseg)

    # 2. Instanciar Footprints y aplicar Placement de Ingeniería
    if placement_plan is None:
        placement_plan = {
            "H1": (3.0, 3.0, 0.0),
            "H2": (35.0, 3.0, 0.0),
            "H3": (3.0, 19.0, 0.0),
            "H4": (35.0, 19.0, 0.0),
            "J1": (4.5, 12.27, 180.0),
            "C1": (9.5, 11.5, 90.0),
            "C3": (13.0, 11.5, 90.0),
            "U1": (19.0, 11.0, 0.0),
            "C2": (26.5, 10.0, 90.0),
            "C4": (29.5, 10.0, 90.0),
            "R1": (27.5, 15.5, 0.0),
            "D1": (31.5, 15.5, 180.0),
            "J2": (34.0, 9.73, 0.0),
        }

    default_ref_offsets = {
        "C1": (0.0, -2.3),
        "C3": (0.0, -2.3),
        "C2": (0.0, -2.3),
        "C4": (0.0, -2.3),
        "U1": (0.0, -4.2),
        "R1": (0.0, 1.9),
        "D1": (0.0, 1.9),
        "J1": (0.0, -5.2),
        "J2": (0.0, -3.0),
    }
    active_ref_offsets = ref_label_offsets if ref_label_offsets is not None else default_ref_offsets

    sorted_drills = sorted(allowed_drill_sizes_mm) if allowed_drill_sizes_mm else None
    sys_fp_root = Path(os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")).resolve()
    used_local_libs: Dict[str, Path] = {}

    # Normalizar reglas de pads con conexión sólida a planos (ej. tabs disipadores)
    # Formato admitido: (ref, pin_str) o (ref, pin_str, min_pad_size_mm)
    solid_pad_rules: List[Tuple[str, str, float]] = []
    if solid_zone_pads:
        for rule in solid_zone_pads:
            if len(rule) == 2:
                solid_pad_rules.append((str(rule[0]), str(rule[1]), 0.0))
            elif len(rule) >= 3:
                solid_pad_rules.append((str(rule[0]), str(rule[1]), float(rule[2])))

    auto_x = 6.0
    for comp in components:
        ref = comp["ref"]
        val = comp["value"]
        fp_full = comp["footprint"]
        lib_nick, fp_name = fp_full.split(":")
        lib_dir = resolve_footprint_lib_dir(lib_nick, extra_lib_dirs=extra_fp_dirs)
        lib_dir_path = Path(lib_dir).resolve()
        if sys_fp_root not in lib_dir_path.parents and lib_dir_path != sys_fp_root:
            used_local_libs[lib_nick] = lib_dir_path

        fp = pcbnew.FootprintLoad(lib_dir, fp_name)
        if not fp:
            raise RuntimeError(f"No se pudo cargar el footprint {fp_full}")

        fp_modified = False
        if sorted_drills:
            # Ajustar cada perforación a la broca disponible inmediata superior y adecuar el pad de cobre
            for pad in fp.Pads():
                d_orig = round(nm_to_mm(pad.GetDrillSize().x), 4)
                if d_orig > 0:
                    candidates = [d for d in sorted_drills if d >= d_orig - 1e-4]
                    d_new = candidates[0] if candidates else sorted_drills[-1]
                    if abs(d_new - d_orig) > 1e-4:
                        fp_modified = True
                    pad.SetDrillSize(pt_mm(d_new, d_new))
                    if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                        pad.SetSize(pt_mm(d_new, d_new))
                    elif abs(d_new - d_orig) > 1e-4:
                        cur_sx = nm_to_mm(pad.GetSize().x)
                        cur_sy = nm_to_mm(pad.GetSize().y)
                        min_pad = (d_new + 0.75) if d_new <= 1.2 else (d_new + 1.20)
                        new_sx = max(cur_sx, min_pad)
                        new_sy = max(cur_sy, min_pad)
                        pad.SetSize(pt_mm(new_sx, new_sy))
        if not fp_modified and not (custom_3d_models and ref in custom_3d_models):
            fp.SetFPIDAsString(fp_full)

        fp.SetParent(board)
        fp.SetReference(ref)
        fp.SetValue(val)

        # Asignar modelo 3D local si fue especificado en `custom_3d_models`
        if custom_3d_models and ref in custom_3d_models:
            fp.Models().clear()
            m3d = pcbnew.FP_3DMODEL()
            m3d.m_Filename = custom_3d_models[ref]
            m3d.m_Scale = pcbnew.VECTOR3D(1.0, 1.0, 1.0)
            m3d.m_Offset = pcbnew.VECTOR3D(0.0, 0.0, 0.0)
            m3d.m_Rotation = pcbnew.VECTOR3D(0.0, 0.0, 0.0)
            fp.Add3DModel(m3d)

        flip_to_bcu = False
        if ref in placement_plan:
            entry = placement_plan[ref]
            dx, dy, rot = float(entry[0]), float(entry[1]), float(entry[2])
            if len(entry) >= 4:
                flip_to_bcu = bool(entry[3])
        else:
            dx, dy, rot = auto_x, 11.0, 0.0
            auto_x += 4.0

        pos_vec = pt_mm(origin_x + dx, origin_y + dy)
        fp.SetPosition(pos_vec)
        board.Add(fp)

        if flip_to_bcu:
            fp.Flip(pos_vec, False)
        fp.SetOrientationDegrees(rot)

        # Aplicar unión térmica sólida (ZONE_CONNECTION_FULL) a los pads de potencia especificados
        for s_ref, s_pin, s_min_mm in solid_pad_rules:
            if s_ref == ref:
                for pad in fp.Pads():
                    if pad.GetNumber() == s_pin:
                        max_dim = max(nm_to_mm(pad.GetSize().x), nm_to_mm(pad.GetSize().y))
                        if max_dim >= s_min_mm - 1e-4:
                            pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)

        # Posicionar textos de referencia en serigrafía fuera de los pads para evitar warnings DRC
        ref_item = fp.Reference()
        val_item = fp.Value()
        val_item.SetVisible(False)  # En PCBs reales los valores van en F.Fab, no en F.SilkS
        ref_item.SetTextSize(pt_mm(0.8, 0.8))
        ref_item.SetTextThickness(mm_to_nm(0.12))
        ref_item.SetTextAngleDegrees(0.0)

        if ref.startswith("H"):
            ref_item.SetVisible(False)
        elif ref in active_ref_offsets:
            ox_lbl, oy_lbl = active_ref_offsets[ref]
            if ox_lbl is None or oy_lbl is None:
                ref_item.SetVisible(False)
            else:
                ref_item.SetPosition(pt_mm(origin_x + dx + ox_lbl, origin_y + dy + oy_lbl))

    if used_local_libs:
        ensure_project_fp_lib_table(paths["project_dir"], used_local_libs)

    # 3. Crear redes (NETINFO_ITEM) y asociar cada pad
    cnct = board.GetConnectivity()
    net_items: Dict[str, pcbnew.NETINFO_ITEM] = {}
    for net in nets:
        net_name = net["name"]
        ni = pcbnew.NETINFO_ITEM(board, net_name)
        board.Add(ni)
        net_items[net_name] = ni

        for ref, pin_num in net["nodes"]:
            fp = board.FindFootprintByReference(ref)
            if not fp:
                continue
            for pad in fp.Pads():
                if pad.GetNumber() == str(pin_num):
                    pad.SetNet(ni)
                    cnct.Add(pad)

    board.BuildListOfNets()
    # 3b. Registrar ventanas sin cobre en F.Cu (ej. placa CNC 51.0 x 52.5 mm con máscara sin cobre en el centro)
    active_fcu_no_copper_rects: List[Tuple[float, float, float, float]] = []
    if carvera_51x52_5_blank:
        active_fcu_no_copper_rects.append(CARVERA_51X52_5_FCU_NO_COPPER_RECT_MM)
    if fcu_no_copper_rects_mm:
        for r_box in fcu_no_copper_rects_mm:
            if r_box not in active_fcu_no_copper_rects:
                active_fcu_no_copper_rects.append(tuple(float(v) for v in r_box))  # type: ignore[arg-type]

    for r_box in active_fcu_no_copper_rects:
        add_fcu_no_copper_keepout(board, origin_x, origin_y, rect_mm=r_box, draw_user_guide=True)

    cnct.RecalculateRatsnest()

    # 4. Exportar Specctra DSN (antes de enrutar) para compatibilidad con Freerouting externo
    dsn_file = str(paths["dsn"])
    pcbnew.ExportSpecctraDSN(board, dsn_file)

    # 5. Materializar pistas manuales pre-enrutadas opcionales y ejecutar Autorouter A*
    active_layers = [pcbnew.B_Cu] if single_layer_cnc else [pcbnew.F_Cu, pcbnew.B_Cu]

    if manual_tracks:
        for m_net, m_width, m_layer, m_pts in manual_tracks:
            if m_net not in net_items or len(m_pts) < 2:
                continue
            ni = net_items[m_net]
            if m_layer in (pcbnew.F_Cu, pcbnew.B_Cu):
                layer_id = m_layer
            else:
                layer_id = active_layers[int(m_layer)] if int(m_layer) < len(active_layers) else active_layers[0]
            for idx_pt in range(len(m_pts) - 1):
                px1, py1 = m_pts[idx_pt]
                px2, py2 = m_pts[idx_pt + 1]
                if math.hypot(px2 - px1, py2 - py1) < 1e-4:
                    continue
                trk = pcbnew.PCB_TRACK(board)
                trk.SetStart(pt_mm(origin_x + px1, origin_y + py1))
                trk.SetEnd(pt_mm(origin_x + px2, origin_y + py2))
                trk.SetWidth(mm_to_nm(m_width))
                trk.SetLayer(layer_id)
                trk.SetNet(ni)
                board.Add(trk)

    eff_edge_margin = inner_keepout_margin_mm if (inner_keepout_margin_mm is not None and inner_keepout_margin_mm > 0.4) else 0.4
    router = MultiLayerAStarRouter(
        board=board,
        origin_x_mm=origin_x,
        origin_y_mm=origin_y,
        width_mm=board_w,
        height_mm=board_h,
        grid_mm=grid_mm,
        clearance_mm=clearance_mm,
        layers=active_layers,
        edge_margin_mm=eff_edge_margin,
    )

    # Orden de ruteo: primero potencia crítica, luego señales, luego GND.
    # Soporta tuplas de 3 elementos `(net, width, pref_layer)` o 4 elementos `(net, width, pref_layer, neck_down_width)`
    if routing_rules is None:
        routing_rules = [
            ("VIN", 0.6, 0),    # Pista de entrada de potencia: 0.6 mm en F.Cu
            ("+3V3", 0.6, 0),   # Pista de salida regulada 3.3V: 0.6 mm en F.Cu
            ("LED_A", 0.3, 0),  # Señal de ánodo del LED: 0.3 mm en F.Cu
            ("GND", 0.5, 1),    # Retorno de tierra + plano sólido en B.Cu
        ]
    for rule in routing_rules:
        net_name = str(rule[0])
        width_mm = float(rule[1])
        pref_layer = int(rule[2])
        neck_w = float(rule[3]) if len(rule) >= 4 and rule[3] is not None else None
        neck_r = float(rule[4]) if len(rule) >= 5 and rule[4] is not None else 2.6
        if net_name in net_items:
            eff_layer = 0 if single_layer_cnc else pref_layer
            router.route_net(
                net_name=net_name,
                track_width_mm=width_mm,
                via_diam_mm=0.8,
                via_drill_mm=0.4,
                preferred_layer_idx=eff_layer,
                neck_down_width_mm=neck_w,
                neck_down_radius_mm=neck_r,
            )

    # 5b. Etiquetas grabadas en cobre dentro de ventanas de exclusión (Rule Area Keepout) antes de llenar planos
    if copper_text_labels:
        for entry in copper_text_labels:
            t_str = str(entry[0])
            cx, cy = float(entry[1]), float(entry[2])
            bw, bh = float(entry[3]), float(entry[4])
            fsz = float(entry[5]) if len(entry) >= 6 else 1.0
            fth = float(entry[6]) if len(entry) >= 7 else 0.20
            l_id = int(entry[7]) if len(entry) >= 8 else pcbnew.B_Cu

            ko = pcbnew.ZONE(board)
            ko.SetIsRuleArea(True)
            ko.SetDoNotAllowZoneFills(True)
            ko.SetDoNotAllowTracks(False)
            ko.SetDoNotAllowVias(False)
            ko.SetDoNotAllowPads(False)
            ko.SetLayer(l_id)
            kpoly = ko.Outline()
            kidx = kpoly.NewOutline()
            kx1, ky1 = origin_x + cx - bw / 2.0, origin_y + cy - bh / 2.0
            kx2, ky2 = origin_x + cx + bw / 2.0, origin_y + cy + bh / 2.0
            for vx, vy in [(kx1, ky1), (kx2, ky1), (kx2, ky2), (kx1, ky2)]:
                kpoly.Append(mm_to_nm(vx), mm_to_nm(vy), kidx)
            board.Add(ko)

            ctxt = pcbnew.PCB_TEXT(board)
            ctxt.SetText(t_str)
            ctxt.SetLayer(l_id)
            if l_id == pcbnew.B_Cu:
                ctxt.SetMirrored(True)
            ctxt.SetPosition(pt_mm(origin_x + cx, origin_y + cy))
            ctxt.SetTextSize(pt_mm(fsz, fsz))
            ctxt.SetTextThickness(mm_to_nm(fth))
            board.Add(ctxt)

    # 6. Añadir vías de cosido (solo en modo multicapa) y planos de tierra
    if "GND" in net_items:
        gnd_net = net_items["GND"]
        if not single_layer_cnc:
            if stitching_coords is None:
                stitching_coords = [
                    (9.5, 6.5),
                    (16.0, 6.5),
                    (23.0, 6.5),
                    (29.5, 6.5),
                    (9.5, 17.5),
                    (16.0, 17.5),
                    (23.0, 17.5),
                ]
            gnd_blocked = router._build_blocked_grid("GND", 0.8)
            for svx, svy in stitching_coords:
                sc, sr = router.mm_to_cell(origin_x + svx, origin_y + svy)
                if gnd_blocked[0][sc][sr] or gnd_blocked[1][sc][sr]:
                    continue
                in_via_ko = False
                for zone in board.Zones():
                    if zone.GetIsRuleArea() and zone.GetDoNotAllowVias():
                        bb = zone.GetBoundingBox()
                        if (
                            nm_to_mm(bb.GetLeft()) - 0.65 <= origin_x + svx <= nm_to_mm(bb.GetRight()) + 0.65
                            and nm_to_mm(bb.GetTop()) - 0.65 <= origin_y + svy <= nm_to_mm(bb.GetBottom()) + 0.65
                        ):
                            in_via_ko = True
                            break
                if in_via_ko:
                    continue
                svia = pcbnew.PCB_VIA(board)
                svia.SetPosition(pt_mm(origin_x + svx, origin_y + svy))
                svia.SetWidth(mm_to_nm(0.8))
                svia.SetDrill(mm_to_nm(0.4))
                svia.SetNet(gnd_net)
                board.Add(svia)

        zones_to_fill = pcbnew.ZONES()
        zone_margin = inner_keepout_margin_mm if (inner_keepout_margin_mm is not None and inner_keepout_margin_mm > 0.5) else 0.5
        zx1, zy1 = origin_x + zone_margin, origin_y + zone_margin
        zx2, zy2 = origin_x + board_w - zone_margin, origin_y + board_h - zone_margin

        pour_specs: List[Tuple[int, float]] = []
        if single_layer_cnc:
            pour_specs.append((pcbnew.B_Cu, zone_clearance_mm))
            if top_antipad_zone_clearance_mm is not None and top_antipad_zone_clearance_mm > 0:
                pour_specs.append((pcbnew.F_Cu, float(top_antipad_zone_clearance_mm)))
        else:
            pour_specs.append((pcbnew.B_Cu, zone_clearance_mm))
            pour_specs.append((pcbnew.F_Cu, zone_clearance_mm))

        spoke_w = 0.65 if single_layer_cnc else 0.4

        for layer_id, z_clr in pour_specs:
            thermal_gap = max(0.3, z_clr)
            zone = pcbnew.ZONE(board)
            zone.SetNet(gnd_net)
            zone.SetLayer(layer_id)
            zone.SetLocalClearance(mm_to_nm(z_clr))
            zone.SetMinThickness(mm_to_nm(0.35 if single_layer_cnc else 0.25))
            zone.SetThermalReliefGap(mm_to_nm(thermal_gap))
            zone.SetThermalReliefSpokeWidth(mm_to_nm(spoke_w))
            poly = zone.Outline()
            outline_idx = poly.NewOutline()
            for vx, vy in [(zx1, zy1), (zx2, zy1), (zx2, zy2), (zx1, zy2)]:
                poly.Append(mm_to_nm(vx), mm_to_nm(vy), outline_idx)
            board.Add(zone)
            zones_to_fill.append(zone)

        filler = pcbnew.ZONE_FILLER(board)
        filler.Fill(zones_to_fill)

    # 7. Añadir leyendas y marcadores de polaridad en serigrafía frontal (F.SilkS) e inferior opcional (B.SilkS)
    if silk_labels is None:
        silk_labels = [
            ("LDO 3.3V AMS1117 - PCB-as-Code", board_w / 2.0, 2.2, 1.0, 0.15),
            ("-", 1.8, 9.73, 0.8, 0.15),
            ("+", 1.8, 12.27, 0.8, 0.15),
            ("+", 36.6, 9.73, 0.8, 0.15),
            ("-", 36.6, 12.27, 0.8, 0.15),
        ]
    for text_str, lx, ly, sz, thick in silk_labels:
        txt = pcbnew.PCB_TEXT(board)
        txt.SetText(text_str)
        txt.SetLayer(pcbnew.F_SilkS)
        txt.SetPosition(pt_mm(origin_x + lx, origin_y + ly))
        txt.SetTextSize(pt_mm(sz, sz))
        txt.SetTextThickness(mm_to_nm(thick))
        board.Add(txt)

    if bsilk_labels:
        for text_str, lx, ly, sz, thick in bsilk_labels:
            btxt = pcbnew.PCB_TEXT(board)
            btxt.SetText(text_str)
            btxt.SetLayer(pcbnew.B_SilkS)
            btxt.SetMirrored(True)
            btxt.SetPosition(pt_mm(origin_x + lx, origin_y + ly))
            btxt.SetTextSize(pt_mm(sz, sz))
            btxt.SetTextThickness(mm_to_nm(thick))
            board.Add(btxt)

    cnct.RecalculateRatsnest()

    for r_box in active_fcu_no_copper_rects:
        ko_issues = validate_fcu_no_copper_keepout(board, origin_x, origin_y, rect_mm=r_box, pad_margin_mm=0.0)
        if ko_issues:
            raise RuntimeError(
                "Violaciones de ventana sin cobre en F.Cu detectadas:\n  - " + "\n  - ".join(ko_issues)
            )

    # 8. Generar Esquemático KiCad (.kicad_sch + .kicad_pro + PDF/SVG) y Diagrama Visual de Conexiones
    import builtins
    from pcb_diagrams import generate_clean_kicad_schematic, generate_connection_diagram_and_docs

    sch_info = {}
    skidl_circ = getattr(builtins, "default_circuit", None)
    if skidl_circ is not None and len(getattr(skidl_circ, "parts", [])) > 0:
        sch_info = generate_clean_kicad_schematic(
            skidl_circuit=skidl_circ,
            project_dir=paths["project_dir"],
            previews_dir=paths["previews_dir"],
            project_name=project_name,
            title=f"Esquematico {project_name} - PCB-as-Code",
        )

    conn_info = generate_connection_diagram_and_docs(
        components=components,
        nets=nets,
        project_dir=paths["project_dir"],
        previews_dir=paths["previews_dir"],
        project_name=project_name,
        title="Diagrama de Conexiones y Buses Eléctricos",
    )

    # 9. Guardar archivo .kicad_pcb dentro de output/<project_name>/
    out_pcb = paths["pcb"]
    pcbnew.SaveBoard(str(out_pcb), board)

    # 10. Ejecutar validación DRC y exportaciones de manufactura con kicad-cli
    drc_json = paths["drc_json"]
    gerber_path = paths["gerbers_dir"]
    pos_csv = paths["pos_csv"]
    svg_out = paths["svg"]
    render_top = paths["render_top"]
    render_bottom = paths["render_bottom"]
    step_out = paths["step"]

    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "drc",
            "--output",
            str(drc_json),
            "--format",
            "json",
            "--severity-all",
            str(out_pcb),
        ],
        check=True,
    )

    # Exportar Gerbers
    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "export",
            "gerbers",
            "--output",
            str(gerber_path),
            "--layers",
            "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts",
            "--use-drill-file-origin",
            str(out_pcb),
        ],
        check=True,
    )

    # Exportar Excellon Drill + Mapa PDF
    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "export",
            "drill",
            "--output",
            str(gerber_path),
            "--format",
            "excellon",
            "--excellon-units",
            "mm",
            "--generate-map",
            "--map-format",
            "pdf",
            str(out_pcb),
        ],
        check=True,
    )

    # Exportar archivo Pick & Place (POS)
    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "export",
            "pos",
            "--output",
            str(pos_csv),
            "--format",
            "csv",
            "--units",
            "mm",
            "--side",
            "both",
            str(out_pcb),
        ],
        check=True,
    )

    # Exportar SVG de inspección visual
    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "export",
            "svg",
            "--output",
            str(svg_out),
            "--layers",
            "F.Cu,B.Cu,F.SilkS,Edge.Cuts",
            "--mode-single",
            "--page-size-mode",
            "2",
            str(out_pcb),
        ],
        check=True,
    )

    # Exportar renders 3D (Top y Bottom) en PNG y opcionalmente vistas isométricas
    for side, out_img in [("top", render_top), ("bottom", render_bottom)]:
        subprocess.run(
            [
                "kicad-cli",
                "pcb",
                "render",
                "--output",
                str(out_img),
                "--side",
                side,
                "--width",
                "1400",
                "--height",
                "900",
                str(out_pcb),
            ],
            check=True,
        )

    iso_outputs: Dict[str, str] = {}
    if export_iso_renders:
        iso_top = paths["previews_dir"] / f"{project_name}_3d_iso_top.png"
        iso_bot = paths["previews_dir"] / f"{project_name}_3d_iso_bottom.png"
        for rot_str, out_img in [("-42,0,28", iso_top), ("138,0,28", iso_bot)]:
            subprocess.run(
                [
                    "kicad-cli",
                    "pcb",
                    "render",
                    "--output",
                    str(out_img),
                    "--rotate",
                    rot_str,
                    "--width",
                    "1600",
                    "--height",
                    "1200",
                    str(out_pcb),
                ],
                check=True,
            )
        iso_outputs["render_iso_top"] = str(iso_top)
        iso_outputs["render_iso_bottom"] = str(iso_bot)

    # Exportar modelo 3D STEP (incluyendo pistas, pads y zonas de cobre)
    models_3d_dir = Path(os.environ.get("KICAD10_3DMODEL_DIR", "/usr/share/kicad/3dmodels"))
    has_3d_models = models_3d_dir.is_dir() and any(models_3d_dir.iterdir())
    step_cmd = [
        "kicad-cli",
        "pcb",
        "export",
        "step",
        "--force",
        "--output",
        str(step_out),
        "--include-tracks",
        "--include-pads",
        "--include-zones",
    ]
    if has_3d_models:
        step_cmd.append("--subst-models")
    else:
        step_cmd.append("--no-components")
    step_cmd.append(str(out_pcb))
    subprocess.run(step_cmd, check=True)

    # Reubicar cualquier archivo temporal residual de SKiDL a logs/
    relocate_skidl_artifacts(paths["workspace_root"], paths["logs_dir"])

    result = {
        "project_dir": str(paths["project_dir"]),
        "netlist": str(net_file),
        "pcb": str(out_pcb),
        "dsn": dsn_file,
        "drc_json": str(drc_json),
        "gerbers_dir": str(gerber_path),
        "pos_csv": str(pos_csv),
        "svg": str(svg_out),
        "render_top": str(render_top),
        "render_bottom": str(render_bottom),
        "step": str(step_out),
    }
    result.update(iso_outputs)
    result.update(sch_info)
    result.update(conn_info)
    return result


if __name__ == "__main__":
    results = generate_and_route_pcb("test_board")
    drc_data = json.loads(Path(results["drc_json"]).read_text(encoding="utf-8"))
    print("Directorio del proyecto:", results["project_dir"])
    print("Placa generada y enrutada:", results["pcb"])
    print("Violaciones DRC:", len(drc_data.get("violations", [])))
    print("Pistas sin conectar (unconnected_items):", len(drc_data.get("unconnected_items", [])))
