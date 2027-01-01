import sqlite3

import pytest

import main

# h3.latlng_to_cell(21.5042, -104.8946, 9) in Tepic, and one of its neighbours.
CELL = "894836736b3ffff"
CELL_B = "8948367344bffff"
MAP = "Satélite (Esri)"
# About 1.11 km: 0.01° of latitude.
LINE = {"kind": "tope", "coordinates": [[-104.8946, 21.50], [-104.8946, 21.51]], "map": MAP}


def cell(client, status, **changes):
    return client.put("/api/coverage/cells", json={"kind": "tope", "cell": CELL, "status": status, "map": MAP} | changes)


def cell_with(client, changes):
    return client.put("/api/coverage/cells", json={"kind": "tope", "cell": CELL, "status": "reviewed", "map": MAP} | changes)


def test_cell_cycle_is_stored_per_kind(client):
    assert cell(client, "reviewed").json()["status"] == "reviewed"
    assert cell(client, "unclear").json()["status"] == "unclear"
    assert cell(client, "reviewed", kind="bache").status_code == 200
    cells = client.get("/api/coverage").json()["cells"]
    assert {(c["kind"], c["cell"], c["status"]) for c in cells} == {("tope", CELL, "unclear"), ("bache", CELL, "reviewed")}

    assert cell(client, None).status_code == 204
    assert [c["kind"] for c in client.get("/api/coverage").json()["cells"]] == ["bache"]


def test_cell_update_records_current_map(client):
    cell(client, "reviewed")
    assert cell(client, "unclear", map="Otra").json()["map"] == "Otra"


def test_cell_index_is_normalized(client):
    assert cell(client, "reviewed", cell=CELL_B.upper()).json()["cell"] == CELL_B


@pytest.mark.parametrize("bad", [
    {"cell": "884836736bfffff"},   # the same place at resolution 8
    {"cell": "zzzz"},
    {"cell": ""},
    {"status": "pendiente"},
    {"kind": ""},
])
def test_invalid_cell_is_rejected(client, bad):
    assert cell_with(client, bad).status_code == 422
    assert client.get("/api/coverage").json()["cells"] == []


def test_line_is_stored_as_geojson_with_length(client):
    line = client.post("/api/coverage/lines", json=LINE).json()
    assert line["status"] == "reviewed" and line["coordinates"] == LINE["coordinates"]
    assert line["length_m"] == pytest.approx(1112, abs=2)
    db = sqlite3.connect(main.DB_PATH)
    assert db.execute("SELECT geometry FROM coverage_lines").fetchone()[0] == (
        '{"type": "LineString", "coordinates": [[-104.8946, 21.5], [-104.8946, 21.51]]}'
    )
    db.close()
    assert client.get("/api/coverage").json()["lines"] == [line]


def test_line_status_and_delete(client):
    lid = client.post("/api/coverage/lines", json=LINE).json()["id"]
    r = client.put(f"/api/coverage/lines/{lid}", json={"status": "unclear", "map": "Otra"})
    assert (r.json()["status"], r.json()["map"]) == ("unclear", "Otra")
    assert client.delete(f"/api/coverage/lines/{lid}").status_code == 204
    assert client.get("/api/coverage").json()["lines"] == []


def test_missing_line_is_404(client):
    assert client.delete("/api/coverage/lines/9").status_code == 404
    assert client.put("/api/coverage/lines/9", json={"status": "reviewed", "map": MAP}).status_code == 404


@pytest.mark.parametrize("coordinates", [
    [[-104.8946, 21.50]],            # a single point
    [[-104.8946, 21.50], [-200, 21]],  # longitude out of range
    [[-104.8946, 21.50], [-104.8946, 95]],
])
def test_invalid_line_is_rejected(client, coordinates):
    assert client.post("/api/coverage/lines", json=LINE | {"coordinates": coordinates}).status_code == 422


def test_existing_database_gets_the_new_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "vieja.db")
    db = sqlite3.connect(main.DB_PATH)
    db.execute("CREATE TABLE points (id INTEGER PRIMARY KEY, kind TEXT)")
    db.execute("INSERT INTO points VALUES (1, 'tope')")
    db.commit()
    db.close()
    main.init_db()
    db = sqlite3.connect(main.DB_PATH)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"points", "coverage_cells", "coverage_lines"} <= tables
    assert db.execute("SELECT count(*) FROM points").fetchone()[0] == 1
    db.close()
