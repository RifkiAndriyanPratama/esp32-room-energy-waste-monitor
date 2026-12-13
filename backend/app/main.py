import asyncio
import io
import os
import secrets
import sqlite3
import threading
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")          # tanpa jendela, hanya menghasilkan gambar
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

API_KEY = os.getenv("API_KEY", "")
DB_PATH = os.getenv("DB_PATH", str(Path(__file__).resolve().parents[2] / "data" / "energy_monitor.db"))
TOKEN = os.getenv("BOT_TOKEN", "")
VIEW_TOKEN = os.getenv("VIEW_TOKEN", "")       # token untuk membuka halaman web (dikirim lewat header)
WEB_DIR = Path(os.getenv("WEB_DIR", str(Path(__file__).resolve().parents[2] / "web")))
ALLOWED = [int(x) for x in os.getenv("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",") if x]
WATT_LAMPU = float(os.getenv("WATT_LAMPU", "10"))
WATT_AC = float(os.getenv("WATT_AC", "500"))
TARIF = float(os.getenv("TARIF_KWH", "1500"))
BATAS_ALERT = int(os.getenv("BATAS_ALERT_DETIK", "600"))   # detik boros berturut-turut sebelum peringatan
RETRY_KIRIM = 10       # detik, jeda mencoba lagi jika peringatan gagal terkirim
TIMEOUT_OFFLINE = 30   # detik tanpa data = alat dianggap tidak terhubung
SIMPAN_TIAP = 30       # detik, jeda minimal simpan pembacaan jika kondisi tidak berubah
TIMEOUT_TELEGRAM = 15  # detik, batas waktu koneksi ke server Telegram
WIB = ZoneInfo("Asia/Jakarta")
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
# contoh perintah: /histori_1_12_26  (hari_bulan_tahun dua digit)
RE_HISTORI = r"^/histori_(\d{1,2})_(\d{1,2})_(\d{2})(@\w+)?$"
RE_GRAFIK = r"^/grafik_(\d{1,2})_(\d{1,2})_(\d{2})(@\w+)?$"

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
            ac_detik REAL DEFAULT 0,      -- lama AC menyala saat ruangan kosong
            jumlah_peringatan INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS peringatan(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            waktu TEXT NOT NULL, jenis TEXT, durasi_detik INTEGER, rupiah REAL);
    """)
    # migrasi: database dari langkah sebelumnya belum punya kolom jumlah_peringatan
    kolom = [r[1] for r in _db.execute("PRAGMA table_info(harian)")]
    if "jumlah_peringatan" not in kolom:
        _db.execute("ALTER TABLE harian ADD COLUMN jumlah_peringatan INTEGER DEFAULT 0")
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
    boros_detik: float = 0.0
    sudah_kirim: bool = False
    last_coba: Optional[datetime] = None

state = State()
bot_app: Optional[Application] = None
LOG: deque = deque(maxlen=100)     # 100 baris terakhir, ditampilkan di halaman web seperti serial monitor

def sekarang() -> datetime:
    return datetime.now(WIB)

def catat(teks: str, level: str = "info"):
    LOG.append({"waktu": sekarang().strftime("%H:%M:%S"), "level": level, "teks": teks})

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

# peringatan ke telegram
async def kirim_semua(teks: str) -> bool:
    if bot_app is None:
        print("[TELEGRAM belum aktif]", teks)
        return False
    berhasil = False
    for cid in ALLOWED:
        try:
            await bot_app.bot.send_message(cid, teks)
            berhasil = True
        except Exception as e:      # satu penerima gagal tidak boleh menghentikan yang lain
            print("Gagal kirim ke", cid, type(e).__name__)
    return berhasil

async def kirim_peringatan(d: Data, durasi: float, now: datetime) -> bool:
    tgl = now.date().isoformat()
    jenis = " + ".join(n for n, aktif in (("lampu", d.lampu), ("AC", d.ac)) if aktif)
    h = q("SELECT lampu_detik, ac_detik FROM harian WHERE tanggal=?", (tgl,))
    rp = hitung_rupiah(h[0][0], h[0][1]) if h else 0.0
    teks = (f"Peringatan pemborosan\nRuangan kosong, {jenis} menyala {fmt_durasi(durasi)}.\n"
            f"Perkiraan terbuang hari ini: {fmt_rp(rp)}")
    berhasil = await kirim_semua(teks)
    if berhasil:                    # dicatat hanya jika benar-benar terkirim
        catat(f"PERINGATAN terkirim: {jenis} menyala {fmt_durasi(durasi)}", "bahaya")
        q("INSERT INTO peringatan(waktu, jenis, durasi_detik, rupiah) VALUES(?,?,?,?)",
          (now.strftime("%Y-%m-%d %H:%M:%S"), jenis, int(durasi), rp), commit=True)
        q("UPDATE harian SET jumlah_peringatan = jumlah_peringatan + 1 WHERE tanggal=?", (tgl,), commit=True)
    return berhasil

# logika
async def proses_data(d: Data, now: datetime):
    tgl = now.date().isoformat()
    if state.tanggal_dibuat != tgl:           # pastikan hari ini punya baris di tabel harian
        q("INSERT OR IGNORE INTO harian(tanggal) VALUES(?)", (tgl,), commit=True)
        state.tanggal_dibuat = tgl

    # Selang waktu sejak data lalu. Jika terlalu lama (alat sempat mati), tidak dihitung.
    dt = 0.0
    if state.last_seen is None:
        catat("Data pertama dari alat diterima")
    else:
        gap = (now - state.last_seen).total_seconds()
        if 0 < gap <= TIMEOUT_OFFLINE:
            dt = gap
        elif gap > TIMEOUT_OFFLINE:
            catat(f"Alat tersambung kembali setelah {fmt_durasi(gap)}", "peringatan")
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

    # Peringatan: sekali per kejadian boros, dicoba ulang tiap RETRY_KIRIM detik jika gagal terkirim
    boros = (not d.orang) and (d.lampu or d.ac)
    if boros:
        state.boros_detik += dt
        boleh_coba = (state.last_coba is None
                      or (now - state.last_coba).total_seconds() >= RETRY_KIRIM)
        if state.boros_detik >= BATAS_ALERT and not state.sudah_kirim and boleh_coba:
            state.last_coba = now
            state.sudah_kirim = await kirim_peringatan(d, state.boros_detik, now)
    else:
        state.boros_detik = 0.0
        state.sudah_kirim = False

    # Simpan pembacaan jika kondisi berubah, atau sudah SIMPAN_TIAP detik sejak simpan terakhir
    tup = (d.lampu, d.ac, d.orang)
    if (tup != state.last_tuple or state.last_saved is None
            or (now - state.last_saved).total_seconds() >= SIMPAN_TIAP):
        q("INSERT INTO pembacaan(waktu, suhu, lampu, ac, orang) VALUES(?,?,?,?,?)",
          (now.strftime("%Y-%m-%d %H:%M:%S"), d.suhu, int(d.lampu), int(d.ac), int(d.orang)),
          commit=True)
        state.last_saved, state.last_tuple = now, tup

    suhu_txt = f"{d.suhu:.1f}" if d.suhu is not None else "nan"
    catat(f"suhu={suhu_txt} lampu={'ON' if d.lampu else 'OFF'} AC={'ON' if d.ac else 'OFF'} "
          f"orang={'ADA' if d.orang else 'KOSONG'} boros={int(state.boros_detik)}s")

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
    rows = q("SELECT lampu_detik, ac_detik, jumlah_peringatan FROM harian WHERE tanggal=?", (tgl,))
    if not rows:
        return f"Belum ada data untuk {tgl_cantik(tgl)}. Kirim /histori untuk melihat tanggal yang tersedia."
    lampu_s, ac_s, n = rows[0]
    if lampu_s == 0 and ac_s == 0 and not n:
        return f"Riwayat {tgl_cantik(tgl)}\nTidak ada pemborosan tercatat."
    jam = [w[0][11:16] for w in q("SELECT waktu FROM peringatan WHERE waktu LIKE ? ORDER BY waktu", (tgl + "%",))]
    return (f"Riwayat {tgl_cantik(tgl)}\n"
            f"Lampu boros: {fmt_durasi(lampu_s)}\n"
            f"AC boros: {fmt_durasi(ac_s)}\n"
            f"Peringatan: {n}x" + (f" ({', '.join(jam)})" if jam else "") + "\n"
            f"Perkiraan terbuang: {fmt_rp(hitung_rupiah(lampu_s, ac_s))}\n"
            f"Grafik: /grafik_{d}_{m}_{y % 100}")

# grafik
_plot_lock = threading.Lock()      # pyplot tidak aman dipakai bersamaan dari beberapa thread
WARNA = {"orang": "#1D9E75", "lampu": "#EF9F27", "ac": "#378ADD", "boros": "#E24B4A"}

def _gambar(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    buf.seek(0)
    return buf

def grafik_harian(tgl: str) -> Optional[io.BytesIO]:
    """Suhu sepanjang hari, ditambah jalur kondisi: ada orang, lampu, AC, dan waktu boros."""
    rows = q("SELECT waktu, suhu, lampu, ac, orang FROM pembacaan WHERE waktu LIKE ? ORDER BY waktu", (tgl + "%",))
    if not rows:
        return None
    mulai = [datetime.strptime(r[0], "%Y-%m-%d %H:%M:%S") for r in rows]
    akhir = []
    for i, w in enumerate(mulai):
        batas = w + timedelta(seconds=60)      # jeda lebih dari ini dianggap alat sempat mati
        berikut = mulai[i + 1] if i + 1 < len(mulai) else w + timedelta(seconds=SIMPAN_TIAP)
        akhir.append(min(berikut, batas))

    def rentang(syarat):
        return [(mdates.date2num(m), mdates.date2num(a) - mdates.date2num(m))
                for m, a, r in zip(mulai, akhir, rows) if syarat(r)]

    jalur = [("Boros", "boros", lambda r: (not r[4]) and (r[2] or r[3])),
             ("AC", "ac", lambda r: r[3]),
             ("Lampu", "lampu", lambda r: r[2]),
             ("Ada orang", "orang", lambda r: r[4])]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.2), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    suhu = [(m, r[1]) for m, r in zip(mulai, rows) if r[1] is not None]
    if suhu:
        a1.plot([x[0] for x in suhu], [x[1] for x in suhu], color="#D85A30", linewidth=1.6)
    else:
        a1.text(0.5, 0.5, "Tidak ada data suhu", ha="center", va="center", transform=a1.transAxes)
    a1.set_ylabel("Suhu (C)")
    a1.grid(alpha=0.3)
    a1.set_title(f"Riwayat {tgl_cantik(tgl)}")
    for i, (label, kunci, syarat) in enumerate(jalur):
        a2.broken_barh(rentang(syarat), (i * 10 + 1, 8), facecolors=WARNA[kunci])
    a2.set_yticks([i * 10 + 5 for i in range(len(jalur))])
    a2.set_yticklabels([j[0] for j in jalur])
    a2.set_ylim(0, len(jalur) * 10)
    a2.xaxis_date()
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    a2.set_xlabel("Waktu (WIB)")
    fig.tight_layout()
    return _gambar(fig)

def grafik_minggu() -> Optional[io.BytesIO]:
    """Perkiraan rupiah terbuang per hari selama 7 hari terakhir (lampu dan AC bertumpuk)."""
    rows = q("SELECT tanggal, lampu_detik, ac_detik FROM harian ORDER BY tanggal DESC LIMIT 7")
    if not rows:
        return None
    rows = rows[::-1]
    label = []
    for r in rows:
        d = date.fromisoformat(r[0])
        label.append(f"{d.day} {BULAN[d.month - 1]}")
    rp_lampu = [hitung_rupiah(r[1], 0) for r in rows]
    rp_ac = [hitung_rupiah(0, r[2]) for r in rows]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(label, rp_lampu, color=WARNA["lampu"], label="Lampu")
    ax.bar(label, rp_ac, bottom=rp_lampu, color=WARNA["ac"], label="AC")
    for i, (l, a) in enumerate(zip(rp_lampu, rp_ac)):
        ax.text(i, l + a, fmt_rp(l + a), ha="center", va="bottom", fontsize=8)
    ax.set_ylabel("Perkiraan terbuang (Rp)")
    ax.set_title("Listrik terbuang, 7 hari terakhir")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    ax.margins(y=0.15)
    fig.tight_layout()
    return _gambar(fig)

async def kirim_grafik(update: Update, fungsi, *args):
    def kerja():
        with _plot_lock:
            return fungsi(*args)
    buf = await asyncio.to_thread(kerja)       # menggambar tidak boleh menahan penerimaan data ESP32
    if buf is None:
        await update.message.reply_text("Belum ada data untuk grafik ini. Kirim /histori untuk melihat tanggal yang tersedia.")
        return
    await update.message.reply_photo(photo=buf, write_timeout=30)

# bot telegram
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Perintah:\n/info_orang - ada orang atau tidak\n/status - kondisi lengkap\n/histori - riwayat harian\n/grafik - grafik hari ini\n/minggu - grafik 7 hari\n/id - Chat ID chat ini")

async def cmd_info_orang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_info_orang(sekarang()))

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_status(sekarang()))

async def cmd_histori(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(teks_histori_list(sekarang()))

async def cmd_histori_tgl(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    g = ctx.matches[0]
    await update.message.reply_text(teks_histori(int(g.group(1)), int(g.group(2)), 2000 + int(g.group(3))))

async def cmd_grafik(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await kirim_grafik(update, grafik_harian, sekarang().date().isoformat())

async def cmd_minggu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await kirim_grafik(update, grafik_minggu)

async def cmd_grafik_tgl(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    g = ctx.matches[0]
    try:
        tgl = date(2000 + int(g.group(3)), int(g.group(2)), int(g.group(1))).isoformat()
    except ValueError:
        await update.message.reply_text("Tanggal tidak valid. Contoh: /grafik_1_12_26")
        return
    await kirim_grafik(update, grafik_harian, tgl)

async def cmd_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # hanya menampilkan ID chat tempat perintah dipanggil (berguna untuk mencari ID grup)
    await update.message.reply_text(f"Chat ID: {update.effective_chat.id}")

async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    # ringkas: cukup nama errornya, tanpa traceback panjang
    print("Error bot:", type(ctx.error).__name__)

# api
@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_app
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN kosong. Isi di file .env")
    if not ALLOWED:
        raise RuntimeError("ALLOWED_CHAT_IDS kosong. Isi minimal satu Chat ID di file .env")
    init_db()
    izin = filters.Chat(chat_id=ALLOWED)       # hanya Chat ID terdaftar yang dilayani
    bot_app = (Application.builder().token(TOKEN)
               .connect_timeout(TIMEOUT_TELEGRAM).read_timeout(TIMEOUT_TELEGRAM)
               .write_timeout(TIMEOUT_TELEGRAM).pool_timeout(TIMEOUT_TELEGRAM)
               .get_updates_connect_timeout(TIMEOUT_TELEGRAM)
               .build())
    bot_app.add_error_handler(on_error)
    bot_app.add_handler(CommandHandler("id", cmd_id))     # tanpa filter: bisa dipakai di grup yang belum terdaftar
    bot_app.add_handler(CommandHandler("start", cmd_start, filters=izin))
    bot_app.add_handler(CommandHandler("info_orang", cmd_info_orang, filters=izin))
    bot_app.add_handler(CommandHandler("status", cmd_status, filters=izin))
    bot_app.add_handler(CommandHandler("histori", cmd_histori, filters=izin))
    bot_app.add_handler(MessageHandler(izin & filters.Regex(RE_HISTORI), cmd_histori_tgl))
    bot_app.add_handler(CommandHandler("grafik", cmd_grafik, filters=izin))
    bot_app.add_handler(CommandHandler("minggu", cmd_minggu, filters=izin))
    bot_app.add_handler(MessageHandler(izin & filters.Regex(RE_GRAFIK), cmd_grafik_tgl))
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling(drop_pending_updates=True)
    try:
        await bot_app.bot.set_my_commands([
            BotCommand("info_orang", "Ada orang atau tidak"),
            BotCommand("status", "Kondisi lampu, AC, suhu"),
            BotCommand("histori", "Riwayat harian"),
            BotCommand("grafik", "Grafik hari ini"),
            BotCommand("minggu", "Grafik 7 hari terakhir"),
        ])
    except Exception as e:
        print("set_my_commands gagal:", type(e).__name__)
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
    await proses_data(d, sekarang())
    return {"ok": True}

def cek_view(x_view_token: str = Header(default="")):
    """Token tampilan dikirim lewat header (bukan di URL) supaya tidak muncul di log server."""
    if not VIEW_TOKEN:
        raise HTTPException(status_code=503, detail="VIEW_TOKEN belum diatur di .env")
    if not secrets.compare_digest(x_view_token.encode(), VIEW_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="Token tampilan salah")

@app.get("/api/state", dependencies=[Depends(cek_view)])
async def api_state():
    now = sekarang()
    d, seen = state.data, state.last_seen
    umur = (now - seen).total_seconds() if seen else None
    h = q("SELECT lampu_detik, ac_detik FROM harian WHERE tanggal=?", (now.date().isoformat(),))
    return {
        "waktu": now.isoformat(timespec="seconds"),
        "terhubung": umur is not None and umur <= TIMEOUT_OFFLINE,
        "umur_detik": round(umur, 1) if umur is not None else None,
        "suhu": d.suhu if d else None,
        "lampu": d.lampu if d else None,
        "ac": d.ac if d else None,
        "orang": d.orang if d else None,
        "detik_sejak_gerakan": (d.detik_sejak_gerakan + int(umur)) if d and umur is not None else None,
        "boros_detik": int(state.boros_detik),
        "batas_alert": BATAS_ALERT,
        "alarm": state.sudah_kirim,
        "rupiah_hari_ini": round(hitung_rupiah(h[0][0], h[0][1]), 2) if h else 0.0,
    }

@app.get("/api/log", dependencies=[Depends(cek_view)])
async def api_log(n: int = 100):
    return list(LOG)[-max(1, min(n, 100)):]

@app.get("/", include_in_schema=False)
async def beranda():
    return RedirectResponse("/web/")

@app.get("/latest", dependencies=[Depends(cek_view)])
async def data_terakhir():
    if state.data is None or state.last_seen is None:
        return {"terhubung": False, "data": None}
    umur = (sekarang() - state.last_seen).total_seconds()
    return {"terhubung": umur <= TIMEOUT_OFFLINE, "umur_detik": round(umur, 1), "data": state.data}

@app.get("/health")
async def health():
    return {"status": "ok"}

if WEB_DIR.is_dir():       # halaman web dilayani dari folder web/ di root repo
    app.mount("/web", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
