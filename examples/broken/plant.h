/* plant.h — shared wiring contract for the plant-cell example.
 * Same header as the working system in ../good — the faults in this
 * tree are in the .c files, which is exactly where wiring faults live.
 */
#ifndef PLANT_H
#define PLANT_H

#define SENSOR_NAME   "plant/sensor"
#define LOGGER_NAME   "plant/logger"

#define PULSE_CODE_SAMPLE     7
#define PULSE_CODE_HEARTBEAT  5

#define SENSOR_MSG_READ   1
#define SENSOR_MSG_CALIB  2

struct sensor_msg {
    unsigned short type;
    int channel;
};

struct sensor_reply {
    int status;
    int value_x100;
};

#endif
