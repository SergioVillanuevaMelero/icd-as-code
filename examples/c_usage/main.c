/* Minimal example: encode a NavPosition message, then decode it again.
 *
 * Build (from the repository root):
 *   gcc -std=c99 -Wall -Wextra -Iexamples/generated/c \
 *       examples/c_usage/main.c examples/generated/c/demo_avionics.c -lm -o nav_demo
 */
#include <stdio.h>

#include "demo_avionics.h"

int main(void)
{
    demo_avionics_nav_position_t tx = {0};
    demo_avionics_nav_position_t rx;
    uint8_t frame[DEMO_AVIONICS_NAV_POSITION_SIZE];
    size_t i;

    tx.latitude = 40.4168;   /* Madrid */
    tx.longitude = -3.7038;
    tx.ground_speed = 120.0;
    tx.true_track = 45.0;
    tx.nav_mode = DEMO_AVIONICS_NAV_POSITION_NAV_MODE_GPS_IRS;
    tx.position_valid = true;

    if (demo_avionics_nav_position_pack(&tx, frame, sizeof frame) != DEMO_AVIONICS_OK) {
        fprintf(stderr, "pack failed\n");
        return 1;
    }
    printf("frame 0x%X:", (unsigned)DEMO_AVIONICS_NAV_POSITION_ID);
    for (i = 0u; i < sizeof frame; ++i) {
        printf(" %02X", frame[i]);
    }
    printf("\n");

    if (demo_avionics_nav_position_unpack(frame, sizeof frame, &rx) != DEMO_AVIONICS_OK) {
        fprintf(stderr, "unpack failed\n");
        return 1;
    }
    printf("lat %.7f lon %.7f gs %.1f kt trk %.2f deg mode %d valid %d\n",
           rx.latitude, rx.longitude, rx.ground_speed, rx.true_track, (int)rx.nav_mode,
           (int)rx.position_valid);
    return 0;
}
