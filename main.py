import json
import math
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, Field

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
);

-- Areas and street stretches already examined. No row means "pending".
CREATE TABLE IF NOT EXISTS coverage_cells (
    kind        TEXT NOT NULL,
    cell        TEXT NOT NULL,  -- H3 index, resolution 9
    status      TEXT NOT NULL CHECK (status IN ('reviewed', 'unclear')),
    map         TEXT NOT NULL,
    reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (kind, cell)
);

CREATE TABLE IF NOT EXISTS coverage_lines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('reviewed', 'unclear')),
    geometry    TEXT NOT NULL,  -- GeoJSON LineString
    length_m    REAL NOT NULL,
    map         TEXT NOT NULL,
    reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
"""
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
CELL_RESOLUTION = 9

Lat = Annotated[float, Field(ge=-90, le=90)]
Lng = Annotated[float, Field(ge=-180, le=180)]
Kind = Annotated[str, Field(min_length=1, max_length=50)]
Status = Literal["reviewed", "unclear"]


def check_cell(cell: str) -> str:
    try:
        index = int(cell, 16)
    except ValueError:
        index = 0
    mode, resolution = index >> 59 & 0xF, index >> 52 & 0xF
    if len(cell) != 15 or mode != 1 or resolution != CELL_RESOLUTION:
        raise ValueError(f"no es una celda H3 de resolución {CELL_RESOLUTION}")
    return cell.lower()


class NewPoint(BaseModel):
    kind: Kind
    lat: Lat
    lng: Lng
    map: str
    zoom: int


class PointUpdate(BaseModel):
    lat: Lat
    lng: Lng
    note: str


class CellStatus(BaseModel):
    kind: Kind
    cell: Annotated[str, AfterValidator(check_cell)]
    status: Status | None  # None: back to pending
    map: str


class NewLine(BaseModel):
    kind: Kind
    status: Status = "reviewed"
    coordinates: Annotated[list[tuple[Lng, Lat]], Field(min_length=2, max_length=10_000)]  # GeoJSON order
    map: str


class LineStatus(BaseModel):
    status: Status
    map: str


def length_m(coordinates: list[tuple[float, float]]) -> float:
    """Haversine length of a [lng, lat] path."""
    total = 0.0
    for (lng1, lat1), (lng2, lat2) in zip(coordinates, coordinates[1:], strict=False):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
        total += 2 * 6_371_008.8 * math.asin(math.sqrt(a))
    return total


def line_out(row: sqlite3.Row) -> dict:
    line = dict(row)
    line["coordinates"] = json.loads(line.pop("geometry"))["coordinates"]
    return line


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
    db.executescript(SCHEMA)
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



@app.get("/api/coverage")
async def list_coverage(db: Db):
    return {
        "cells": [dict(r) for r in db.execute("SELECT * FROM coverage_cells ORDER BY reviewed_at")],
        "lines": [line_out(r) for r in db.execute("SELECT * FROM coverage_lines ORDER BY id")],
    }


@app.put("/api/coverage/cells")
async def set_cell_status(c: CellStatus, db: Db):
    if c.status is None:
        db.execute("DELETE FROM coverage_cells WHERE kind = ? AND cell = ?", (c.kind, c.cell))
        return Response(status_code=204)
    row = db.execute(
        f"""INSERT INTO coverage_cells (kind, cell, status, map) VALUES (?, ?, ?, ?)
            ON CONFLICT (kind, cell) DO UPDATE
            SET status = excluded.status, map = excluded.map, reviewed_at = {NOW}
            RETURNING *""",
        (c.kind, c.cell, c.status, c.map),
    ).fetchone()
    return dict(row)


@app.post("/api/coverage/lines", status_code=201)
async def create_line(line: NewLine, db: Db):
    geometry = json.dumps({"type": "LineString", "coordinates": line.coordinates})
    row = db.execute(
        "INSERT INTO coverage_lines (kind, status, geometry, length_m, map) VALUES (?, ?, ?, ?, ?) RETURNING *",
        (line.kind, line.status, geometry, length_m(line.coordinates), line.map),
    ).fetchone()
    return line_out(row)


@app.put("/api/coverage/lines/{line_id}")
async def set_line_status(line_id: int, s: LineStatus, db: Db):
    row = db.execute(
        f"UPDATE coverage_lines SET status = ?, map = ?, reviewed_at = {NOW} WHERE id = ? RETURNING *",
        (s.status, s.map, line_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "El tramo no existe")
    return line_out(row)


@app.delete("/api/coverage/lines/{line_id}", status_code=204)
async def delete_line(line_id: int, db: Db):
    if db.execute("DELETE FROM coverage_lines WHERE id = ?", (line_id,)).rowcount == 0:
        raise HTTPException(404, "El tramo no existe")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
