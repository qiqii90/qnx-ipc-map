/* plant.h — shared wiring contract for the plant-cell example.
 *
 * Every endpoint name and pulse code in the system is defined here, once.
 * qnx-ipc-map resolves these #defines across the project, exactly so a
 * rename in this header is enough to re-wire (or mis-wire) the system.
 */
#ifndef PLANT_H
#define PLANT_H

#define SENSOR_NAME   "plant/sensor"
#define LOGGER_NAME   "plant/logger"

#define PULSE_CODE_SAMPLE     7
#define PULSE_CODE_HEARTBEAT  5

/* Message types for the sensor protocol. */
#define SENSOR_MSG_READ   1
#define SENSOR_MSG_CALIB  2

struct sensor_msg {
    unsigned short type;
    int channel;
};

struct sensor_reply {
    int status;
    int value_x100;   /* reading, hundredths */
};

#endif
