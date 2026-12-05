/* control_client.c — FAULT 2 lives here.
 *
 * The client opens "plant/senosr" — a typo in a string literal, not
 * the shared SENSOR_NAME macro. No server registers that name, so the
 * name_open fails (or, with a blocking open variant, hangs) the first
 * time this runs on the target. qnx-ipc-map flags DANGLING_NAME_OPEN.
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

int main(void)
{
    int coid;
    struct sensor_msg msg;
    struct sensor_reply reply;

    coid = name_open("plant/senosr", 0);   /* BUG: typo, and not the macro */
    if (coid == -1) {
        perror("name_open");
        return EXIT_FAILURE;
    }

    msg.type = SENSOR_MSG_READ;
    msg.channel = 0;
    if (MsgSend(coid, &msg, sizeof(msg), &reply, sizeof(reply)) == -1) {
        perror("MsgSend");
        return EXIT_FAILURE;
    }
    printf("sensor reading: %d\n", reply.value_x100);

    name_close(coid);
    return EXIT_SUCCESS;
}
