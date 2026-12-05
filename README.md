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
