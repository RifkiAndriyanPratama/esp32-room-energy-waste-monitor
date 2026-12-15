# ESP32 Room Energy Waste Monitor

Sistem IoT untuk mengaudit pemborosan listrik: mendeteksi lampu dan AC yang
dibiarkan menyala di ruangan kosong, mengirim peringatan lewat Telegram, dan
menyimpan riwayat harian beserta perkiraan biaya yang terbuang.

Proyek tugas mata kuliah Organisasi dan Arsitektur Komputer.

> Status: dalam pengerjaan.

## Cara Kerja

```
PIR + LDR + DHT22 -> ESP32 --WiFi/HTTP POST--> Backend FastAPI -> SQLite
                                                     |-> Bot Telegram (peringatan, riwayat, grafik)
                                                     |-> Halaman web (status langsung + log)
```

| Kondisi | Cara deteksi |
|---|---|
| Ada orang | PIR. Tidak ada gerakan selama 10 detik dianggap ruangan kosong |
| Lampu menyala | LDR. Ruangan terang dianggap lampu menyala (stabil 1,5 detik) |
| AC menyala | DHT22. Suhu turun jauh dari suhu normal dianggap AC menyala (dengan histeresis) |

Lampu dan AC **disimpulkan** dari kondisi ruangan, bukan dibaca langsung dari
instalasi listrik, jadi alat tidak perlu dipasang ke kabel listrik. Konsekuensinya,
hasil bisa meleset (misalnya ruangan terang karena sinar matahari).

Pemborosan dihitung hanya saat ruangan kosong. Jika berlangsung lebih lama dari
batas waktu (`BATAS_ALERT_DETIK`), peringatan dikirim ke Telegram satu kali per
kejadian.

## Fitur

- Deteksi pemborosan lampu dan AC saat ruangan kosong
- Peringatan Telegram otomatis, dengan percobaan ulang jika gagal terkirim
- Perkiraan biaya terbuang (watt lampu, watt AC, dan tarif per kWh dapat diatur)
- Riwayat harian di SQLite, grafik harian dan grafik 7 hari
- Halaman web berisi status langsung dan log seperti serial monitor
- Hanya Chat ID terdaftar yang dilayani bot; endpoint tampilan dilindungi token

## Hardware

| Komponen | Pin ESP32 |
|---|---|
| DHT22 (suhu) | GPIO 4 |
| Modul LDR (output digital, DO) | GPIO 34 |
| PIR HC-SR501 | GPIO 27 |
| LED indikator ada orang | GPIO 33 |

Komponen lain: ESP32 Dev Module, breadboard, kabel jumper.

![Wiring diagram](docs/wiring.svg)

## Struktur Proyek

```
esp32/room_energy_monitor/   firmware Arduino (.ino, secrets.h)
backend/                     server FastAPI + bot Telegram
web/                         halaman web status
data/                        database SQLite (dibuat otomatis)
docs/                        wiring dan kalibrasi
```

## Setup Firmware

1. Pasang library di Arduino IDE: **DHT sensor library** dan
   **Adafruit Unified Sensor** (WiFi dan HTTPClient sudah termasuk di board ESP32).
2. Salin `esp32/room_energy_monitor/secrets.example.h` menjadi `secrets.h`, lalu isi:
   ```cpp
   #define WIFI_SSID  "nama-wifi"
   #define WIFI_PASS  "password-wifi"
   #define SERVER_URL "http://IP-SERVER:8000/data"
   #define API_KEY    "sama-dengan-API_KEY-di-.env"
   ```
   - ESP32 hanya mendukung WiFi **2,4 GHz**.
   - `SERVER_URL` memakai IP komputer server di jaringan yang sama, bukan `localhost`.
3. Buka `room_energy_monitor.ino`, pilih board **ESP32 Dev Module**, lalu upload.
4. Kalibrasi sensor: lihat [docs/calibration.md](docs/calibration.md).

