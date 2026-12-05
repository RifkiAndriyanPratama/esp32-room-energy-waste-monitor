# Kalibrasi

Nilai bawaan di kode hanyalah tebakan awal. Kalibrasi dilakukan satu kali untuk ruangan dan perangkat, lalu hasilnya ditulis di tabel di bawah dan dimasukkan ke konstanta pada `room_energy_monitor.ino`.

Gunakan Serial Monitor (115200 baud) untuk membaca nilai sensor.

## 1. Sensor cahaya (modul LDR digital)

Modul hanya memberi sinyal digital (`DO`): ambang terang-gelap diatur oleh potensiometer kecil di modul.

1. Pasang modul dekat lampu yang ingin dipantau, menghadap lampu, dan jauh dari jendela.
2. Perhatikan lampu LED indikator di modul. Tutup sensor lalu sorot dengan senter. LED harus berganti keadaan.
3. Jika LED tidak berganti, putar potensiometer sedikit demi sedikit sampai berganti.
4. Lihat nilai `LDR_DO` di Serial Monitor saat gelap dan saat terang.
5. Atur `LDR_GELAP_HIGH`:
   - `LDR_DO=1` saat gelap -> `true`
   - `LDR_DO=0` saat gelap -> `false`

| Kondisi | `LDR_DO` | `gelap` |
|---|---|---|
| Ditutup rapat | 1 | 1 |
| Disorot senter | 0 | 0 |

Hasil: `LDR_GELAP_HIGH = true`

Batasan: sensor membaca terang sekitar, bukan lampu itu sendiri. Sinar matahari dari jendela dapat terbaca sebagai lampu menyala.

## 2. Suhu normal ruangan (`SUHU_NORMAL`)

Deteksi AC membandingkan suhu DHT22 dengan suhu normal ruangan saat AC mati.

1. Pasang DHT22 jauh dari chip ESP32 (board yang panas membuat bacaan terlalu tinggi) dan jauh dari aliran udara AC.
2. Pastikan AC mati, biarkan alat menyala 10 menit, lalu catat suhu yang stabil.
3. Nyalakan AC dan tunggu sampai suhu stabil, lalu catat lagi.

| Kondisi | Suhu stabil (°C) |
|---|---|
| AC mati | 28 |
| AC menyala | 24 |

Penentuan nilai:
- `SUHU_NORMAL` = suhu saat AC mati
- `TURUN_ON` = sekitar setengah sampai dua pertiga selisih kedua suhu di atas (AC dianggap aktif jika suhu <= normal - `TURUN_ON`)
- `TURUN_OFF` = sekitar sepertiga selisih (AC dianggap mati jika suhu >= normal - `TURUN_OFF`)
- `TURUN_ON` harus lebih besar dari `TURUN_OFF` agar status tidak berpindah-pindah.

Hasil: `SUHU_NORMAL = 28°C`, `TURUN_ON = 24°C`, `TURUN_OFF = 27°C`

Batasan: suhu ruangan juga berubah karena cuaca dan jam, sehingga deteksi AC hanya perkiraan.

## 3. Sensor gerak (PIR)

1. Tunggu 30-60 detik setelah alat menyala. PIR sering mendeteksi gerakan palsu di awal.
2. Lambaikan tangan di depan PIR: `orang` harus menjadi `ADA`. Diam: harus menjadi `KOSONG` setelah `TIMEOUT_KOSONG`.
3. PIR memiliki dua potensiometer: satu untuk sensitivitas, satu untuk lama sinyal HIGH. Atur jika terlalu peka atau terlalu cepat padam.
4. Atur `TIMEOUT_KOSONG`: 10000 (10 detik) untuk uji, 300000 (5 menit) untuk pemakaian nyata.

Batasan: PIR mendeteksi gerakan, bukan kehadiran. Orang yang duduk diam dapat terbaca sebagai ruangan kosong.

## 4. Daya dan tarif

Isi dari label perangkat dan tagihan listrik, bukan dari tebakan.

| Parameter | Sumber | Nilai |
|---|---|---|
| `WATT_LAMPU` | Label daya lampu | |
| `WATT_AC` | Label daya AC (watt) | |
| `TARIF` | Tagihan listrik (Rp per kWh) | |

Catatan: kompresor AC menyala dan mati bergantian, sehingga daya rata-rata biasanya lebih rendah daripada label. Hasil rupiah adalah perkiraan.

## 5. Waktu peringatan

| Parameter | Uji | Pemakaian nyata |
|---|---|---|
| `TIMEOUT_KOSONG` | 10000 | 300000 |
| `BATAS_ALERT` | 15000 | 600000 |

## Pemeriksaan akhir

| Uji | Hasil yang diharapkan | Lulus |
|---|---|---|
| Sorot LDR, tidak bergerak | `lampu=ON`, setelah `BATAS_ALERT` ada peringatan | v |
| Lambaikan tangan | `orang=ADA`, hitungan boros kembali 0 | v |
| Dekatkan es batu (dalam plastik) ke DHT22 | `AC=ON` | |
| Putus WiFi saat peringatan | Peringatan dikirim setelah WiFi pulih | |