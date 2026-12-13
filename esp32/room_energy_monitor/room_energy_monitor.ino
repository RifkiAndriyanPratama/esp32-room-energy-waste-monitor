#include <DHT.h>

#define KIRIM_KE_BACKEND true   // false = data hanya dicetak ke Serial

#if KIRIM_KE_BACKEND
  #include <WiFi.h>
  #include <HTTPClient.h>
  #include "secrets.h"
#endif

#define PIN_DHT   4
#define PIN_LDR   34   // sensor cahaya: membaca apakah lampu ruangan menyala
#define PIN_PIR   27   // sensor gerak: deteksi orang
#define PIN_LAMPU 33   // LED indikator ada orang (BUKAN lampu ruangan)

DHT dht(PIN_DHT, DHT22);

// ===== Konfigurasi =====
const float SUHU_NORMAL = 30.0;
const float TURUN_ON    = 3.0;
const float TURUN_OFF   = 1.0;
const bool  LDR_GELAP_HIGH   = true;   // ubah ke false jika terbaca terbalik
const bool  LAMPU_ACTIVE_LOW = false;  // ubah ke true jika memakai relay active-LOW
const uint32_t TIMEOUT_KOSONG = 10000UL;  // 10 dtk tanpa gerakan = kosong
const uint32_t JEDA_KIRIM     = 2000UL;   // kirim berkala tiap 2 dtk, dan langsung saat ada perubahan

// Pemisahan LDR dari indikator PIR
const bool     SAMPEL_LDR_LED_MATI = true;  // matikan LED indikator sesaat saat membaca LDR
const uint32_t INTERVAL_SAMPEL = 2000UL;    // baca LDR tiap 2 dtk (saat LED menyala)
const uint32_t JENDELA_SAMPEL  = 100UL;     // LED mati selama 100 ms sebelum LDR dibaca
const uint32_t JEDA_STABIL_LDR = 1500UL;    // perubahan terang/gelap harus stabil sekian ms

// ===== Logika =====
bool gelapTerdeteksi(int rawDigital) {
  bool isHigh = (rawDigital == HIGH);
  return LDR_GELAP_HIGH ? isHigh : !isHigh;
}

bool acAktif(float suhu, bool sebelumnya) {
  if (isnan(suhu)) return sebelumnya;
  if (suhu <= SUHU_NORMAL - TURUN_ON)  return true;
  if (suhu >= SUHU_NORMAL - TURUN_OFF) return false;
  return sebelumnya;
}

void tulisPinLampu(bool aktif) {
  int level = aktif ? (LAMPU_ACTIVE_LOW ? LOW : HIGH)
                    : (LAMPU_ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(PIN_LAMPU, level);
}

// ===== Variabel status =====
uint32_t lastMotion = 0, lastDht = 0, lastPrint = 0, lastWifi = 0, lastKirim = 0;
bool lamp = false, ac = false, adaOrang = false;   // lamp = lampu RUANGAN (dari LDR)
bool lastLamp = false, lastAc = false, lastAda = true;
int lastKode = 0;
float suhu = NAN;

// Status LDR (terpisah dari PIR)
bool ruanganTerang = false;       // status terang yang sudah stabil
bool kandidatTerang = false;      // pembacaan terbaru yang sedang diuji
uint32_t kandidatSejak = 0;
bool sedangSampel = false;
uint32_t sampelMulai = 0, sampelTerakhir = 0;
int ldrRaw = 0;

// Terima pembacaan baru, ubah status hanya jika stabil cukup lama
void perbaruiLdr(bool terangBaru, uint32_t now) {
  if (terangBaru != kandidatTerang) {
    kandidatTerang = terangBaru;
    kandidatSejak = now;
  }
  if (kandidatTerang != ruanganTerang && now - kandidatSejak >= JEDA_STABIL_LDR) {
    ruanganTerang = kandidatTerang;
  }
}

void bacaLdr(uint32_t now) {
  ldrRaw = digitalRead(PIN_LDR);
  perbaruiLdr(!gelapTerdeteksi(ldrRaw), now);
}

#if KIRIM_KE_BACKEND
void pastikanWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  uint32_t now = millis();
  if (now - lastWifi < 10000 && lastWifi != 0) return;
  lastWifi = now;
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

// Kirim kondisi terkini ke backend. Mengembalikan kode HTTP (200 = berhasil), -1 jika WiFi putus.
int kirimKeBackend(uint32_t sejakGerak) {
  if (WiFi.status() != WL_CONNECTED) return -1;
  String body = String("{\"suhu\":") + (isnan(suhu) ? String("null") : String(suhu, 1)) +
                ",\"lampu\":" + (lamp ? "true" : "false") +
                ",\"ac\":" + (ac ? "true" : "false") +
                ",\"orang\":" + (adaOrang ? "true" : "false") +
                ",\"detik_sejak_gerakan\":" + sejakGerak + "}";
  HTTPClient http;
  http.setTimeout(2000);
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  int kode = http.POST(body);
  http.end();
  return kode;
}
#endif

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_LDR, INPUT);
  pinMode(PIN_LAMPU, OUTPUT);
  tulisPinLampu(false);        // LED indikator mati dulu agar LDR dibaca murni
  dht.begin();

  delay(200);
  ldrRaw = digitalRead(PIN_LDR);
  ruanganTerang = kandidatTerang = !gelapTerdeteksi(ldrRaw);
  lamp = ruanganTerang;

