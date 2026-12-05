/* logger_server.c — FAULT 4 (the quiet one) lives here.
 *
 * This server is fine in itself — it registers plant/logger and
 * replies properly. But in this tree no client ever opens
 * plant/logger, so it runs forever serving nobody: an orphan.
 * qnx-ipc-map flags ORPHAN_NAME_ATTACH as a warning.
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
            break;
        }
        if (rcvid == 0) continue;
        fprintf(stderr, "log: %s\n", msg.text);
        MsgReply(rcvid, EOK, NULL, 0);
    }

    name_detach(NULL, attach, 0);
    return EXIT_SUCCESS;
}
