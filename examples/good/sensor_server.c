/* sensor_server.c — the plant/sensor server.
 *
 * Registers the global name "plant/sensor" with name_attach(), then runs
 * the classic QNX dispatch loop: MsgReceive a request, do the work,
 * MsgReply so the client unblocks. A timer pulse (PULSE_CODE_SAMPLE)
 * drives periodic sampling on the same channel.
 *
 * Build with the QNX SDP 8.0 toolchain:  qcc -Vgcc_ntox86_64
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

int main(void)
{
    name_attach_t *attach;
    struct sensor_msg msg;
    struct sensor_reply reply;
    struct sigevent ev;
    timer_t timer_id;
    struct itimerspec itime;
    int rcvid;

    attach = name_attach(NULL, SENSOR_NAME, 0);
    if (attach == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }

    /* Periodic sampling pulse on the dispatch channel. */
    SIGEV_PULSE_INIT(&ev, attach->coid, SIGEV_PULSE_PRIO_INHERIT,
                     PULSE_CODE_SAMPLE, 0);
    if (TimerCreate(CLOCK_MONOTONIC, &ev, &timer_id) == -1) {
        perror("TimerCreate");
        return EXIT_FAILURE;
    }
    memset(&itime, 0, sizeof(itime));
    itime.it_value.tv_sec = 1;
    itime.it_interval.tv_sec = 1;
    TimerSettime(timer_id, 0, &itime, NULL);

    for (;;) {
        rcvid = MsgReceive(attach->chid, &msg, sizeof(msg), NULL);
        if (rcvid == -1) {
            if (errno == EINTR) continue;
            perror("MsgReceive");
            break;
        }
        if (rcvid == 0) {
            /* A pulse: sample the (simulated) sensor. */
            continue;
        }
        switch (msg.type) {
        case SENSOR_MSG_READ:
            reply.status = EOK;
            reply.value_x100 = 2313;   /* 23.13 degrees */
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
            break;
        case SENSOR_MSG_CALIB:
            reply.status = EOK;
            reply.value_x100 = 0;
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
            break;
        default:
            MsgError(rcvid, ENOSYS);
            break;
        }
    }

    name_detach(NULL, attach, 0);
    return EXIT_SUCCESS;
}
