# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato sigue las recomendaciones de [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado semántico ([SemVer](https://semver.org/)).

## [1.1.0] - 2026-12-03

### Añadido
- Documentación completa del flujo **IA Agéntica Prompt-to-PCB** (Antigravity y otros agentes con acceso a workspace), ciclo cerrado de autocorrección `ERC/DRC` e inspección visual multimodal.
- Galería visual de capacidades en `docs/images/`.
- Suite de pruebas unitarias ligeras en `unit_tests/` ejecutable sin instalación completa de KiCad.
- Integración continua (CI) con GitHub Actions en `.github/workflows/ci.yml` (Python 3.11, 3.12 y 3.13).
- Guías de comunidad: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md` y licencia `MIT`.

## [1.0.0] - 2026-12-03

### Añadido
- Parser de netlist KiCad S-Expression (`parse_kicad_netlist`) y motor de autorouting `A*` multicapa (`MultiLayerAStarRouter`) en `pcb_autoroute.py`.
- Generador de esquemáticos nativos KiCad 10 (`.kicad_sch` / `.kicad_pro`), diagramas de buses PNG y tablas de pinout en `pcb_diagrams.py`.
- Soporte avanzado para manufactura CNC (`single_layer_cnc`, `allowed_drill_sizes_mm`, `solid_zone_pads`, `manual_tracks`, *neck-down*, keepouts en `F.Cu` y validación geométrica).
- Plantilla mínima reproducible en `examples/minimal_ldo_example.py`, `requirements.txt`, `.env.example` y `.skidlcfg`.
