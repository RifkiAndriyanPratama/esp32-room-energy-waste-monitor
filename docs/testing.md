# Pengujian

Status: `☐` belum, `v` lulus, `x` gagal. Catat hal aneh di kolom Catatan.

| No | Yang diuji | Cara uji | Hasil yang diharapkan | Status | Catatan |
|---|---|---|---|---|---|
| 1 | LDR gelap | Tutup LDR rapat | `ruangan=GELAP`, `lampu=OFF` | v | |
| 2 | LDR terang | Sorot LDR dengan senter | `ruangan=TERANG`, `lampu=ON` | v | |
| 3 | PIR ada orang | Lambaikan tangan di depan PIR | `orang=ADA`, LED pin 33 menyala | v | |
| 4 | PIR kosong | Diam lebih lama dari `TIMEOUT_KOSONG` | `orang=KOSONG`, LED mati | v | |
| 5 | LDR tidak ikut PIR | Ada orang, lampu ruangan mati | `lampu=OFF` tetap | v | |
| 6 | Suhu DHT22 | Bandingkan dengan termometer | Selisih maksimal 1 °C | ☐ | |
| 7 | AC terdeteksi ON | Dinginkan DHT22 dengan es dalam plastik | `AC=ON` | v | |
| 8 | AC terdeteksi OFF | Hangatkan DHT22 | `AC=OFF` | v | |
| 9 | WiFi dan kirim data | Nyalakan ESP32 dan backend | Serial `kirim=HTTP 200` | v | |
| 10 | API key salah | Ubah `API_KEY` di `secrets.h` | `HTTP 401`, data tidak tersimpan | v | |
| 11 | Backend mati lalu pulih | Matikan lalu nyalakan uvicorn | ESP32 tidak restart, `HTTP 200` kembali | v | |
| 12 | WiFi putus | Matikan lalu nyalakan hotspot | Menyambung ulang otomatis | v | |
| 13 | `/status` | Kirim di Telegram | Lampu, AC, suhu, orang, rupiah sesuai kondisi | v | |
| 14 | `/info_orang` | Kirim saat ada orang dan saat kosong | Jawaban sesuai kondisi | v | |
| 15 | `/histori` dan `/grafik` | Kirim di Telegram | Daftar tanggal dan gambar grafik muncul | v | |
| 16 | Chat tidak terdaftar | Kirim `/status` dari chat lain | Tidak dibalas | v | |
| 17 | Peringatan boros | Ruangan kosong, lampu menyala melewati `BATAS_ALERT_DETIK` | Satu pesan Telegram masuk | v | |
| 18 | Tidak ada peringatan ganda | Biarkan boros 3x lipat batas | Tetap satu pesan | ☐ | |
| 19 | Biaya | Lampu 600 detik (35 W, Rp1.500/kWh) | Rp8,75 di `/histori` | v | |
| 20 | Dashboard tanpa token | Buka `/api/state` tanpa token | `401` | v | |
| 21 | Dashboard sinkron | Ubah lampu, orang, AC, lalu bandingkan dengan `/status` | Tampilan 3D sama dengan `/status` | v | |
| 22 | Dashboard saat boros | Ruangan kosong, lampu menyala melewati batas | Lingkaran merah dan strip LED merah muncul | v | |
| 23 | Dashboard alat mati | Matikan ESP32 lebih dari 30 detik | Status "terputus" | v | |
| 24 | Dashboard interaksi | Klik laptop dan AC, lalu "Kembali ke Kamar" | Kamera zoom lalu kembali | v | |
| 25 | Rahasia aman | `git ls-files` | Tidak ada `secrets.h` dan `.env` | v | |