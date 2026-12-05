# ESP32 Room Energy Waste Monitor

IoT system that detects lamps and air conditioners left on in empty rooms,
using an ESP32 with LDR, PIR, and DHT22 sensors. It sends Telegram alerts
and keeps a daily history.

## Sistem Audit Pemborosan Listrik Lampu dan AC pada Ruangan Kosong
Proyek tugas kuliah Informatika. Alat mengaudit pemborosan listrik: mendeteksi
lampu, AC, dan keberadaan orang, lalu menghitung perkiraan biaya yang terbuang.

Status: dalam pengerjaan.

## Roadmap
1. ESP32: sensor, deteksi pemborosan, notifikasi Telegram
2. Backend Python: SQLite dan bot Telegram dengan riwayat
3. Docker: pembungkus untuk menjalankan backend

## Hardware
- ESP32 Dev Module
- DHT22 (D4), PIR HC-SR501 (D27), LDR digital module (D34)

![Wiring diagram](docs/wiring.svg)

## Setup
1. Copy `esp32/room_energy_monitor/secrets.example.h` to `secrets.h` and fill in
   your WiFi, bot token, and chat ID.
2. Open `room_energy_monitor.ino` in Arduino IDE (board: ESP32 Dev Module) and upload.
3. Calibrate the sensors: see [docs/calibration.md](docs/calibration.md).
