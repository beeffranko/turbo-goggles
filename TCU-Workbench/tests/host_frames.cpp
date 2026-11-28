// Host harness: prints FRAMES built by can_pack.h for values given on argv.
// argv: rpm pedal torque torque_max torque_min coolant oil map baro brake pu pd kd pp er counter
#include <stdio.h>
#include <stdlib.h>
#include "config.h"
#include "can_pack.h"
int main(int argc, char** argv) {
  float vars[V_COUNT] = {0};
  for (int i = 0; i < V_COUNT && i + 1 < argc; i++) vars[i] = (float)atof(argv[i + 1]);
  uint32_t counter = argc > V_COUNT + 1 ? (uint32_t)atoi(argv[V_COUNT + 1]) : 0;
  for (int f = 0; f < FRAME_COUNT; f++) {
    uint8_t d[8];
    canpack::build_frame(FRAMES[f], vars, counter, d);
    printf("%X", (unsigned)FRAMES[f].id);
    for (int i = 0; i < FRAMES[f].dlc; i++) printf(" %02x", d[i]);
    printf("\n");
  }
  float tq = canpack::interp(TQ_RPM, TQ_NM, TQ_POINTS, 3000.0f);
  printf("interp3000 %.3f\n", tq);
  return 0;
}
