# PCB-as-Code: Motor Prompt-to-PCB para IA Agéntica (KiCad 10 + SKiDL + `pcbnew`)

[![CI](https://github.com/4lfaro/pcb-as-code-kicad-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/4lfaro/pcb-as-code-kicad-parser/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)](requirements.txt)
[![KiCad](https://img.shields.io/badge/KiCad-10.x-314cb0.svg)](https://www.kicad.org/)

Motor y parser en Python diseñado para trabajar junto con **IA agéntica basada en entorno de trabajo** (como **Google Antigravity**, Claude Code, Cursor, Windsurf, Cline u otros agentes con acceso a terminal, archivos y visión) y llevar un diseño electrónico **desde un prompt en lenguaje natural hasta una PCB validada y lista para manufactura**.

En lugar de que el modelo genere archivos `.kicad_pcb` a ciegas (propensos a errores de sintaxis, colisiones o pistas sin conectar), este repositorio actúa como el **puente determinista y verificable** entre el agente de IA y **KiCad 10**: el agente escribe código Python/SKiDL de alto nivel, ejecuta el pipeline, interpreta reportes reales de `ERC` y `DRC` (`kicad-cli`), inspecciona los renders 3D/2D generados e itera de forma autónoma hasta alcanzar **0 errores eléctricos y físicos**.

> Este repositorio contiene **únicamente el motor/parser y una plantilla mínima reproducible** (`examples/minimal_ldo_example.py`), sin incluir archivos fuente ni Gerbers de placas privadas.

---

## 1. Galería: Lo que se puede lograr de Prompt a PCB

Las siguientes capturas muestran resultados reales generados mediante el flujo **IA Agéntica + este motor** (ruteados, validados con `0` violaciones DRC y renderizados directamente desde KiCad 10):

| Placa LDO 3.3V SMD (2 capas) | Placa 100% THT para CNC (1 sola cara, 0 vías) | Etapa Driver Trifásica 24V (2 capas SMD + THT) |
| :---: | :---: | :---: |
| ![Ejemplo LDO 3.3V 2 capas](docs/images/example_ldo_3v3_2layer.png) | ![Ejemplo THT 1 cara CNC](docs/images/example_cnc_1layer_tht.png) | ![Ejemplo Driver 2 capas SMD y THT](docs/images/example_bldc_driver_2layer.png) |
| *Regulador lineal `AMS1117-3.3` con LED indicador.* | *emisor IR controlado por wifi, diseño optimizado para fresado CNC de 1 cara.* | *driver full bridge controlado por ESP8266.* |

---

## 2. Cómo Funciona el Flujo Agéntico (De Prompt a PCB Lista)

La clave fundamental del proyecto es combinar un **agente de IA con acceso al workspace local** (por ejemplo **Antigravity**) con un **entorno EDA 100% ejecutable por terminal**. Esto habilita un ciclo cerrado de ingeniería:

```mermaid
flowchart TD
    P["1. Prompt del Usuario<br/>(Requisitos eléctricos, mecánicos, fábrica o CNC)"] --> A["2. Agente de IA en Workspace<br/>(Antigravity u otra IA agéntica)"]
    A -->|"Consulta símbolos y footprints<br/>reales en KiCad 10"| B["3. Script PCB-as-Code<br/>(SKiDL + placement_plan + routing_rules)"]
    B -->|"ERC() + Netlist .net"| C["4. Parser & Motor A*<br/>(pcb_autoroute.py + pcb_diagrams.py)"]
    C --> D["5. Validación Determinista<br/>kicad-cli pcb drc --severity-all"]
    D -->|"¿Violaciones DRC o<br/>pistas sin conectar?"| E{"¿0 errores?"}
    E -->|"No: el agente lee drc_report.json<br/>y corrige placement/pistas"| B
    E -->|"Sí: 0 errores"| F["6. Inspección Visual Multimodal<br/>(Renders 3D Top/Bottom, SVG, Esquemático)"]
    F -->|"¿Mejoras de serigrafía<br/>o ergonomía?"| B
    F -->|"Aprobado"| G["7. Paquete Final Listo para Fabricar<br/>Gerbers, Drill, POS, STEP 3D, .kicad_pcb/.kicad_sch"]
```

### Etapas esenciales del ciclo

1. **Prompt con especificaciones claras**: El usuario describe qué debe hacer el circuito, voltajes/corrientes, componentes disponibles (SMD o THT), dimensiones de la placa y método de fabricación (fábrica estándar de 2 capas o fresado CNC de 1 cara).
2. **Verificación real de librerías**: Al operar dentro del workspace, el agente inspecciona directamente `/usr/share/kicad/symbols` y `/usr/share/kicad/footprints` para usar nombres exactos de símbolos, pines y huellas (o crea huellas `.pretty` y modelos VRML locales si el componente es especial).
3. **Generación de circuito y `ERC()`**: El agente escribe el circuito en `SKiDL`. Si falta una conexión de potencia o hay un pin incompatible, `ERC()` lo reporta inmediatamente antes de construir la PCB.
4. **Parseo, placement y autorouting `A*`**: [`pcb_autoroute.py`](pcb_autoroute.py) lee la netlist S-Expression (`.net`), instancia la placa en `pcbnew`, coloca los componentes, enruta con `MultiLayerAStarRouter` (o combina pistas manuales críticas + autorouting) y rellena planos de cobre `GND` con alivio térmico.
5. **Bucle de autocorrección con `DRC`**: El script invoca `kicad-cli pcb drc --severity-all` y guarda `drc_report.json`. El agente lee las coordenadas exactas de cualquier error (despeje, *courtyard*, serigrafía sobre máscara, cortos o pistas sin conectar) y ajusta el script automáticamente hasta llegar a **0 violaciones**.
6. **Inspección visual multimodal**: Gracias a que el pipeline genera renders 3D (`_3d_top.png`, `_3d_bottom.png`), `SVG` 2D y esquemático en `PDF/SVG`, el agente puede "ver" la placa terminada para validar legibilidad de etiquetas, polaridades y holgura mecánica antes de entregarla.

### Ejemplo de Prompt para pedirle una PCB a tu IA Agéntica

Una vez clonado y configurado el entorno, abre esta carpeta en **Antigravity** (o tu agente de código favorito) y utiliza una estructura de prompt como esta:

```text
Usa el motor PCB-as-Code de este repositorio (`pcb_autoroute.py` y `pcb_diagrams.py`)
para diseñar una PCB nueva llamada `mi_sensor_i2c`:

- Circuito: regulador LDO 3.3V (AMS1117-3.3), conector de entrada 5V/GND,
  header I2C de 4 pines (VCC, GND, SDA, SCL) con resistencias pull-up de 4.7k
  y LED indicador de encendido.
- Manufactura: 2 capas estándar (JLCPCB / PCBWay), componentes SMD 0805 y
  headers THT paso 2.54 mm, 4 agujeros de montaje M2 en las esquinas.
- Dimensiones: 40 x 25 mm.
- Requisitos: ejecuta el script completo, valida que `ERC()` y `kicad-cli pcb drc --severity-all`
  terminen con 0 violaciones y 0 elementos sin conectar, e inspecciona los renders 3D
  antes de finalizar.
```

---

## 3. Arquitectura y Estructura del Proyecto

```text
.
├── pcb_autoroute.py              # Parser de netlist (.net), motor A* multicapa, keepouts, planos y exportación kicad-cli
├── pcb_diagrams.py               # Generador de esquemático nativo (.kicad_sch/.kicad_pro), diagrama de buses PNG y tablas .md
├── .skidlcfg                     # Configuración de búsqueda de librerías de símbolos y footprints de KiCad 10 para SKiDL
├── requirements.txt              # Dependencias Python del motor
├── .env.example                  # Plantilla de variables de entorno para librerías oficiales de KiCad 10
├── .gitignore                    # Exclusión de entornos virtuales, secretos, temporales y salidas generadas
├── docs/
│   └── images/                   # Capturas 3D de demostración de capacidades del motor
└── examples/
    └── minimal_ldo_example.py    # Plantilla mínima reproducible (LDO 3.3V genérico) para validar el entorno y replicar diseños
```

> Al ejecutar cualquier script basado en el motor, todos los artefactos generados se almacenan automáticamente dentro de `output/<nombre_proyecto>/` (ignorado por Git) manteniendo limpia la raíz del repositorio:
> - `output/<proyecto>/<proyecto>.kicad_pro`, `.kicad_sch`, `.kicad_pcb`, `.net`, `_connections.md`
> - `output/<proyecto>/manufacturing/` (`gerbers/`, `pos_all.csv`, `<proyecto>.dsn`)
> - `output/<proyecto>/previews/` (`_schematic.pdf/svg`, `_connections.png`, `_3d_top.png`, `_3d_bottom.png`, `.svg`, `.step`)
> - `output/<proyecto>/logs/` (`drc_report.json`, `.erc`, `.log`, `_sklib.py`)

---

## 4. Requisitos y Stack Tecnológico

| Componente | Versión / Requisito | Rol en el sistema |
| :--- | :--- | :--- |
| **IA Agéntica con Workspace** | **Google Antigravity** (u otra IA agéntica con terminal/archivos/visión) | Traduce el prompt a código, consulta librerías, ejecuta scripts, lee `drc_report.json` e inspecciona renders |
| **KiCad** | `10.x` (probado en `10.0.8`) | Librerías oficiales de símbolos/footprints, API nativa `pcbnew` y CLI `kicad-cli` |
| **Python** | `3.11 – 3.13` (validado en CI; compatible en Linux con `3.14`) | Lenguaje base del parser y motor de ruteo |
| **SKiDL** | `>= 3.0.0` | Definición de circuitos en código, verificación `ERC()` y generación de `.net` |
| **simp_sexp** | `>= 0.3.2` | Parseo de archivos S-Expression de KiCad (`.net`) |
| **schematizer** | `>= 0.2.0` | Construcción de IR de esquemáticos para `.kicad_sch` |
| **Matplotlib / NumPy / Pillow** | Ver [`requirements.txt`](requirements.txt) | Renderizado de diagramas de buses y vistas previas 2D |
| **Freerouting** *(opcional)* | Externo (`.jar`) | Compatible vía exportación nativa Specctra `.dsn` / importación `.ses` |

---

## 5. Instalación y Configuración (Guía para Replicar)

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

### Paso 4. Abrir el workspace en tu IA Agéntica

Abre la carpeta del proyecto en **Antigravity** (o tu agente de código preferido), verifica que pueda ejecutar `.venv/bin/python3` y corre la plantilla mínima del siguiente paso para confirmar que el pipeline completo funciona de extremo a extremo.

---

## 6. Uso, API Principal y Plantilla Base

### Ejecutar la plantilla mínima de verificación

El repositorio incluye [`examples/minimal_ldo_example.py`](examples/minimal_ldo_example.py), un ejemplo autocontenido de un regulador lineal genérico de `3.3 V` (`AMS1117-3.3`) para probar que todo tu pipeline funciona de principio a fin:

```bash
.venv/bin/python3 examples/minimal_ldo_example.py
# O con un nombre de proyecto personalizado:
.venv/bin/python3 examples/minimal_ldo_example.py mi_primer_pcb
```

Al finalizar verás el resumen de validación `ERC()` y `DRC` (`0` violaciones, `0` elementos sin conectar) y todos los archivos listos dentro de `output/minimal_ldo_example/`.

### Patrón programático (base para tus propios scripts o para tu agente)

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

## 7. Pruebas Automatizadas, Estado y Limitaciones

### Ejecutar pruebas unitarias (sin instalar KiCad)

El repositorio incluye pruebas unitarias ligeras en [`unit_tests/`](unit_tests/test_parser_and_geometry.py) que validan el parser de netlist S-Expression, utilidades geométricas del autorouter, generadores VRML y compilación de sintaxis sin requerir una instalación local de KiCad (también ejecutadas automáticamente en [GitHub Actions](.github/workflows/ci.yml)):

```bash
python3 -m unittest discover -s unit_tests -v
```

### Estado actual y limitaciones conocidas

- **Estable**: Parseo de netlists KiCad (`.net`), autorouting `A*` de 1 y 2 capas con *neck-down*, planos `GND` con alivio térmico, keepouts en `F.Cu`, generación de esquemáticos `.kicad_sch`, validación `DRC` y exportación de Gerbers/Drill/POS/STEP/renders.
- **Limitaciones / Experimental**:
  - La generación física de `.kicad_pcb` y exportación CAM requiere **KiCad 10** instalado localmente con el módulo nativo `pcbnew` accesible para Python.
  - Diseños de muy alta densidad (>2 capas o BGA de paso fino) se benefician de exportar el `.dsn` generado y rutear con **Freerouting** externo.
  - El historial detallado de versiones se mantiene en [`CHANGELOG.md`](CHANGELOG.md).

---

## 8. Cómo Colaborar

Las contribuciones son bienvenidas. Consulta [`CONTRIBUTING.md`](CONTRIBUTING.md) para el flujo de desarrollo, ejecución de pruebas y convenciones de commits, así como nuestro [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md). Este proyecto se distribuye bajo licencia [`MIT`](LICENSE).

---

## 9. Aviso Legal y Marcas Registradas

Todas las marcas comerciales, nombres de productos, formatos y herramientas mencionados en este documento (incluyendo **KiCad**, **SKiDL**, **Python**, **Google Antigravity**, **Specctra** y **Freerouting**) pertenecen a sus respectivos titulares y se citan únicamente con fines descriptivos y de interoperabilidad técnica.

Este repositorio contiene exclusivamente **código fuente, imágenes de demostración y documentación de desarrollo propio** bajo principios de documentación de sala limpia (*clean-room*). No se redistribuyen librerías propietarias, modelos 3D con derechos reservados, binarios de terceros ni archivos de diseño privados; las librerías estándar de símbolos y huellas deben obtenerse directamente desde la instalación oficial de KiCad.
