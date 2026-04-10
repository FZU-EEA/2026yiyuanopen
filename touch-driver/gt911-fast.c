/*
 * GT911 fast I2C polling touch reader.
 * Reads touch data and writes to a FIFO for Python to consume.
 * Much faster than Python I2C access.
 * Usage: gt911-fast /tmp/touch.fifo
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <linux/i2c-dev.h>
#include <time.h>
#include <signal.h>
#include <sys/stat.h>

#define I2C_BUS "/dev/i2c-4"
#define I2C_ADDR 0x14
#define REG_STATUS 0x814E
#define REG_POINT_BASE 0x8150
#define MAX_POINTS 5

static volatile int running = 1;
static void sighandler(int sig) { running = 0; }

static int i2c_write_reg16(int fd, unsigned short reg, unsigned char *data, int len) {
    unsigned char buf[len + 2];
    buf[0] = (reg >> 8) & 0xFF;
    buf[1] = reg & 0xFF;
    if (data && len > 0) memcpy(buf + 2, data, len);
    return write(fd, buf, len + 2);
}

static int i2c_read_reg16(int fd, unsigned short reg, unsigned char *data, int len) {
    unsigned char addr[2] = { (reg >> 8) & 0xFF, reg & 0xFF };
    if (write(fd, addr, 2) != 2) return -1;
    return read(fd, data, len);
}

int main(int argc, char *argv[]) {
    const char *fifo_path = argc > 1 ? argv[1] : "/tmp/touch.fifo";

    signal(SIGINT, sighandler);
    signal(SIGTERM, sighandler);

    /* Open I2C */
    int i2c = open(I2C_BUS, O_RDWR);
    if (i2c < 0) { perror("open i2c"); return 1; }
    if (ioctl(i2c, I2C_SLAVE_FORCE, I2C_ADDR) < 0) { perror("ioctl"); return 1; }

    /* Verify GT911 */
    unsigned char pid[4];
    i2c_read_reg16(i2c, 0x8140, pid, 4);
    fprintf(stderr, "GT911 Product: %c%c%c\n", pid[0], pid[1], pid[2]);

    /* Create FIFO */
    unlink(fifo_path);
    mkfifo(fifo_path, 0666);

    /* Open FIFO non-blocking for write */
    int fifo = open(fifo_path, O_WRONLY | O_NONBLOCK);
    if (fifo < 0) {
        /* Need reader first, open in blocking mode briefly */
        fprintf(stderr, "Waiting for FIFO reader on %s...\n", fifo_path);
        fifo = open(fifo_path, O_WRONLY);
        if (fifo < 0) { perror("open fifo"); return 1; }
    }

    fprintf(stderr, "Polling at max speed...\n");

    unsigned char zero = 0;
    unsigned char buf[1 + MAX_POINTS * 8]; /* status + point data */
    struct timespec ts = { 0, 2000000 }; /* 2ms = 500Hz max */

    while (running) {
        if (i2c_read_reg16(i2c, REG_STATUS, buf, 1 + MAX_POINTS * 8) < 0) {
            nanosleep(&ts, NULL);
            continue;
        }

        unsigned char status = buf[0];
        int count = status & 0x0F;
        int ready = (status >> 7) & 1;

        if (ready && count > 0 && count <= MAX_POINTS) {
            /* Format: "count x1 y1 x2 y2 ... \n" */
            char line[256];
            int pos = sprintf(line, "%d", count);
            for (int i = 0; i < count && i < MAX_POINTS; i++) {
                unsigned char *p = &buf[1 + i * 8];
                /* GT911 point format: track_id(1) + x_lo(1) + x_hi(1) + y_lo(1) + y_hi(1) + size_lo(1) + size_hi(1) + reserved(1) */
                int raw_x = p[1] | (p[2] << 8);
                int raw_y = p[3] | (p[4] << 8);
                /* Landscape -> portrait: swap + mirror X */
                int sx = 800 - raw_y;
                int sy = raw_x;
                if (sx < 0) sx = 0;
                if (sx > 800) sx = 800;
                if (sy < 0) sy = 0;
                if (sy > 1280) sy = 1280;
                pos += sprintf(line + pos, " %d %d", sx, sy);
            }
            line[pos++] = '\n';
            write(fifo, line, pos);

            /* Clear status */
            i2c_write_reg16(i2c, REG_STATUS, &zero, 1);
        } else if (ready) {
            /* Touch released */
            write(fifo, "0\n", 2);
            i2c_write_reg16(i2c, REG_STATUS, &zero, 1);
        }

        nanosleep(&ts, NULL);
    }

    close(fifo);
    close(i2c);
    unlink(fifo_path);
    fprintf(stderr, "Exit.\n");
    return 0;
}
