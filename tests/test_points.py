import polars as pl
import pytest

from scripts import points
from tests.conftest import TOPE


def save(client, **changes):
    return client.post("/api/points", json=TOPE | changes).json()


def test_export_matches_saved_points(client, tmp_path):
    saved = [save(client, kind=k) for k in ("tope", "bache")]
    assert points.export(tmp_path / "out" / "p.parquet") == 2
    df = pl.read_parquet(tmp_path / "out" / "p.parquet")
    assert df.schema == pl.Schema(points.SCHEMA)
    assert df.with_columns(pl.col("created_at").dt.strftime(points.DATE_FORMAT)).to_dicts() == saved


def test_export_without_points(client, tmp_path):
    assert points.export(tmp_path / "p.parquet") == 0
    assert pl.read_parquet(tmp_path / "p.parquet").columns == list(points.SCHEMA)


def test_import_adds_new_ids_and_skips_existing(client, tmp_path):
    first = save(client)
    points.export(tmp_path / "p.parquet")
    client.delete(f"/api/points/{first['id']}")
    second = save(client, kind="bache")

    assert points.import_(tmp_path / "p.parquet", replace=False) == (1, 0)
    assert points.import_(tmp_path / "p.parquet", replace=False) == (0, 1)
    rows = client.get("/api/points").json()
    assert [r["id"] for r in rows] == [second["id"], second["id"] + 1]
    restored = rows[1]
    assert {k: v for k, v in restored.items() if k != "id"} == {k: v for k, v in first.items() if k != "id"}


def test_import_replace_restores_backup(client, tmp_path):
    backup = [save(client), save(client, kind="bache")]
    client.put(f"/api/points/{backup[1]['id']}", json={"lat": 1, "lng": 1, "note": "x"})
    backup[1] = client.get("/api/points").json()[1]
    points.export(tmp_path / "p.parquet")
    save(client, kind="semaforo")
    client.delete(f"/api/points/{backup[0]['id']}")

    assert points.import_(tmp_path / "p.parquet", replace=True) == (2, 0)
    assert client.get("/api/points").json() == backup


def test_import_into_new_database(client, tmp_path, monkeypatch):
    save(client)
    points.export(tmp_path / "p.parquet")
    monkeypatch.setattr(points.main, "DB_PATH", tmp_path / "nueva" / "otra.db")
    assert points.import_(tmp_path / "p.parquet", replace=False) == (1, 0)


@pytest.mark.parametrize("change, message", [
    (pl.lit(100.0).alias("lat"), "filas inválidas"),
    (pl.lit("").alias("kind"), "filas inválidas"),
    (pl.lit(None, pl.String).alias("map"), "filas inválidas"),
    (pl.lit("abc").alias("zoom"), "tipo de dato inválido"),
])
def test_invalid_file_imports_nothing(client, tmp_path, change, message):
    save(client)
    points.export(tmp_path / "p.parquet")
    pl.read_parquet(tmp_path / "p.parquet").with_columns(change).write_parquet(tmp_path / "bad.parquet")
    with pytest.raises(ValueError, match=message):
        points.import_(tmp_path / "bad.parquet", replace=False)
    assert len(client.get("/api/points").json()) == 1


def test_import_requires_all_columns(client, tmp_path):
    save(client)
    points.export(tmp_path / "p.parquet")
    pl.read_parquet(tmp_path / "p.parquet").drop("zoom").write_parquet(tmp_path / "bad.parquet")
    with pytest.raises(ValueError, match="faltan columnas: zoom"):
        points.import_(tmp_path / "bad.parquet", replace=False)


def test_replace_rejects_duplicate_ids(client, tmp_path):
    save(client)
    points.export(tmp_path / "p.parquet")
    df = pl.read_parquet(tmp_path / "p.parquet")
    pl.concat([df, df.with_columns(pl.col("kind").replace("tope", "bache"))]).write_parquet(tmp_path / "dup.parquet")
    with pytest.raises(ValueError, match="repetidos"):
        points.import_(tmp_path / "dup.parquet", replace=True)
    assert len(client.get("/api/points").json()) == 1


def test_cli_reports_errors_without_traceback(tmp_path, capsys):
    with pytest.raises(SystemExit, match="Error:"):
        points.run(["import", str(tmp_path / "no_existe.parquet")])


@pytest.mark.parametrize("fmt", points.FORMATS)
def test_round_trip_in_every_format(client, tmp_path, fmt):
    saved = [save(client), save(client, kind="bache", map="Calles (OpenStreetMap)")]
    client.put(f"/api/points/{saved[0]['id']}", json={"lat": 21.504200473793073, "lng": -104.8947, "note": "sin pintar, \"grande\""})
    saved = client.get("/api/points").json()
    # The extension does not matter: the format is recognized by content.
    points.export(tmp_path / "respaldo.dat", fmt)
    assert points.import_(tmp_path / "respaldo.dat", replace=True) == (2, 0)
    assert client.get("/api/points").json() == saved


def test_csv_is_plain_text_readable_by_excel(client, tmp_path):
    p = save(client)
    points.export(tmp_path / "p.csv", "csv")
    raw = (tmp_path / "p.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbfid,kind,lat,lng,note,map,zoom,created_at\n")
    assert f",{p['created_at']}\n".encode() in raw and "Satélite".encode() in raw


def test_csv_with_bad_date_or_number_imports_nothing(client, tmp_path):
    save(client)
    points.export(tmp_path / "p.csv", "csv")
    text = (tmp_path / "p.csv").read_text(encoding="utf-8-sig")
    (tmp_path / "fecha.csv").write_text(text.replace("Z\n", "\n"), encoding="utf-8")
    with pytest.raises(ValueError, match="filas inválidas"):
        points.import_(tmp_path / "fecha.csv", replace=False)
    (tmp_path / "lat.csv").write_text(text.replace(",21.5042,", ",norte,"), encoding="utf-8")
    with pytest.raises(ValueError, match="tipo de dato inválido"):
        points.import_(tmp_path / "lat.csv", replace=False)
    assert len(client.get("/api/points").json()) == 1


@pytest.mark.parametrize("args, written, fmt", [
    (["export", "--formato", "csv"], "points.csv", "csv"),
    (["export"], "points.parquet", "parquet"),
    (["export", "salida.CSV"], "salida.CSV", "csv"),
    (["export", "salida.dat", "--formato", "csv"], "salida.dat", "csv"),
    (["export", "salida.dat"], "salida.dat", "parquet"),
])
def test_cli_export_format(client, tmp_path, monkeypatch, capsys, args, written, fmt):
    save(client)
    monkeypatch.chdir(tmp_path)
    points.run(args)
    out = points.main.DB_PATH.parent / written if written.startswith("points.") else tmp_path / written
    assert out.read_bytes()[:4] == b"PAR1" if fmt == "parquet" else out.read_bytes()[:3] == b"\xef\xbb\xbf"
    assert capsys.readouterr().out.endswith(f"({fmt})\n")


def test_cli_rejects_unknown_format(capsys):
    with pytest.raises(SystemExit):
        points.run(["export", "--formato", "xlsx"])
    assert "invalid choice" in capsys.readouterr().err
