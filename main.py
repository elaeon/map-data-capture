import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).parent
DB_PATH = Path(os.environ.get("CAPTURE_DB", ROOT / "data" / "capture.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS points (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    lat        REAL NOT NULL,
    lng        REAL NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    map        TEXT NOT NULL,
    zoom       INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)
"""

Lat = Annotated[float, Field(ge=-90, le=90)]
Lng = Annotated[float, Field(ge=-180, le=180)]


class NewPoint(BaseModel):
    kind: Annotated[str, Field(min_length=1, max_length=50)]
    lat: Lat
    lng: Lng
    map: str
    zoom: int


class PointUpdate(BaseModel):
    lat: Lat
    lng: Lng
    note: str


async def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


# scope="function": the commit happens before the response is sent.
Db = Annotated[sqlite3.Connection, Depends(get_db, scope="function")]


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.execute(SCHEMA)
    db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/points")
async def list_points(db: Db):
    return [dict(r) for r in db.execute("SELECT * FROM points ORDER BY id")]


@app.post("/api/points", status_code=201)
async def create_point(p: NewPoint, db: Db):
    row = db.execute(
        "INSERT INTO points (kind, lat, lng, map, zoom) VALUES (?, ?, ?, ?, ?) RETURNING *",
        (p.kind, p.lat, p.lng, p.map, p.zoom),
    ).fetchone()
    return dict(row)


@app.put("/api/points/{point_id}")
async def update_point(point_id: int, p: PointUpdate, db: Db):
    row = db.execute(
        "UPDATE points SET lat = ?, lng = ?, note = ? WHERE id = ? RETURNING *",
        (p.lat, p.lng, p.note, point_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "El punto no existe")
    return dict(row)


@app.delete("/api/points/{point_id}", status_code=204)
async def delete_point(point_id: int, db: Db):
    if db.execute("DELETE FROM points WHERE id = ?", (point_id,)).rowcount == 0:
        raise HTTPException(404, "El punto no existe")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
