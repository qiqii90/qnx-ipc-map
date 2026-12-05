/* heartbeat.c — a raw-channel process (no name_attach).
 *
 * Creates its own channel with ChannelCreate, arms a timer that
 * delivers PULSE_CODE_HEARTBEAT pulses to it, counts them with
 * MsgReceivePulse, and destroys the channel on exit. Exercises the
 * raw ChannelCreate/ChannelDestroy side of the topology.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/neutrino.h>

#include "plant.h"

int main(void)
{
    int chid, beats = 0;
    struct sigevent ev;
    struct _pulse pulse;
    timer_t timer_id;
    struct itimerspec itime;

    chid = ChannelCreate(0);
    if (chid == -1) {
        perror("ChannelCreate");
        return EXIT_FAILURE;
    }

    SIGEV_PULSE_INIT(&ev, ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0),
                     SIGEV_PULSE_PRIO_INHERIT, PULSE_CODE_HEARTBEAT, 0);
    if (TimerCreate(CLOCK_MONOTONIC, &ev, &timer_id) == -1) {
        perror("TimerCreate");
        ChannelDestroy(chid);
        return EXIT_FAILURE;
    }
    memset(&itime, 0, sizeof(itime));
    itime.it_value.tv_sec = 1;
    itime.it_interval.tv_sec = 1;
    TimerSettime(timer_id, 0, &itime, NULL);

    while (beats < 3) {
        if (MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL) == -1) {
            perror("MsgReceivePulse");
            break;
        }
        if (pulse.code == PULSE_CODE_HEARTBEAT) beats++;
    }

    ChannelDestroy(chid);
    return EXIT_SUCCESS;
}
