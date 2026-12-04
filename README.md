# PCB-as-Code Parser & Autorouter Engine (KiCad 10 + SKiDL + `pcbnew`)

Motor y parser en Python para automatizar el flujo completo de diseño electrónico **PCB-as-Code**: desde la definición programática del circuito en `SKiDL` y el parseo de netlists S-Expression (`.net`), hasta la generación de esquemáticos nativos ordenados (`.kicad_sch`), emplazamiento automático o paramétrico, enrutamiento multicapa `A*` con evasión de obstáculos DRC, relleno de planos de cobre, validación `DRC` oficial con `kicad-cli` y exportación de paquetes listos para manufactura (`Gerbers`, `Excellon Drill`, `Pick & Place`, `STEP 3D`, `SVG` y renders `PNG`).

Este repositorio contiene **únicamente el motor/parser y una plantilla mínima reproducible** para que cualquier desarrollador o agente de IA pueda diseñar y fabricar sus propias PCBs mediante código.

---

## 1. Arquitectura y Estructura del Proyecto

### Flujo del Pipeline

```mermaid
flowchart LR
    A["Script de Circuito<br/>(SKiDL / Python)"] -->|ERC + Netlist| B["parse_kicad_netlist()<br/>(simp_sexp)"]
    B --> C["pcbnew.BOARD<br/>Contorno + Footprints + Redes"]
    C --> D["MultiLayerAStarRouter<br/>A* Octilinear + Neck-Down + Keepouts"]
    D --> E["ZONE_FILLER<br/>Planos GND + Antipads + Thermal Relief"]
    E --> F["kicad-cli pcb drc<br/>Validación DRC Oficial"]
    F --> G["Exportación CAM / 3D<br/>Gerbers, Drill, POS, STEP, Renders"]
    A --> H["pcb_diagrams.py<br/>.kicad_sch + PDF/SVG + Diagrama PNG + Pinout .md"]
```

### Estructura de Carpetas

```text
.
├── pcb_autoroute.py              # Parser de netlist (.net), motor A* multicapa, keepouts, planos y exportación kicad-cli
├── pcb_diagrams.py               # Generador de esquemático nativo (.kicad_sch/.kicad_pro), diagrama de buses PNG y tablas .md
├── .skidlcfg                     # Configuración de búsqueda de librerías de símbolos y footprints de KiCad 10 para SKiDL
├── requirements.txt              # Dependencias Python del motor
├── .env.example                  # Plantilla de variables de entorno para librerías oficiales de KiCad 10
├── .gitignore                    # Exclusión de entornos virtuales, secretos, temporales y salidas generadas
└── examples/
    └── minimal_ldo_example.py    # Plantilla mínima reproducible (LDO 3.3V genérico) para validar el entorno y replicar diseños
```

> Al ejecutar cualquier script basado en el motor, todos los artefactos generados se organizan automáticamente en `output/<nombre_proyecto>/` (ignorado por Git) manteniendo limpia la raíz del repositorio:
> - `output/<proyecto>/<proyecto>.kicad_pro`, `.kicad_sch`, `.kicad_pcb`, `.net`, `_connections.md`
> - `output/<proyecto>/manufacturing/` (`gerbers/`, `pos_all.csv`, `<proyecto>.dsn`)
> - `output/<proyecto>/previews/` (`_schematic.pdf/svg`, `_connections.png`, `_3d_top.png`, `_3d_bottom.png`, `.svg`, `.step`)
> - `output/<proyecto>/logs/` (`drc_report.json`, `.erc`, `.log`, `_sklib.py`)

---

## 2. Requisitos y Stack Tecnológico

| Componente | Versión / Requisito | Rol en el sistema |
| :--- | :--- | :--- |
| **KiCad** | `10.x` (probado en `10.0.8`) | Librerías oficiales de símbolos/footprints, API nativa `pcbnew` y CLI `kicad-cli` |
| **Python** | `3.11+` (probado en `3.14.10`) | Lenguaje base del parser y motor de ruteo |
| **SKiDL** | `>= 3.0.0` | Definición de circuitos en código, verificación `ERC()` y generación de `.net` |
| **simp_sexp** | `>= 0.3.2` | Parseo de archivos S-Expression de KiCad (`.net`) |
| **schematizer** | `>= 0.2.0` | Construcción de IR de esquemáticos para `.kicad_sch` |
| **Matplotlib / NumPy / Pillow** | Ver `requirements.txt` | Renderizado de diagramas de buses y vistas previas 2D |
| **Freerouting** *(opcional)* | Externo (`.jar`) | Compatible vía exportación nativa Specctra `.dsn` / importación `.ses` |

