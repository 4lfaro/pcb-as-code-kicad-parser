# Guía de Contribución

¡Gracias por tu interés en contribuir a **pcb-as-code-kicad-parser**!

## Cómo colaborar

1. Haz un **fork** del repositorio y crea una rama descriptiva desde `main`:
   ```bash
   git checkout -b feat/mi-mejora
   ```
2. Realiza tus cambios manteniendo el código limpio, tipado y documentado.
3. Ejecuta las pruebas unitarias antes de abrir un Pull Request:
   ```bash
   python3 -m unittest discover -s unit_tests -v
   ```
   Si tienes KiCad 10 instalado localmente, valida también la plantilla mínima:
   ```bash
   .venv/bin/python3 examples/minimal_ldo_example.py
   ```
4. Usa mensajes de commit siguiendo [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
5. Abre un **Pull Request** describiendo el problema resuelto y los resultados de validación (`unit_tests` y/o `DRC`).

## Reglas importantes

- No incluyas secretos, rutas personales absolutas ni archivos generados dentro de `output/`.
- No subas librerías propietarias, footprints ni modelos 3D con derechos de autor de terceros.
