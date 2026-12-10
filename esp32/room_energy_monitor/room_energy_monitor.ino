#include <DHT.h>

#define KIRIM_KE_BACKEND true   // false = data hanya dicetak ke Serial

#if KIRIM_KE_BACKEND
  #include <WiFi.h>
  #include <HTTPClient.h>
  #include "secrets.h"
#endif

#define PIN_DHT 4
#define PIN_LDR 34   // DO/OUT modul LDR 3-pin
#define PIN_PIR 27

DHT dht(PIN_DHT, DHT22);

// Konfigurasi
const float SUHU_NORMAL = 30.0;
const float TURUN_ON    = 3.0;
const float TURUN_OFF   = 1.0;
const bool  LDR_GELAP_HIGH = true;
const uint32_t TIMEOUT_KOSONG = 10000UL;   // 10 dtk tanpa gerakan = kosong
const uint32_t JEDA_KIRIM     = 2000UL;    // kirim berkala tiap 2 dtk, dan langsung saat ada perubahan

// Logika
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

// variabel status
uint32_t lastMotion = 0, lastDht = 0, lastPrint = 0, lastWifi = 0, lastKirim = 0;
bool lamp = false, ac = false, adaOrang = false;
bool lastLamp = false, lastAc = false, lastAda = true;
int lastKode = 0;
float suhu = NAN;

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
  http.setTimeout(2000);                    // jangan menahan program lama jika laptop tidak merespons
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
  dht.begin();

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

  if (digitalRead(PIN_PIR) == HIGH) lastMotion = now;

  if (now - lastDht >= 2000) {
    lastDht = now;
    float t = dht.readTemperature();
    if (!isnan(t)) suhu = t;
  }

  int ldrRaw = digitalRead(PIN_LDR);
  bool gelap = gelapTerdeteksi(ldrRaw);
  lamp = !gelap;
  ac   = acAktif(suhu, ac);
  adaOrang = (now - lastMotion) < TIMEOUT_KOSONG;
  uint32_t sejak = (now - lastMotion) / 1000;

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
    Serial.printf("LDR_DO=%d gelap=%d suhu=%.1f lampu=%s AC=%s orang=%s (gerakan %lus lalu) kirim=HTTP %d\n",
                  ldrRaw, gelap, suhu, lamp ? "ON" : "OFF", ac ? "ON" : "OFF",
                  adaOrang ? "ADA" : "KOSONG", (unsigned long)sejak, lastKode);
  }
  delay(20);
}