---

## 3. Instalación y Configuración (Guía para Replicar)

### Paso 1. Instalar KiCad 10 oficial

Instala **KiCad 10** desde los repositorios oficiales de tu sistema operativo o desde [kicad.org](https://www.kicad.org/), asegurándote de incluir las librerías estándar de símbolos y footprints y el soporte de Python (`pcbnew`).

Verifica que `kicad-cli` esté disponible en tu terminal:

```bash
kicad-cli --version
```

### Paso 2. Clonar el repositorio y crear el entorno virtual

Como el módulo `pcbnew` viene compilado con la instalación de KiCad del sistema, la forma más sencilla y portable en Linux de hacerlo accesible dentro del entorno virtual es crear el `venv` con `--system-site-packages`:

```bash
git clone <URL_DEL_REPOSITORIO>
cd <CARPETA_DEL_REPOSITORIO>

python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

Verifica que `pcbnew` y `skidl` se importan correctamente desde el entorno virtual:

```bash
.venv/bin/python3 -c "import pcbnew, skidl; print('pcbnew:', pcbnew.Version(), '| skidl:', skidl.__version__)"
```

### Paso 3. Configurar variables de entorno y librerías

Copia el archivo de ejemplo y ajusta las rutas si tu instalación de KiCad usa directorios distintos a `/usr/share/kicad/`:

```bash
cp .env.example .env
```

Si tus símbolos o footprints están en otra ruta (por ejemplo en macOS o Windows), actualiza también las rutas dentro de [`.skidlcfg`](.skidlcfg).

---

## 4. Uso, API Principal y Cómo Basarte en Este Motor

### Ejecutar la plantilla mínima de verificación

El repositorio incluye [`examples/minimal_ldo_example.py`](examples/minimal_ldo_example.py), un ejemplo autocontenido de un regulador lineal genérico de `3.3 V` (`AMS1117-3.3`) para probar que todo tu pipeline funciona de principio a fin:

```bash
.venv/bin/python3 examples/minimal_ldo_example.py
# O con un nombre de proyecto personalizado:
.venv/bin/python3 examples/minimal_ldo_example.py mi_primer_pcb
```

Al finalizar verás el resumen de validación `ERC()` y `DRC` (`0` violaciones, `0` elementos sin conectar) y todos los archivos listos dentro de `output/minimal_ldo_example/`.

### Cómo crear tu propia PCB a partir del parser

Para diseñar cualquier placa nueva, crea un script Python siguiendo este patrón de 3 pasos:

1. **Definir el circuito en SKiDL** (`Part`, `Net`, conexiones con `+=`), ejecutar `ERC()` y exportar la netlist con `generate_netlist()`.
2. **Definir tus reglas físicas** (`board_size`, `placement_plan`, `routing_rules`, `silk_labels`, márgenes o zonas prohibidas).
3. **Invocar [`generate_and_route_pcb()`](pcb_autoroute.py)** para construir la placa, rutear, rellenar planos, validar DRC y exportar manufactura.

```python
from pcb_autoroute import generate_and_route_pcb

results = generate_and_route_pcb(
    project_name="mi_placa",
    netlist_path="output/mi_placa/mi_placa.net",
    board_size=(40.0, 25.0),
    placement_plan={
        # ref: (x_mm, y_mm, rot_deg) o (x_mm, y_mm, rot_deg, flip_to_bcu)
        "J1": (4.5, 12.5, 180.0),
        "U1": (20.0, 12.5, 0.0),
        "J2": (35.5, 12.5, 0.0),
    },
    routing_rules=[
        # (net_name, width_mm, pref_layer_idx[, neck_down_width_mm[, neck_down_radius_mm]])
        ("VIN", 0.8, 0, 0.4),
        ("+3V3", 0.8, 0),
        ("GND", 0.6, 1),
    ],
    grid_mm=0.25,
    clearance_mm=0.25,
)
```

### Capacidades Principales del Parser y Motor

- **Parser de Netlist (`parse_kicad_netlist`)**: Extrae componentes (`ref`, `value`, `footprint`) y redes (`name`, `nodes`) desde `.net` en formato KiCad usando `simp_sexp`.
- **Autorouter `A*` Multicapa (`MultiLayerAStarRouter`)**:
  - Rejilla 2D/Multicapa (`F.Cu` y `B.Cu`) con movimientos octilineares (`0°/45°/90°`) e inflación automática de obstáculos según `width/2 + clearance`.
  - Soporte nativo de **neck-down automático** para salir con pista fina desde pines de paso reducido y ensanchar al bus principal.
  - Respeto automático de pistas manuales previas (`manual_tracks`) y zonas de exclusión (`Rule Areas` / `Keepout Zones`).
- **Soporte CNC de 1 cara y mixto (`SMD + THT`)**:
  - Modo `single_layer_cnc=True` (ruteo 100% en `B.Cu` con `0` vías), ajuste automático de brocas (`allowed_drill_sizes_mm`), márgenes de sujeción (`inner_keepout_margin_mm`), montaje invertido a `B.Cu`, conexión térmica sólida (`solid_zone_pads`), antipads en `F.Cu` (`top_antipad_zone_clearance_mm`) y grabado de texto en cobre (`copper_text_labels`).
  - Helpers de zonas sin cobre (`add_fcu_no_copper_keepout`, `validate_fcu_no_copper_keepout`, `rect_from_bottom_left_mm`) para sustratos con regiones restringidas.
- **Librerías locales y modelos 3D ligeros**: Resolución automática de carpetas `.pretty` locales (`resolve_footprint_lib_dir`, `ensure_project_fp_lib_table`) y generadores VRML 2.0 integrados (`vrml_box`, `vrml_cyl_mesh`).
- **Generación de esquemáticos y diagramas (`pcb_diagrams.py`)**:
  - `generate_clean_kicad_schematic()`: Crea `.kicad_sch` y `.kicad_pro` nativos de KiCad 10 ordenados en cuadrícula y exporta `PDF` y `SVG`.
  - `generate_connection_diagram_and_docs()`: Produce un diagrama visual de buses a color (`PNG` 300 DPI) y una guía documental de conexiones pin a pin en Markdown.
- **Integración opcional con Freerouting**: Cada ejecución exporta `manufacturing/<proyecto>.dsn` para enrutado externo y reimportación `.ses` vía `pcbnew.ImportSpecctraSES()`.

---

## 5. Estado del Proyecto e Historial de Cambios

- **v1.0.0**
  - Implementación del parser de netlist KiCad (`.net`) y motor de autorouting `A*` multicapa en [`pcb_autoroute.py`](pcb_autoroute.py).
  - Implementación del generador de esquemáticos nativos KiCad 10, diagramas de buses y tablas de pinout en [`pcb_diagrams.py`](pcb_diagrams.py).
  - Soporte avanzado para manufactura CNC (`single_layer_cnc`, `allowed_drill_sizes_mm`, `solid_zone_pads`, `manual_tracks`, *neck-down*, keepouts de cobre en `F.Cu` y validación geométrica automática).
  - Incorporación de plantilla mínima reproducible en [`examples/minimal_ldo_example.py`](examples/minimal_ldo_example.py), `requirements.txt` y `.env.example`.

---

## 6. Aviso Legal y Marcas Registradas

Todas las marcas comerciales, nombres de productos, formatos y herramientas mencionados en este documento (incluyendo **KiCad**, **SKiDL**, **Python**, **Specctra** y **Freerouting**) pertenecen a sus respectivos titulares y se citan únicamente con fines descriptivos y de interoperabilidad técnica.

Este repositorio contiene exclusivamente **código fuente y documentación de desarrollo propio** bajo principios de documentación de sala limpia (*clean-room*). No se redistribuyen librerías propietarias, modelos 3D con derechos reservados, binarios de terceros ni archivos de diseño privados; las librerías estándar de símbolos y huellas deben obtenerse directamente desde la instalación oficial de KiCad.