Untuk menguji tanpa jaringan, set `KIRIM_KE_BACKEND` ke `false`; data hanya
dicetak ke Serial Monitor (115200 baud).

## Setup Backend

1. Pasang dependensi Python:
   ```bash
   pip install fastapi uvicorn python-telegram-bot matplotlib python-dotenv
   ```
2. Buat bot di [@BotFather](https://t.me/BotFather) dan catat tokennya.
3. Buat file `.env`:
   ```env
   BOT_TOKEN=token-dari-botfather
   ALLOWED_CHAT_IDS=123456789
   API_KEY=kunci-untuk-esp32
   VIEW_TOKEN=token-untuk-halaman-web
   ```
4. Jalankan server (sesuaikan path modul dengan struktur proyek):
   ```bash
   uvicorn main:app --host 0.0.0.0 --port 8000
   ```
5. Kirim `/id` ke bot untuk mengetahui Chat ID, lalu masukkan ke `ALLOWED_CHAT_IDS`
   dan jalankan ulang server.

### Konfigurasi (`.env`)

| Variabel | Default | Keterangan |
|---|---|---|
| `BOT_TOKEN` | - | Wajib. Token bot Telegram |
| `ALLOWED_CHAT_IDS` | - | Wajib. Chat ID yang dilayani, pisahkan dengan koma |
| `API_KEY` | kosong | Kunci yang dikirim ESP32 lewat header `X-API-Key` |
| `VIEW_TOKEN` | kosong | Token halaman web lewat header `X-View-Token` (wajib agar `/api/*` bisa dibuka) |
| `WATT_LAMPU` | 10 | Daya lampu (watt) |
| `WATT_AC` | 500 | Daya AC (watt) |
| `TARIF_KWH` | 1500 | Tarif listrik per kWh (Rp) |
| `BATAS_ALERT_DETIK` | 600 | Lama boros berturut-turut sebelum peringatan dikirim |
| `DB_PATH` | `data/energy_monitor.db` | Lokasi database SQLite |
| `WEB_DIR` | `web/` | Lokasi file halaman web |

## Perintah Bot Telegram

| Perintah | Fungsi |
|---|---|
| `/status` | Kondisi lampu, AC, suhu, dan orang, plus biaya terbuang hari ini |
| `/info_orang` | Ada orang atau tidak, dan sudah berapa lama tanpa gerakan |
| `/histori` | Daftar tanggal yang tersedia |
| `/histori_D_M_YY` | Riwayat satu hari, contoh `/histori_1_12_26` |
| `/grafik` | Grafik suhu dan kondisi hari ini |
| `/grafik_D_M_YY` | Grafik tanggal tertentu |
| `/minggu` | Grafik biaya terbuang 7 hari terakhir |
| `/id` | Menampilkan Chat ID chat ini |

## Endpoint API

| Endpoint | Auth | Fungsi |
|---|---|---|
| `POST /data` | `X-API-Key` | Menerima data dari ESP32 |
| `GET /api/state` | `X-View-Token` | Status terkini untuk halaman web |
| `GET /api/log` | `X-View-Token` | Log terakhir (maks. 100 baris) |
| `GET /latest` | `X-View-Token` | Data terakhir dari alat |
| `GET /health` | - | Cek server hidup |
| `GET /web/` | - | Halaman web (token diminta oleh halamannya) |

## Roadmap

- [x] ESP32: sensor, deteksi pemborosan, pengiriman data
- [x] Backend Python: SQLite, bot Telegram, riwayat, dan grafik
- [x] Halaman web status langsung
- [ ] Docker: pembungkus untuk menjalankan backend

## Keterbatasan

- Lampu dan AC diinferensi dari cahaya dan suhu, belum diukur langsung.
  Pengembangan: tambahkan sensor arus.
- PIR hanya mendeteksi gerakan, sehingga orang yang diam lama bisa dianggap tidak ada.
- Ambang suhu AC perlu disesuaikan dengan suhu ruangan tempat alat dipasang.