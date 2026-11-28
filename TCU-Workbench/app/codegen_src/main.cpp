// TCU Workbench — ESP32-S3 standalone transmission CAN bridge.
// All vehicle-specific settings live in include/config.h (generated).
//
//   CAN OUT (to TCU / shifter): ESP32-S3 TWAI controller + SN65HVD230 / TJA1051
//   CAN IN  (optional, from ECU): MCP2515 over SPI (e.g. LilyGo T-2CAN second channel)
//
// BENCH USE ONLY until verified on your vehicle. A transmission that receives
// wrong torque or RPM data can select gears or apply clutches unexpectedly.
#include <Arduino.h>
#include "driver/twai.h"
#include "config.h"
#include "can_pack.h"

#if CAN_IN_ENABLED
#include <SPI.h>
#include <mcp2515.h>
static MCP2515* mcp = nullptr;
#endif

static float vars[V_COUNT];
static uint32_t frame_counter[FRAME_COUNT];
static uint32_t frame_due[FRAME_COUNT];
static uint32_t input_seen_ms[INPUT_COUNT];
static uint32_t tx_ok = 0, tx_fail = 0, rx_in = 0, rx_out = 0;

// ------------------------------------------------------------------ pulse RPM
static volatile uint32_t pulse_last_us = 0, pulse_period_us = 0;
static void IRAM_ATTR pulse_isr() {
  uint32_t now = micros();
  uint32_t dt = now - pulse_last_us;
  if (dt > PULSE_DEBOUNCE_US) { pulse_period_us = dt; pulse_last_us = now; }
}

static float read_input(uint8_t i) {
  const InputDef& in = INPUTS[i];
  switch (in.source) {
    case IN_CONST: return in.value;
    case IN_ANALOG: {
      float v = analogReadMilliVolts(in.pin) / 1000.0f * in.divider;
      float t = (v - in.v_min) / (in.v_max - in.v_min);
      if (t < 0) t = 0;
      if (t > 1) t = 1;
      return in.out_min + t * (in.out_max - in.out_min);
    }
    case IN_DIGITAL: {
      int lvl = digitalRead(in.pin);
      return (in.active_low ? (lvl == LOW) : (lvl == HIGH)) ? 1.0f : 0.0f;
    }
    case IN_PULSE: {
      noInterrupts();
      uint32_t per = pulse_period_us, last = pulse_last_us;
      interrupts();
      if (per == 0 || (micros() - last) > PULSE_TIMEOUT_US) return in.failsafe;
      return 60.0e6f / ((float)per * in.ppr);
    }
    case IN_CAN:
      if (millis() - input_seen_ms[i] > CAN_IN_TIMEOUT_MS) return in.failsafe;
      return vars[in.var];  // updated by poll_can_in()
  }
  return in.failsafe;
}

#if CAN_IN_ENABLED
static void poll_can_in() {
  struct can_frame f;
  while (mcp->readMessage(&f) == MCP2515::ERROR_OK) {
    rx_in++;
    uint32_t id = f.can_id & (f.can_id & CAN_EFF_FLAG ? CAN_EFF_MASK : CAN_SFF_MASK);
    for (uint8_t i = 0; i < INPUT_COUNT; i++) {
      const InputDef& in = INPUTS[i];
      if (in.source != IN_CAN || in.can_id != id) continue;
      vars[in.var] = canpack::unpack_phys(f.data, f.can_dlc, in.start, in.len, in.intel, in.is_signed,
                                          in.factor, in.offset);
      input_seen_ms[i] = millis();
    }
  }
}
#endif

// ------------------------------------------------------------- torque model
static void compute_derived() {
  float rpm = vars[V_RPM];
  float pedal = vars[V_PEDAL];
  if (pedal < 0) pedal = 0;
  if (pedal > 100) pedal = 100;
  float curve = canpack::interp(TQ_RPM, TQ_NM, TQ_POINTS, rpm) * (TORQUE_SCALE_PCT / 100.0f);
  float demand = powf(pedal / 100.0f, PEDAL_GAMMA);
  float tq = (rpm < ENGINE_RUNNING_RPM) ? 0.0f : TORQUE_IDLE_NM + (curve - TORQUE_IDLE_NM) * demand;
  if (pedal < 1.0f && rpm > ENGINE_RUNNING_RPM) tq = TORQUE_OVERRUN_NM;  // closed-throttle drag
  vars[V_TORQUE] = tq;
  vars[V_TORQUE_MAX] = curve;
  vars[V_TORQUE_MIN] = TORQUE_MIN_NM;
  vars[V_KICKDOWN] = pedal >= KICKDOWN_PCT ? 1 : 0;
  vars[V_PEDAL_PRESSED] = pedal > 1.0f ? 1 : 0;
  vars[V_ENGINE_RUNNING] = rpm > ENGINE_RUNNING_RPM ? ENGINE_RUNNING_VALUE : 0;
}

