// DBC-convention signal packing (Intel/Motorola), counters and checksums.
// Mirrors app/canpack.py in TCU Workbench; host-testable (no Arduino deps).
#pragma once
#include <math.h>
#include <string.h>
#include "frame_types.h"

namespace canpack {

inline void bit_positions(uint16_t start, uint8_t len, bool intel, uint16_t* out_lsb_first) {
  if (intel) { for (uint8_t i = 0; i < len; i++) out_lsb_first[i] = start + i; return; }
  uint16_t msb_first[64];
  uint16_t p = start;
  for (uint8_t k = 0; k < len; k++) { msb_first[k] = p; p = (p % 8 == 0) ? p + 15 : p - 1; }
  for (uint8_t i = 0; i < len; i++) out_lsb_first[i] = msb_first[len - 1 - i];
}

inline void pack_raw(uint8_t* d, uint8_t dlc, uint16_t start, uint8_t len, bool intel, uint64_t raw) {
  uint16_t pos[64];
  bit_positions(start, len, intel, pos);
  for (uint8_t i = 0; i < len; i++) {
    uint16_t byte = pos[i] / 8, bit = pos[i] % 8;
    if (byte >= dlc) continue;
    if ((raw >> i) & 1ULL) d[byte] |= (1u << bit); else d[byte] &= ~(1u << bit);
  }
}

inline int64_t unpack_raw(const uint8_t* d, uint8_t dlc, uint16_t start, uint8_t len, bool intel, bool is_signed) {
  uint16_t pos[64];
  bit_positions(start, len, intel, pos);
  uint64_t raw = 0;
  for (uint8_t i = 0; i < len; i++) {
    uint16_t byte = pos[i] / 8, bit = pos[i] % 8;
    if (byte < dlc && ((d[byte] >> bit) & 1)) raw |= (1ULL << i);
  }
  if (is_signed && len < 64 && (raw & (1ULL << (len - 1)))) return (int64_t)raw - (int64_t)(1ULL << len);
  return (int64_t)raw;
}

inline uint64_t phys_to_raw(float v, uint8_t len, bool is_signed, float factor, float offset) {
  // round-half-even like Python's round() so host tests match bit-for-bit
  double r = nearbyint(((double)v - (double)offset) / (double)factor);
  double lo = is_signed ? -ldexp(1.0, len - 1) : 0.0;
  double hi = is_signed ? ldexp(1.0, len - 1) - 1.0 : ldexp(1.0, len) - 1.0;
  if (r < lo) r = lo;
  if (r > hi) r = hi;
  int64_t ri = (int64_t)r;
  uint64_t mask = (len >= 64) ? ~0ULL : ((1ULL << len) - 1);
  return (uint64_t)ri & mask;
}

inline float unpack_phys(const uint8_t* d, uint8_t dlc, uint16_t start, uint8_t len, bool intel,
                         bool is_signed, float factor, float offset) {
  return (float)unpack_raw(d, dlc, start, len, intel, is_signed) * factor + offset;
}

inline uint8_t crc8(const uint8_t* b, uint8_t n, uint8_t poly, uint8_t init, uint8_t xorout) {
  uint8_t crc = init;
  for (uint8_t i = 0; i < n; i++) {
    crc ^= b[i];
    for (uint8_t k = 0; k < 8; k++) crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ poly) : (uint8_t)(crc << 1);
  }
  return crc ^ xorout;
}

inline uint8_t checksum(const FrameDef& f, const uint8_t* d) {
  uint8_t body[10]; uint8_t n = 0;
  if (f.cs_add_id) { body[n++] = f.id & 0xFF; body[n++] = (f.id >> 8) & 0xFF; }
  for (uint8_t i = 0; i < f.dlc; i++) if (i != f.cs_byte) body[n++] = d[i];
  switch (f.cs_type) {
    case CS_SUM8: { uint32_t s = f.cs_init; for (uint8_t i = 0; i < n; i++) s += body[i]; return (uint8_t)s; }
    case CS_XOR8: { uint8_t x = f.cs_init; for (uint8_t i = 0; i < n; i++) x ^= body[i]; return x; }
    case CS_CRC8: return crc8(body, n, f.cs_poly, f.cs_init, f.cs_xorout);
    default: return d[f.cs_byte];
  }
}

inline void build_frame(const FrameDef& f, const float* vars, uint32_t counter, uint8_t* out) {
  memcpy(out, f.init, 8);
  for (uint8_t s = 0; s < f.nsig; s++) {
    const SigDef& g = f.sigs[s];
    uint64_t raw;
    if (g.src == SRC_COUNTER) {
      raw = counter % ((uint32_t)g.max_counter + 1);
    } else if (g.src == SRC_INVERT) {
      const SigDef& r = f.sigs[g.ref];
      uint64_t v = (uint64_t)unpack_raw(out, f.dlc, r.start, r.len, r.intel, false);
      raw = v ^ ((1ULL << g.len) - 1);
    } else {
      float v = (g.src == SRC_CONST) ? g.value : vars[g.src];
      raw = phys_to_raw(v, g.len, g.is_signed, g.factor, g.offset);
    }
    pack_raw(out, f.dlc, g.start, g.len, g.intel, raw);
  }
  if (f.cs_type != CS_NONE) out[f.cs_byte] = checksum(f, out);
}

inline float interp(const float* xs, const float* ys, uint8_t n, float x) {
  if (x <= xs[0]) return ys[0];
  for (uint8_t i = 1; i < n; i++)
    if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
  return ys[n - 1];
}

}  // namespace canpack