#if KIRIM_KE_BACKEND
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifi = millis();
  Serial.print("Menyambung WiFi");
  uint32_t mulai = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - mulai < 20000) {
    delay(300);
    Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED
                   ? "\nWiFi tersambung: " + WiFi.localIP().toString()
                   : "\nWiFi belum tersambung, akan dicoba ulang otomatis");
#endif

  lastMotion = millis();   // anggap ada orang saat alat baru dinyalakan
}

void loop() {
  uint32_t now = millis();

#if KIRIM_KE_BACKEND
  pastikanWifi();
#endif

  // --- PIR: deteksi orang ---
  if (digitalRead(PIN_PIR) == HIGH) lastMotion = now;
  adaOrang = (now - lastMotion) < TIMEOUT_KOSONG;

  if (now - lastDht >= 2000) {
    lastDht = now;
    float t = dht.readTemperature();
    if (!isnan(t)) suhu = t;
  }

  // --- LDR: lampu ruangan, dibaca terpisah dari indikator PIR ---
  bool ledNyala = adaOrang;
  if (SAMPEL_LDR_LED_MATI && adaOrang) {
    if (sedangSampel) {
      ledNyala = false;                          // LED dipadamkan selama jendela sampel
      if (now - sampelMulai >= JENDELA_SAMPEL) {
        bacaLdr(now);                            // baca saat tidak ada cahaya LED
        sedangSampel = false;
        sampelTerakhir = now;
        ledNyala = true;
      }
    } else if (now - sampelTerakhir >= INTERVAL_SAMPEL) {
      sedangSampel = true;
      sampelMulai = now;
      ledNyala = false;
    }
  } else {
    sedangSampel = false;
    bacaLdr(now);                                // LED sudah mati, baca bebas
  }

  lamp = ruanganTerang;                          // lampu ruangan ON = terang
  ac   = acAktif(suhu, ac);
  uint32_t sejak = (now - lastMotion) / 1000;

  tulisPinLampu(ledNyala);                       // pin 33 = indikator orang

  // Pengiriman hanya melihat status stabil, bukan jendela sampel LED
  bool berubah = (lamp != lastLamp) || (ac != lastAc) || (adaOrang != lastAda);
  if (berubah || now - lastKirim >= JEDA_KIRIM) {
    lastKirim = now;
    lastLamp = lamp; lastAc = ac; lastAda = adaOrang;
#if KIRIM_KE_BACKEND
    lastKode = kirimKeBackend(sejak);
#endif
  }

  if (now - lastPrint >= 1000) {
    lastPrint = now;
    Serial.printf("LDR_DO=%d ruangan=%s suhu=%.1f lampu=%s AC=%s orang=%s (gerakan %lus lalu) kirim=HTTP %d\n",
                  ldrRaw, ruanganTerang ? "TERANG" : "GELAP", suhu,
                  lamp ? "ON" : "OFF", ac ? "ON" : "OFF",
                  adaOrang ? "ADA" : "KOSONG", (unsigned long)sejak, lastKode);
  }
  delay(20);
}