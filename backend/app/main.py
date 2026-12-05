import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

API_KEY = os.getenv("API_KEY", "")
DB_PATH = os.getenv("DB_PATH", str(Path(__file__).resolve().parents[2] / "data" / "energy_monitor.db"))
TOKEN = os.getenv("BOT_TOKEN", "")
ALLOWED = [int(x) for x in os.getenv("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",") if x]
WATT_LAMPU = float(os.getenv("WATT_LAMPU", "10"))
WATT_AC = float(os.getenv("WATT_AC", "500"))
TARIF = float(os.getenv("TARIF_KWH", "1500"))
TIMEOUT_OFFLINE = 30   # detik tanpa data = alat dianggap tidak terhubung
SIMPAN_TIAP = 30       # detik, jeda minimal simpan pembacaan jika kondisi tidak berubah
WIB = ZoneInfo("Asia/Jakarta")
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
# contoh perintah: /histori_1_12_26  (hari_bulan_tahun dua digit)
RE_HISTORI = r"^/histori_(\d{1,2})_(\d{1,2})_(\d{2})(@\w+)?$"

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

# format dan hitung biaya
def fmt_durasi(s: float) -> str:
    s = int(round(s))
    if s < 60:
        return f"{s} dtk"
    m, sisa = divmod(s, 60)
    if m < 60:
        return f"{m} mnt" + (f" {sisa} dtk" if sisa else "")
    h, m = divmod(m, 60)
    return f"{h} jam {m} mnt"

def fmt_rp(x: float) -> str:
    if x >= 1000:
        return "Rp" + f"{x:,.0f}".replace(",", ".")
    return "Rp" + f"{x:.2f}".replace(".", ",")

def hitung_rupiah(lampu_s: float, ac_s: float) -> float:
    kwh = (WATT_LAMPU * lampu_s + WATT_AC * ac_s) / 1000 / 3600
    return kwh * TARIF

def tgl_cantik(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"

# teks balasan
def teks_info_orang(now: datetime) -> str:
    if state.data is None or state.last_seen is None:
        return "Belum ada data dari alat."
    umur = (now - state.last_seen).total_seconds()
    if umur > TIMEOUT_OFFLINE:
        return f"Alat tidak terhubung. Data terakhir diterima {fmt_durasi(umur)} yang lalu."
    detik = state.data.detik_sejak_gerakan + int(umur)
    if state.data.orang:
        return f"Ada orang di ruangan. Gerakan terakhir {fmt_durasi(detik)} lalu."
    return f"Ruangan kosong. Tidak ada gerakan selama {fmt_durasi(detik)}."

def teks_status(now: datetime) -> str:
    if state.data is None or state.last_seen is None:
        return "Belum ada data dari alat."
    umur = (now - state.last_seen).total_seconds()
    if umur > TIMEOUT_OFFLINE:
        return f"Alat tidak terhubung. Data terakhir diterima {fmt_durasi(umur)} yang lalu."
    d = state.data
    h = q("SELECT lampu_detik, ac_detik FROM harian WHERE tanggal=?", (now.date().isoformat(),))
    rp = hitung_rupiah(h[0][0], h[0][1]) if h else 0.0
    suhu = f"{d.suhu:.1f} C" if d.suhu is not None else "tidak terbaca"
    return (f"Lampu: {'ON' if d.lampu else 'OFF'}\nAC: {'ON' if d.ac else 'OFF'}\n"
            f"Suhu: {suhu}\nOrang: {'ADA' if d.orang else 'KOSONG'}\n"
            f"Terbuang hari ini: {fmt_rp(rp)}")

def teks_histori_list(now: datetime) -> str:
    rows = q("SELECT tanggal FROM harian ORDER BY tanggal DESC LIMIT 7")
    if not rows:
        return "Belum ada riwayat."
    hari_ini = now.date().isoformat()
    baris = ["Pilih tanggal:"]
    for (iso,) in rows:
        d = date.fromisoformat(iso)
        cap = tgl_cantik(iso) + (", hari ini" if iso == hari_ini else "")
        baris.append(f"/histori_{d.day}_{d.month}_{d.year % 100}  ({cap})")
    return "\n".join(baris)

def teks_histori(d: int, m: int, y: int) -> str:
    try:
        tgl = date(y, m, d).isoformat()
    except ValueError:
        return "Tanggal tidak valid. Contoh: /histori_1_12_26"
    rows = q("SELECT lampu_detik, ac_detik FROM harian WHERE tanggal=?", (tgl,))
    if not rows:
        return f"Belum ada data untuk {tgl_cantik(tgl)}. Kirim /histori untuk melihat tanggal yang tersedia."
    lampu_s, ac_s = rows[0]
    if lampu_s == 0 and ac_s == 0:
        return f"Riwayat {tgl_cantik(tgl)}\nTidak ada pemborosan tercatat."
    return (f"Riwayat {tgl_cantik(tgl)}\n"
            f"Lampu boros: {fmt_durasi(lampu_s)}\n"
            f"AC boros: {fmt_durasi(ac_s)}\n"
            f"Perkiraan terbuang: {fmt_rp(hitung_rupiah(lampu_s, ac_s))}")

# bot telegram
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Perintah:\n/info_orang - ada orang atau tidak\n/status - kondisi lengkap\n/histori - riwayat harian")

async def cmd_info_orang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_info_orang(sekarang()))

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_status(sekarang()))

async def cmd_histori(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_histori_list(sekarang()))

async def cmd_histori_tgl(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    g = ctx.matches[0]
    await update.message.reply_text(teks_histori(int(g.group(1)), int(g.group(2)), 2000 + int(g.group(3))))

# api
@asynccontextmanager
async def lifespan(app: FastAPI):
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN kosong. Isi di file .env")
    if not ALLOWED:
        raise RuntimeError("ALLOWED_CHAT_IDS kosong. Isi minimal satu Chat ID di file .env")
    init_db()
    izin = filters.Chat(chat_id=ALLOWED)       # hanya Chat ID terdaftar yang dilayani
    bot_app = Application.builder().token(TOKEN).build()
    bot_app.add_handler(CommandHandler("start", cmd_start, filters=izin))
    bot_app.add_handler(CommandHandler("info_orang", cmd_info_orang, filters=izin))
    bot_app.add_handler(CommandHandler("status", cmd_status, filters=izin))
    bot_app.add_handler(CommandHandler("histori", cmd_histori, filters=izin))
    bot_app.add_handler(MessageHandler(izin & filters.Regex(RE_HISTORI), cmd_histori_tgl))
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling(drop_pending_updates=True)
    try:
        await bot_app.bot.set_my_commands([
            BotCommand("info_orang", "Ada orang atau tidak"),
            BotCommand("status", "Kondisi lampu, AC, suhu"),
            BotCommand("histori", "Riwayat harian"),
        ])
    except Exception as e:
        print("set_my_commands gagal:", e)
    print("Bot aktif. Chat ID yang diizinkan:", ALLOWED)
    yield
    await bot_app.updater.stop()
    await bot_app.stop()
    await bot_app.shutdown()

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