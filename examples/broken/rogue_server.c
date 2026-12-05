/* rogue_server.c — FAULT 3 lives here.
 *
 * A second process registers the SAME global name as sensor_server.
 * In the QNX global name space the two registrations collide: which
 * server a client reaches becomes an accident of start order.
 * qnx-ipc-map flags DUPLICATE_ATTACH.
 */
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

int main(void)
{
    name_attach_t *attach;
    struct sensor_msg msg;
    struct sensor_reply reply;
    int rcvid;

    attach = name_attach(NULL, "plant/sensor", 0);  /* BUG: already taken */
    if (attach == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }

    for (;;) {
        rcvid = MsgReceive(attach->chid, &msg, sizeof(msg), NULL);
        if (rcvid <= 0) continue;
        reply.status = EOK;
        reply.value_x100 = -999;   /* wrong on purpose: not the sensor */
        MsgReply(rcvid, EOK, &reply, sizeof(reply));
    }

    name_detach(NULL, attach, 0);
    return EXIT_SUCCESS;
}
