import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

load_dotenv()

API_KEY = os.getenv("API_KEY", "")
DB_PATH = os.getenv("DB_PATH", str(Path(__file__).resolve().parents[2] / "data" / "energy_monitor.db"))
TIMEOUT_OFFLINE = 30   # detik tanpa data = alat dianggap tidak terhubung
SIMPAN_TIAP = 30       # detik, jeda minimal simpan pembacaan jika kondisi tidak berubah
WIB = ZoneInfo("Asia/Jakarta")

# database
_lock = threading.Lock()
_db: Optional[sqlite3.Connection] = None

def init_db():
    global _db
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    _db = sqlite3.connect(DB_PATH, check_same_thread=False)
    _db.executescript("""
        CREATE TABLE IF NOT EXISTS pembacaan(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            waktu TEXT NOT NULL, suhu REAL,
            lampu INTEGER NOT NULL, ac INTEGER NOT NULL, orang INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS harian(
            tanggal TEXT PRIMARY KEY,
            lampu_detik REAL DEFAULT 0,   -- lama lampu menyala saat ruangan kosong
            ac_detik REAL DEFAULT 0);     -- lama AC menyala saat ruangan kosong
    """)
    _db.commit()

def q(sql, args=(), commit=False):
    with _lock:
        rows = _db.execute(sql, args).fetchall()
        if commit:
            _db.commit()
        return rows

# model n state
class Data(BaseModel):
    suhu: Optional[float] = None
    lampu: bool
    ac: bool
    orang: bool
    detik_sejak_gerakan: int = 0

@dataclass
class State:
    data: Optional[Data] = None
    last_seen: Optional[datetime] = None
    last_saved: Optional[datetime] = None
    last_tuple: Optional[tuple] = None
    tanggal_dibuat: str = ""

state = State()

def sekarang() -> datetime:
    return datetime.now(WIB)

# logika
def proses_data(d: Data, now: datetime):
    tgl = now.date().isoformat()
    if state.tanggal_dibuat != tgl:           # pastikan hari ini punya baris di tabel harian
        q("INSERT OR IGNORE INTO harian(tanggal) VALUES(?)", (tgl,), commit=True)
        state.tanggal_dibuat = tgl

    # Selang waktu sejak data lalu. Jika terlalu lama (alat sempat mati), tidak dihitung.
    dt = 0.0
    if state.last_seen is not None:
        gap = (now - state.last_seen).total_seconds()
        if 0 < gap <= TIMEOUT_OFFLINE:
            dt = gap
    prev = state.data
    state.data, state.last_seen = d, now

    # Selang itu dihitung dengan kondisi data sebelumnya, dan hanya saat ruangan kosong
    if prev is not None and dt > 0 and not prev.orang:
        lampu_s = dt if prev.lampu else 0.0
        ac_s = dt if prev.ac else 0.0
        if lampu_s or ac_s:
            q("""INSERT INTO harian(tanggal, lampu_detik, ac_detik) VALUES(?,?,?)
                 ON CONFLICT(tanggal) DO UPDATE SET
                 lampu_detik = lampu_detik + excluded.lampu_detik,
                 ac_detik = ac_detik + excluded.ac_detik""", (tgl, lampu_s, ac_s), commit=True)

    # Simpan pembacaan jika kondisi berubah, atau sudah SIMPAN_TIAP detik sejak simpan terakhir
    tup = (d.lampu, d.ac, d.orang)
    if (tup != state.last_tuple or state.last_saved is None
            or (now - state.last_saved).total_seconds() >= SIMPAN_TIAP):
        q("INSERT INTO pembacaan(waktu, suhu, lampu, ac, orang) VALUES(?,?,?,?,?)",
          (now.strftime("%Y-%m-%d %H:%M:%S"), d.suhu, int(d.lampu), int(d.ac), int(d.orang)),
          commit=True)
        state.last_saved, state.last_tuple = now, tup

# api
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="ESP32 Room Energy Waste Monitor", lifespan=lifespan)

@app.post("/data")
async def terima_data(d: Data, x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key salah")
    proses_data(d, sekarang())
    return {"ok": True}

@app.get("/latest")
async def data_terakhir():
    if state.data is None or state.last_seen is None:
        return {"terhubung": False, "data": None}
    umur = (sekarang() - state.last_seen).total_seconds()
    return {"terhubung": umur <= TIMEOUT_OFFLINE, "umur_detik": round(umur, 1), "data": state.data}

@app.get("/health")
async def health():
    return {"status": "ok"}
