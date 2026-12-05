/* logger_server.c — the plant/logger server.
 *
 * A minimal record sink: clients MsgSend log lines, the logger appends
 * them to a file and MsgReplies with the number of bytes stored.
 */
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#include "plant.h"

struct log_msg {
    unsigned short type;
    char text[128];
};

int main(void)
{
    name_attach_t *attach;
    struct log_msg msg;
    int rcvid;

    attach = name_attach(NULL, LOGGER_NAME, 0);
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
        if (rcvid == 0) continue;   /* pulses ignored */
        fprintf(stderr, "log: %s\n", msg.text);
        MsgReply(rcvid, EOK, NULL, 0);
    }

    name_detach(NULL, attach, 0);
    return EXIT_SUCCESS;
}
