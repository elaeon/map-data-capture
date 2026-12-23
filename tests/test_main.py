import sqlite3

import pytest

import main
from tests.conftest import TOPE


def test_create_is_stored_in_sqlite(client):
    r = client.post("/api/points", json=TOPE)
    assert r.status_code == 201
    db = sqlite3.connect(main.DB_PATH)
    row = db.execute("SELECT kind, lat, lng, map, zoom FROM points").fetchone()
    db.close()
    assert row == tuple(TOPE.values())
    assert client.get("/api/points").json() == [r.json()]


def test_update_moves_and_annotates(client):
    pid = client.post("/api/points", json=TOPE).json()["id"]
    r = client.put(f"/api/points/{pid}", json={"lat": 21.6, "lng": -104.9, "note": "sin pintar"})
    assert r.status_code == 200
    saved = client.get("/api/points").json()[0]
    assert (saved["lat"], saved["lng"], saved["note"]) == (21.6, -104.9, "sin pintar")


def test_delete(client):
    pid = client.post("/api/points", json=TOPE).json()["id"]
    assert client.delete(f"/api/points/{pid}").status_code == 204
    assert client.get("/api/points").json() == []


def test_missing_point_is_404(client):
    assert client.delete("/api/points/99").status_code == 404
    assert client.put("/api/points/99", json={"lat": 1, "lng": 1, "note": ""}).status_code == 404


@pytest.mark.parametrize("bad", [{"lat": 91}, {"lng": -181}, {"kind": ""}])
def test_invalid_point_is_rejected(client, bad):
    assert client.post("/api/points", json=TOPE | bad).status_code == 422
    assert client.get("/api/points").json() == []
