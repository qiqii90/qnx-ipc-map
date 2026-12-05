/* monitor_client.c — in this tree the monitor only reads the sensor.
 * (In ../good it also reports to the logger; here plant/logger has no
 * client at all, which is fault 4 over in logger_server.c.)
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
    printf("monitor sees: %d\n", reply.value_x100);

    name_close(coid);
    return EXIT_SUCCESS;
}
