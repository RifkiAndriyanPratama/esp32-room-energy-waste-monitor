#include <DHT.h>

#define PIN_DHT 4
#define PIN_LDR 34   // DO/OUT modul LDR 3-pin
#define PIN_PIR 27

DHT dht(PIN_DHT, DHT22);

// Konfigurasi
const float SUHU_NORMAL = 30.0;   // suhu ruangan normal
const float TURUN_ON    = 3.0;    // AC aktif jika suhu <= normal - 3
const float TURUN_OFF   = 1.0;    // AC mati jika suhu >= normal - 1
const bool  LDR_GELAP_HIGH = true;         // ubah ke false jika terbalik
const uint32_t TIMEOUT_KOSONG = 10000UL;   // 10 dtk tanpa gerakan = kosong
const uint32_t BATAS_ALERT    = 15000UL;   // 15 dtk boros = peringatan
const float WATT_LAMPU = 35, WATT_AC = 500, TARIF = 1500;  // Rp/kWh

// Logika
bool gelapTerdeteksi(int rawDigital) {
  bool isHigh = (rawDigital == HIGH);
  return LDR_GELAP_HIGH ? isHigh : !isHigh;
}

bool acAktif(float suhu, bool sebelumnya) {
  if (isnan(suhu)) return sebelumnya;
  if (suhu <= SUHU_NORMAL - TURUN_ON)  return true;
  if (suhu >= SUHU_NORMAL - TURUN_OFF) return false;
  return sebelumnya;// zona histeresis
}

double rupiahTerbuang(uint32_t lampuMs, uint32_t acMs) {
  double kwh = ((double)WATT_LAMPU * lampuMs + (double)WATT_AC * acMs) / 1000.0 / 3600000.0;
  return kwh * TARIF;
}

// variable status
uint32_t prevMs = 0, lastMotion = 0, lastDht = 0, lastPrint = 0;
uint32_t lampuMs = 0, acMs = 0, borosMs = 0;
bool lamp = false, ac = false, adaOrang = false, sudahKirim = false;
float suhu = NAN;

void kirimPeringatan(const String& pesan) {
  Serial.println("[PERINGATAN] " + pesan);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PIR, INPUT);
  pinMode(PIN_LDR, INPUT);
  dht.begin();
  lastMotion = millis();
  prevMs = millis();
}

void loop() {
  uint32_t now = millis();
  uint32_t dt = now - prevMs;
  prevMs = now;

  if (digitalRead(PIN_PIR) == HIGH) lastMotion = now;

  if (now - lastDht >= 2000) {
    lastDht = now;
    float t = dht.readTemperature();
    if (!isnan(t)) suhu = t;
  }

  int ldrRaw = digitalRead(PIN_LDR);
  bool gelap = gelapTerdeteksi(ldrRaw);
  lamp = !gelap; // gelap -> lampu OFF; terang -> lampu ON
  ac   = acAktif(suhu, ac);

  adaOrang = (now - lastMotion) < TIMEOUT_KOSONG;
  bool boros = !adaOrang && (lamp || ac);

  if (boros) {
    if (lamp) lampuMs += dt;
    if (ac)   acMs += dt;
    borosMs += dt;

    if (borosMs >= BATAS_ALERT && !sudahKirim) {
      sudahKirim = true;
      kirimPeringatan(String("Ruangan kosong, ") + (lamp ? "lampu " : "") + (ac ? "AC " : "") +
                      "menyala " + (borosMs / 1000) + " detik. Perkiraan terbuang Rp" +
                      String(rupiahTerbuang(lampuMs, acMs), 2));
    }
  } else {
    borosMs = 0;
    sudahKirim = false;
  }

  if (now - lastPrint >= 1000) {
    lastPrint = now;
    Serial.printf("LDR_DO=%d gelap=%d suhu=%.1f lampu=%s AC=%s orang=%s boros=%lus Rp=%.2f\n",
                  ldrRaw, gelap, suhu, lamp ? "ON" : "OFF", ac ? "ON" : "OFF",
                  adaOrang ? "ADA" : "KOSONG", (unsigned long)(borosMs / 1000),
                  rupiahTerbuang(lampuMs, acMs));
  }
  delay(20);
}
