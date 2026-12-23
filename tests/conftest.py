import pytest
from fastapi.testclient import TestClient

import main

TOPE = {"kind": "tope", "lat": 21.5042, "lng": -104.8946, "map": "Satélite (Esri)", "zoom": 19}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "sub" / "test.db")
    with TestClient(main.app) as c:
        yield c
