/* control_client.c — reads the sensor through the global name.
 *
 * name_open() finds the server that name_attach() registered; MsgSend
 * blocks until the server MsgReplies. If the name in plant.h and the
 * name the server registered ever disagree, this client is the one
 * that hangs — which is why the wiring is worth checking on the host.
 */
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

int main(void)
{
    int coid;
    struct sensor_msg msg;
    struct sensor_reply reply;

    coid = name_open(SENSOR_NAME, 0);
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
    printf("sensor reading: %d.%02d\n",
           reply.value_x100 / 100, abs(reply.value_x100 % 100));

    name_close(coid);
    return EXIT_SUCCESS;
}
