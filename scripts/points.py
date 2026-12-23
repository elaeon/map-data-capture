"""Exporta e importa los puntos guardados en formato Parquet o CSV."""

import argparse
import sqlite3
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import main  # noqa: E402

SCHEMA = {
    "id": pl.Int64,
    "kind": pl.String,
    "lat": pl.Float64,
    "lng": pl.Float64,
    "note": pl.String,
    "map": pl.String,
    "zoom": pl.Int64,
    "created_at": pl.Datetime("us", "UTC"),
}
DATE_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
FORMATS = ("parquet", "csv")
PARQUET_MAGIC = b"PAR1"


def default_file(fmt: str) -> Path:
    return main.DB_PATH.with_name(f"points.{fmt}")


def export(out: Path, fmt: str = "parquet") -> int:
    # Read-only: a missing database is an error instead of being created empty.
    db = sqlite3.connect(f"{main.DB_PATH.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = db.execute(f"SELECT {', '.join(SCHEMA)} FROM points ORDER BY id").fetchall()
    finally:
        db.close()
    df = pl.DataFrame(rows, schema=SCHEMA | {"created_at": pl.String}, orient="row")
    df = df.with_columns(pl.col("created_at").str.to_datetime(DATE_FORMAT, time_zone="UTC"))
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "csv":
        # Dates as in the database; the BOM makes Excel read accents correctly.
        df.with_columns(pl.col("created_at").dt.strftime(DATE_FORMAT)).write_csv(out, include_bom=True)
    else:
        df.write_parquet(out)
    return len(df)


def read_file(path: Path) -> pl.DataFrame:
    """Reads Parquet or CSV, told apart by content and not by extension."""
    with path.open("rb") as f:
        is_parquet = f.read(4) == PARQUET_MAGIC
    if is_parquet:
        return pl.read_parquet(path)
    # Everything as text: types are checked afterwards, the same as for Parquet.
    df = pl.read_csv(path, infer_schema=False)
    if "created_at" in df.columns:
        df = df.with_columns(pl.col("created_at").str.to_datetime(DATE_FORMAT, time_zone="UTC", strict=False))
    return df


def read_points(path: Path) -> pl.DataFrame:
    """Reads and validates a file in the export format. Raises ValueError if it is invalid."""
    df = read_file(path)
    missing = [c for c in SCHEMA if c not in df.columns]
    if missing:
        raise ValueError(f"faltan columnas: {', '.join(missing)}")
    try:
        df = df.select(pl.col(c).cast(t) for c, t in SCHEMA.items())
    except pl.exceptions.InvalidOperationError as e:
        raise ValueError(f"tipo de dato inválido: {e}") from e

    bad = df.with_row_index("fila", offset=1).filter(
        pl.any_horizontal(pl.col("kind", "lat", "lng", "map", "zoom", "created_at").is_null())
        | (pl.col("kind").str.strip_chars().str.len_chars() == 0)
        | (pl.col("kind").str.len_chars() > 50)
        | ~pl.col("lat").is_between(-90, 90)
        | ~pl.col("lng").is_between(-180, 180)
    )
    if not bad.is_empty():
        rows = ", ".join(map(str, bad["fila"].head(10)))
        raise ValueError(f"{len(bad)} filas inválidas (filas {rows})")
    return df.with_columns(
        pl.col("note").fill_null(""),
        pl.col("created_at").dt.strftime(DATE_FORMAT),
    )


def import_(path: Path, replace: bool) -> tuple[int, int]:
    """Returns (imported, skipped). The whole file is imported or nothing is."""
    df = read_points(path)
    main.init_db()
    db = sqlite3.connect(main.DB_PATH)
    try:
        with db:
            if replace:
                if df["id"].is_null().any() or df["id"].is_duplicated().any():
                    raise ValueError("con --reemplazar, la columna id no puede tener vacíos ni repetidos")
                db.execute("DELETE FROM points")
                db.executemany(
                    f"INSERT INTO points ({', '.join(SCHEMA)}) VALUES ({', '.join('?' * len(SCHEMA))})",
                    df.rows(),
                )
                return len(df), 0
            # New ids; points that already exist (same kind, position and date) are skipped.
            existing = set(db.execute("SELECT kind, lat, lng, created_at FROM points"))
            new = [
                r for r in df.drop("id").rows()
                if (r[0], r[1], r[2], r[6]) not in existing
            ]
            new = list(dict.fromkeys(new))
            db.executemany(
                "INSERT INTO points (kind, lat, lng, note, map, zoom, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                new,
            )
            return len(new), len(df) - len(new)
    finally:
        db.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="uv run scripts/points.py",
        description=__doc__,
        epilog=f"Base de datos: {main.DB_PATH} (se cambia con la variable de entorno CAPTURE_DB).",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="{export,import}")

    exp = commands.add_parser(
        "export",
        help="guarda todos los puntos en un archivo Parquet o CSV",
        description="Guarda todos los puntos en un archivo Parquet o CSV. Si el archivo existe, se reemplaza.",
    )
    exp.add_argument("file", nargs="?", type=Path, metavar="archivo",
                     help=f"archivo de salida (por defecto: {default_file('<formato>')})")
    exp.add_argument("--formato", choices=FORMATS, dest="format",
                     help="formato del archivo; si se omite, se toma de la extensión del archivo "
                          "(.csv o .parquet) y si no, parquet")

    imp = commands.add_parser(
        "import",
        help="agrega a la base los puntos de un archivo Parquet o CSV",
        description=(
            "Agrega a la base los puntos de un archivo con el formato de 'export', Parquet o CSV: "
            "el formato se reconoce por el contenido, sin importar la extensión. "
            "Reciben ids nuevos, y los puntos que ya existen (mismo tipo, posición y fecha) "
            "se omiten, así que importar dos veces el mismo archivo no los duplica. "
            "Si alguna fila es inválida no se importa nada."
        ),
    )
    imp.add_argument("file", type=Path, metavar="archivo", help="archivo Parquet o CSV a importar")
    imp.add_argument("--reemplazar", action="store_true", dest="replace",
                     help="borra todos los puntos de la base y conserva los ids del archivo "
                          "(para restaurar un respaldo)")
    return parser.parse_args(argv)


def run(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        if args.command == "export":
            suffix = args.file.suffix.lower().lstrip(".") if args.file else ""
            fmt = args.format or (suffix if suffix in FORMATS else "parquet")
            out = args.file or default_file(fmt)
            print(f"{export(out, fmt)} puntos exportados a {out} ({fmt})")
        else:
            imported, skipped = import_(args.file, args.replace)
            print(f"{imported} puntos importados" + (f", {skipped} ya existían" if skipped else ""))
    except (ValueError, OSError, sqlite3.Error, pl.exceptions.PolarsError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    run()
