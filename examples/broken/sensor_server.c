/* sensor_server.c — FAULT 1 lives here.
 *
 * The dispatch loop receives requests... and never replies to them.
 * Every client that MsgSends blocks forever in the REPLY state.
 * On the target this looks like "the whole cell froze at first use".
 * qnx-ipc-map flags it as RECEIVE_WITHOUT_REPLY.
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
    int rcvid;

    attach = name_attach(NULL, SENSOR_NAME, 0);
    if (attach == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }

    for (;;) {
        rcvid = MsgReceive(attach->chid, &msg, sizeof(msg), NULL);
        if (rcvid == -1) {
            if (errno == EINTR) continue;
            perror("MsgReceive");
            break;
        }
        if (rcvid == 0) continue;
        /* BUG: the reading is computed... and dropped on the floor.
         * There is no MsgReply/MsgError anywhere in this file. */
        printf("got a request of type %d, ignoring it\n", msg.type);
    }

    name_detach(NULL, attach, 0);
    return EXIT_SUCCESS;
}
