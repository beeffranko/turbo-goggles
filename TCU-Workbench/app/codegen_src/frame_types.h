// Shared types for the TCU Workbench CAN bridge. Generated projects include this unchanged.
#pragma once
#include <stdint.h>

enum VarId : uint8_t {
  V_RPM, V_PEDAL, V_TORQUE, V_TORQUE_MAX, V_TORQUE_MIN, V_COOLANT, V_OIL, V_MAP, V_BARO,
  V_BRAKE, V_PADDLE_UP, V_PADDLE_DN, V_KICKDOWN, V_PEDAL_PRESSED, V_ENGINE_RUNNING, V_COUNT
};

enum SigSrc : uint8_t { SRC_CONST = 100, SRC_COUNTER = 101, SRC_INVERT = 102 };
enum CsType : uint8_t { CS_NONE = 0, CS_SUM8 = 1, CS_XOR8 = 2, CS_CRC8 = 3 };
enum InSrc : uint8_t { IN_CONST = 0, IN_ANALOG = 1, IN_DIGITAL = 2, IN_PULSE = 3, IN_CAN = 4 };

struct SigDef {
  uint16_t start; uint8_t len; uint8_t intel; uint8_t is_signed;
  float factor; float offset;
  uint8_t src;      // VarId, or SRC_*
  float value;      // SRC_CONST value
  uint8_t ref;      // SRC_INVERT: index of referenced signal in same frame
  uint16_t max_counter;
};

struct FrameDef {
  uint32_t id; uint8_t dlc; uint16_t period_ms;
  uint8_t nsig; const SigDef* sigs;
  uint8_t cs_type; uint8_t cs_byte; uint8_t cs_add_id;
  uint8_t cs_init; uint8_t cs_xorout; uint8_t cs_poly;
  uint8_t init[8];
};

struct InputDef {
  uint8_t var; uint8_t source; int16_t pin;
  float v_min, v_max, out_min, out_max, divider;  // IN_ANALOG (sensor volts = pin volts * divider)
  float ppr;                                      // IN_PULSE pulses per crank revolution
  uint8_t active_low;                             // IN_DIGITAL
  float value;                                    // IN_CONST
  uint32_t can_id; uint16_t start; uint8_t len, intel, is_signed; float factor, offset; // IN_CAN
  float failsafe;                                 // used when a CAN/pulse input goes stale
};