// --------------------------------------------------------------------- TWAI
static void twai_begin() {
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)CAN_OUT_TX_PIN, (gpio_num_t)CAN_OUT_RX_PIN,
                                                        TWAI_MODE_NORMAL);
  g.tx_queue_len = 32;
  g.rx_queue_len = 32;
  twai_timing_config_t t = CAN_OUT_TIMING;
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) {
    Serial.println("[bridge] TWAI init FAILED - check transceiver wiring/pins");
  }
}

static void twai_service() {
  twai_status_info_t st;
  if (twai_get_status_info(&st) != ESP_OK) return;
  if (st.state == TWAI_STATE_BUS_OFF) twai_initiate_recovery();
  else if (st.state == TWAI_STATE_STOPPED) twai_start();
  twai_message_t m;
  while (twai_receive(&m, 0) == ESP_OK) rx_out++;  // TCU/GWS traffic; decode here if needed
}

static void send_frames() {
  uint32_t now = millis();
  for (uint8_t i = 0; i < FRAME_COUNT; i++) {
    if ((int32_t)(now - frame_due[i]) < 0) continue;
    frame_due[i] += FRAMES[i].period_ms;
    if ((int32_t)(now - frame_due[i]) > 0) frame_due[i] = now + FRAMES[i].period_ms;  // catch up after stall
    twai_message_t m = {};
    m.identifier = FRAMES[i].id;
    m.extd = FRAMES[i].id > 0x7FF;
    m.data_length_code = FRAMES[i].dlc;
    canpack::build_frame(FRAMES[i], vars, frame_counter[i]++, m.data);
    if (twai_transmit(&m, 0) == ESP_OK) tx_ok++; else tx_fail++;
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("[bridge] %s  profile=%s  out=%d bps\n", BRIDGE_NAME, BRIDGE_PROFILE, CAN_OUT_BITRATE);
  for (uint8_t i = 0; i < V_COUNT; i++) vars[i] = 0;
  for (uint8_t i = 0; i < INPUT_COUNT; i++) {
    const InputDef& in = INPUTS[i];
    vars[in.var] = in.failsafe;
    if (in.source == IN_DIGITAL) pinMode(in.pin, in.active_low ? INPUT_PULLUP : INPUT_PULLDOWN);
    if (in.source == IN_ANALOG) { pinMode(in.pin, INPUT); analogSetPinAttenuation(in.pin, ADC_11db); }
    if (in.source == IN_PULSE) { pinMode(in.pin, INPUT); attachInterrupt(digitalPinToInterrupt(in.pin), pulse_isr, PULSE_EDGE); }
  }
  twai_begin();
#if CAN_IN_ENABLED
  SPI.begin(CAN_IN_SCK, CAN_IN_MISO, CAN_IN_MOSI, CAN_IN_CS);
  mcp = new MCP2515(CAN_IN_CS, 10000000, &SPI);
  mcp->reset();
  mcp->setBitrate(CAN_IN_SPEED, CAN_IN_CLOCK);
  mcp->setNormalMode();
#endif
  uint32_t now = millis();
  for (uint8_t i = 0; i < FRAME_COUNT; i++) frame_due[i] = now + i;  // stagger frames by 1 ms
}

void loop() {
#if CAN_IN_ENABLED
  poll_can_in();
#endif
  for (uint8_t i = 0; i < INPUT_COUNT; i++) vars[INPUTS[i].var] = read_input(i);
  compute_derived();
  send_frames();
  twai_service();

  static uint32_t last_print = 0;
  if (millis() - last_print > 500) {
    last_print = millis();
    Serial.printf("rpm=%.0f pedal=%.1f%% tq=%.1fNm clt=%.0fC brk=%d +%d/-%d | tx ok=%lu fail=%lu rx_in=%lu rx_out=%lu\n",
                  vars[V_RPM], vars[V_PEDAL], vars[V_TORQUE], vars[V_COOLANT], (int)vars[V_BRAKE],
                  (int)vars[V_PADDLE_UP], (int)vars[V_PADDLE_DN], (unsigned long)tx_ok, (unsigned long)tx_fail,
                  (unsigned long)rx_in, (unsigned long)rx_out);
  }
  delay(1);
}
