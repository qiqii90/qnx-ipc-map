/* monitor_client.c — the second client in the system.
 *
 * Reads the sensor like control_client does, and also reports the
 * reading to the logger. Two clients of plant/sensor, one client of
 * plant/logger: every registered name has a client, every client has
 * a server. That is what a CONNECTED audit looks like.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

struct log_msg {
    unsigned short type;
    char text[128];
};

int main(void)
{
    int sensor_coid, logger_coid;
    struct sensor_msg msg;
    struct sensor_reply reply;
    struct log_msg log;

    sensor_coid = name_open(SENSOR_NAME, 0);
    if (sensor_coid == -1) {
        perror("name_open sensor");
        return EXIT_FAILURE;
    }
    logger_coid = name_open(LOGGER_NAME, 0);
    if (logger_coid == -1) {
        perror("name_open logger");
        return EXIT_FAILURE;
    }

    msg.type = SENSOR_MSG_READ;
    msg.channel = 0;
    if (MsgSend(sensor_coid, &msg, sizeof(msg), &reply, sizeof(reply)) == -1) {
        perror("MsgSend sensor");
        return EXIT_FAILURE;
    }

    memset(&log, 0, sizeof(log));
    snprintf(log.text, sizeof(log.text), "reading=%d", reply.value_x100);
    if (MsgSend(logger_coid, &log, sizeof(log), NULL, 0) == -1) {
        perror("MsgSend logger");
        return EXIT_FAILURE;
    }

    name_close(sensor_coid);
    name_close(logger_coid);
    return EXIT_SUCCESS;
}
