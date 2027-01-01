# Captura en mapa

Editor para registrar objetos visibles en la imagen satelital.
Cada clic guarda un punto en SQLite.

```bash
uv run main.py        # http://127.0.0.1:8000
uv run pytest
```

## Uso

- **Edición activada / desactivada**: con la edición desactivada el mapa es de solo consulta
  (no captura, no mueve ni borra puntos, no edita notas ni zonas o tramos).
- **Modos** (teclas 1, 2 y 3): Puntos, Zonas y Tramos. Zonas y tramos se guardan por tipo:
  lo revisado buscando topes no cuenta como revisado para baches.
- **Puntos — clic** en el mapa: guarda un punto del tipo seleccionado (desde zoom 17).
- **Ctrl+Z** o "Deshacer": elimina la última captura.
- **Arrastrar** un punto: corrige su posición.
- **Clic en un punto**: nota, Street View y borrar.
- **Zonas — clic** en una celda (hexágonos de ~0.1 km², desde zoom 15): revisada (verde) →
  no concluyente (naranja) → pendiente. Para colonias con estructura sencilla.
- **Tramos — clic** a lo largo de una calle: traza lo revisado. Enter o doble clic termina,
  Esc cancela, Retroceso quita el último punto. Clic en un tramo: cambiar su estado o borrarlo.
  Para avenidas, carreteras y colonias irregulares.
- **Indicador** del panel: puntos, km² de zonas revisadas y km de tramos revisados del tipo
  actual. Lo no concluyente no cuenta.
- **Tecla G** o "Google Maps": abre la misma vista en Google Maps, en otra ventana.
- **Selector superior**: cambia de tipo o crea uno nuevo.
- **Control de capas** (arriba a la derecha): dos fechas de imagen satelital, OpenStreetMap y nombres de calles.

## Datos

Se guardan en `data/capture.db`:

- `points`: `id, kind, lat, lng, note, map, zoom, created_at` (UTC).
- `coverage_cells`: zonas revisadas, `kind, cell, status, map, reviewed_at`. `cell` es un índice
  [H3](https://h3geo.org) de resolución 9; una celda sin fila está pendiente.
- `coverage_lines`: tramos revisados, `id, kind, status, geometry, length_m, map, reviewed_at`.
  `geometry` es un `LineString` GeoJSON.

`status` es `reviewed` (revisada) o `unclear` (la imagen no permitió decidir).

`map` indica sobre qué imagen se capturó o revisó: las dos imágenes satelitales pueden estar
desfasadas entre sí algunos metros.

## Exportar e importar (Parquet o CSV)

```bash
uv run scripts/points.py --help
uv run scripts/points.py export [archivo] [--formato parquet|csv]  # por defecto data/points.<formato> (se reemplaza)
uv run scripts/points.py import archivo                 # agrega puntos, omite los que ya existen
uv run scripts/points.py import archivo --reemplazar    # restaura un respaldo: borra la base y conserva los ids
```

- Solo exporta e importa puntos; las zonas y tramos revisados se quedan en la base.
- Sin `--formato`, se usa la extensión del archivo (`.csv` o `.parquet`); con otra extensión o sin archivo, Parquet.
- `import` reconoce si el archivo es Parquet o CSV por su contenido, sin importar la extensión.
  Acepta archivos con el formato de `export`; si alguna fila es inválida no importa nada.
- El CSV va en UTF-8 con BOM, para que Excel muestre bien los acentos, y las fechas como
  `2025-02-24T10:00:00Z` (UTC). Si al editarlo cambias ese formato, `import` rechaza esas filas.

`CAPTURE_DB` y `PORT` cambian la ruta de la base y el puerto.
