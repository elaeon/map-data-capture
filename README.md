# Captura en mapa

Editor para registrar objetos visibles en la imagen satelital.
Cada clic guarda un punto en SQLite.

```bash
uv run main.py        # http://127.0.0.1:8000
uv run pytest
```

## Uso

- **Edición activada / desactivada**: con la edición desactivada el mapa es de solo consulta
  (no captura, no mueve ni borra puntos, no edita notas).
- **Clic** en el mapa: guarda un punto del tipo seleccionado (desde zoom 17).
- **Ctrl+Z** o "Deshacer": elimina la última captura.
- **Arrastrar** un punto: corrige su posición.
- **Clic en un punto**: nota, Street View y borrar.
- **Tecla G** o "Google Maps": abre la misma vista en Google Maps, en otra ventana.
- **Selector superior**: cambia de tipo o crea uno nuevo.
- **Control de capas** (arriba a la derecha): dos fechas de imagen satelital, OpenStreetMap y nombres de calles.

## Datos

Se guardan en `data/capture.db`, tabla `points`:
`id, kind, lat, lng, note, map, zoom, created_at` (UTC).

`map` indica sobre qué imagen se capturó: las dos imágenes satelitales pueden estar
desfasadas entre sí algunos metros.

## Exportar e importar (Parquet o CSV)

```bash
uv run scripts/points.py --help
uv run scripts/points.py export [archivo] [--formato parquet|csv]  # por defecto data/points.<formato> (se reemplaza)
uv run scripts/points.py import archivo                 # agrega puntos, omite los que ya existen
uv run scripts/points.py import archivo --reemplazar    # restaura un respaldo: borra la base y conserva los ids
```

- Sin `--formato`, se usa la extensión del archivo (`.csv` o `.parquet`); con otra extensión o sin archivo, Parquet.
- `import` reconoce si el archivo es Parquet o CSV por su contenido, sin importar la extensión.
  Acepta archivos con el formato de `export`; si alguna fila es inválida no importa nada.
- El CSV va en UTF-8 con BOM, para que Excel muestre bien los acentos, y las fechas como
  `2025-02-24T10:00:00Z` (UTC). Si al editarlo cambias ese formato, `import` rechaza esas filas.

`CAPTURE_DB` y `PORT` cambian la ruta de la base y el puerto.
