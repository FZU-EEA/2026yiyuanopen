/**
 * glove_app.c - AR glove firmware on FCM360W (ECR6600F), native SDK build.
 *
 * Implements ar-network-spec 21 (glove BLE protocol) natively:
 *   - 128-bit project UUIDs + membership UUID in ADV (the CLI path could not)
 *   - binary framed input (SOF/LEN/CRC8/EOF), 36-byte raw-IMU payload, 100 Hz
 *   - sensors read over 400 kHz I2C: MPU6500 (0x68) + ADS1115 (0x48, 4 flex,
 *     mux round-robin) + on-chip AUX ADC (5th flex)
 *
 * Evidence base: FCM360W_BLE修复报告.md + 22-glove-fcm360w-implementation.md.
 */

#include <string.h>
#include <stdint.h>
#include <stdbool.h>

#include "oshal.h"
#include "os_task_config.h"
#include "bluetooth.h"
#include "ble_thread.h"
#include "chip_pinmux.h"
#include "chip_memmap.h"
#include "i2c.h"
#include "hal_adc.h"

/* ------------------------------------------------------------------ */
/* timeout-safe I2C transactions (the SDK driver busy-waits forever    */
/* with IRQs off -> watchdog reset on any stall; we drive the          */
/* ATCIIC100 registers ourselves, keep IRQs on, and time out)          */
/* ------------------------------------------------------------------ */
typedef struct {
    volatile unsigned int IdRev, rev0[3], Cfg, IntEn, Status, Addr,
                          Data, Ctrl, Cmd, Setup, TPM;
} glove_i2c_regs_t;
#define GI2C ((glove_i2c_regs_t *)MEM_BASE_I2C)
#define GI2C_CMD_ISSUE   1
#define GI2C_CMD_CLRFIFO 4
#define GF_FIFOEMPTY 0x001
#define GF_FIFOFULL  0x002
#define GF_CMPL      0x200
#define GF_BUSY      0x800

static int gi2c_wait(unsigned int mask, int want_set, int us_total)
{
    while (us_total > 0) {
        unsigned int f = GI2C->Status & mask;
        if ((want_set && f) || (!want_set && !f))
            return 0;
        os_usdelay(20);
        us_total -= 20;
    }
    return -1;
}

static unsigned int s_i2c_errs = 0;

static int gi2c_fail(const char *what)
{
    s_i2c_errs++;
    if ((s_i2c_errs & 0x3F) == 1)                   /* rate-limit: 1 in 64 */
        os_printf(LM_APP, LL_ERR, "[glove] i2c %s timeout, status=0x%04x (n=%u)\n",
                  what, GI2C->Status, s_i2c_errs);
    GI2C->Cmd = GI2C_CMD_CLRFIFO;
    GI2C->Status = 0x7FFF;                          /* clear all flags */
    return -1;
}

static int gi2c_write(unsigned int addr, const uint8_t *buf, int len)
{
    int i;
    GI2C->Status = 0x7FFF;
    GI2C->Addr = addr;
    GI2C->Ctrl = 0x1E00 | 0x000 | (unsigned int)len;    /* TX dir */
    GI2C->Cmd = GI2C_CMD_ISSUE;
    for (i = 0; i < len; i++) {
        if (gi2c_wait(GF_FIFOFULL, 0, 5000) != 0)
            return gi2c_fail("tx fifo");
        GI2C->Data = buf[i];
    }
    if (gi2c_wait(GF_CMPL, 1, 10000) != 0)
        return gi2c_fail("tx cmpl");
    GI2C->Status = GF_CMPL;
    return 0;
}

static int gi2c_read_reg(unsigned int addr, uint8_t reg, uint8_t *out, int len)
{
    int i;
    if (gi2c_write(addr, &reg, 1) != 0)
        return -1;
    GI2C->Ctrl = 0x1E00 | 0x100 | (unsigned int)len;    /* RX dir */
    GI2C->Cmd = GI2C_CMD_ISSUE;
    for (i = 0; i < len; i++) {
        if (gi2c_wait(GF_FIFOEMPTY, 0, 5000) != 0)
            return gi2c_fail("rx fifo");
        out[i] = (uint8_t)GI2C->Data;
    }
    if (gi2c_wait(GF_CMPL, 1, 10000) != 0)
        return gi2c_fail("rx cmpl");
    GI2C->Status = GF_CMPL;
    return 0;
}

/* ------------------------------------------------------------------ */
/* configuration                                                       */
/* ------------------------------------------------------------------ */
#define GLOVE_HAND          0                       /* 0 = glove_L, 1 = glove_R */
#define GLOVE_NAME          (GLOVE_HAND ? "glove_R" : "glove_L")
#define GLOVE_RATE_HZ_DEF   100
#define GLOVE_FW_VER        1
/* which AUX-ADC input the 5th flex sits on; fix after on-board probe */
#define GLOVE_FLEX4_A_SEL   DRV_ADC_A_INPUT_GPIO_0

#define MPU_ADDR            0x68
#define ADS_ADDR            0x48

/* spec 21 section 2.1 UUIDs, little-endian byte order for uuid128[] */
#define GLOVE_UUID_BYTES(b0) { (b0), 0x00, 0x3a, 0x5b, 0x6f, 0x9d, 0x10, 0x9a, \
                               0x3e, 0x4c, 0x21, 0x9b, 0x00, 0x7a, 0x8e, 0x5c }
static const uint8_t UUID_MEMBER[16] = GLOVE_UUID_BYTES(0x00);  /* ...0000 */
static const uint8_t UUID_SVC[16]    = GLOVE_UUID_BYTES(0x01);  /* ...0001 */
static const uint8_t UUID_INPUT[16]  = GLOVE_UUID_BYTES(0x02);  /* ...0002 */
static const uint8_t UUID_STATUS[16] = GLOVE_UUID_BYTES(0x03);  /* ...0003 */
static const uint8_t UUID_CTRL[16]   = GLOVE_UUID_BYTES(0x04);  /* ...0004 */

/* spec 21 section 7 control commands */
#define CMD_HAPTIC          0x01
#define CMD_CALIB_START     0x02
#define CMD_CAPTURE_OPEN    0x03
#define CMD_CAPTURE_FIST    0x04
#define CMD_ZERO_IMU        0x05
#define CMD_SET_RATE        0x06
#define CMD_SET_RAW_IMU     0x07
#define CMD_SLEEP           0x08
#define CMD_WAKE            0x09

/* ------------------------------------------------------------------ */
/* state                                                               */
/* ------------------------------------------------------------------ */
static ECR_BLE_GATTS_PARAMS_T   s_gatt;
static ECR_BLE_SERVICE_PARAMS_T s_service[1];
static ECR_BLE_CHAR_PARAMS_T    s_char[3];          /* 0=input 1=status 2=ctrl */

static volatile uint16_t s_conn      = ECR_BLE_GATT_INVALID_HANDLE;
static volatile bool     s_connected = false;
static volatile int      s_tx_credit = 0;           /* notify flow control:
                                                       bounded in-flight frames
                                                       -> bounded latency */
#define GLOVE_TX_CREDITS 2
static volatile bool     s_input_on  = false;       /* input CCCD subscribed   */
static volatile bool     s_status_on = false;       /* status CCCD subscribed  */
static volatile bool     s_paused    = false;       /* CMD_SLEEP               */
static volatile uint8_t  s_rate_hz   = GLOVE_RATE_HZ_DEF;
static volatile bool     s_inited    = false;

/* calibration: per-finger raw min/max (auto-learn until host calibrates) */
static int32_t s_cal_min[5];
static int32_t s_cal_max[5];

static int glove_task_handle;

/* stack-internal connection validity check (used by vendor demos before
 * notify to avoid racing a disconnect) */
extern uint8_t gapc_get_conidx(uint16_t conhdl);
#ifndef ECR_BLE_INVALID_CONIDX
#define ECR_BLE_INVALID_CONIDX 0xFF
#endif

static int glove_link_ok(void)
{
    return s_connected
        && gapc_get_conidx(s_conn) != ECR_BLE_INVALID_CONIDX;
}

/* ------------------------------------------------------------------ */
/* flex[4] via AUX ADC with RF-block context save/restore.             */
/* The aux ADC shares analog registers with the BLE radio; reading it  */
/* in VREF-buffer mode without restoring them crashes the BLE host     */
/* (ble-task trap right after the next GATT op — measured).            */
/* ------------------------------------------------------------------ */
#define GLOVE_REG(a)        (*(volatile unsigned int *)(a))
#define GLOVE_RFC_BASE      0x00203000u
#define GLOVE_AUX_ADC_0     (GLOVE_RFC_BASE + 0x7C)
#define GLOVE_AUX_ADC_1     (GLOVE_RFC_BASE + 0x80)
#define GLOVE_RF_CTRL_38    (GLOVE_RFC_BASE + 0x98)

static int flex4_read_mv(void)
{
    unsigned int s_a0 = GLOVE_REG(GLOVE_AUX_ADC_0);
    unsigned int s_a1 = GLOVE_REG(GLOVE_AUX_ADC_1);
    unsigned int s_38 = GLOVE_REG(GLOVE_RF_CTRL_38);
    unsigned int s_rfc = GLOVE_REG(GLOVE_RFC_BASE);
    int mv = hal_adc_get_single(DRV_ADC_A_INPUT_GPIO_0,
                                DRV_ADC_B_INPUT_VREF_BUFFER,
                                DRV_ADC_EXPECT_MAX_VOLT3);
    GLOVE_REG(GLOVE_AUX_ADC_0) = s_a0;
    GLOVE_REG(GLOVE_AUX_ADC_1) = s_a1;
    GLOVE_REG(GLOVE_RF_CTRL_38) = s_38;
    GLOVE_REG(GLOVE_RFC_BASE) = s_rfc;
    return mv;
}

/* ------------------------------------------------------------------ */
/* small helpers                                                       */
/* ------------------------------------------------------------------ */
static uint8_t crc8_smbus(const uint8_t *d, int n)
{
    uint8_t c = 0;
    int i, b;
    for (i = 0; i < n; i++) {
        c ^= d[i];
        for (b = 0; b < 8; b++)
            c = (c & 0x80) ? (uint8_t)((c << 1) ^ 0x07) : (uint8_t)(c << 1);
    }
    return c;
}

static void put_i16(uint8_t *p, int32_t v)
{
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)((v >> 8) & 0xFF);
}

/* ------------------------------------------------------------------ */
/* on-device finger JUDGMENT (per the A7Z architecture: the glove ships  */
/* per-finger booleans + RAW IMU; the A7Z only fuses IMU + composes      */
/* gestures). Calibration captured by the PC tool (calib_{L,R}.json);    */
/* channel order = ADS AIN0..3 then on-chip AUX ADC. norm raw -> 0..1000 */
/* (open->0, fist->1000), then a Schmitt trigger with a tolerance band   */
/* picks the stable boolean, placed into thumb..pinky via finger_map.    */
/* ------------------------------------------------------------------ */
#define FLAG_IMU_OK     0x01
#define FLAG_CALIBRATED 0x02
#define JUDGE_HI        575     /* enter active above this (normalised 0..1000) */
#define JUDGE_LO        425     /* leave active below (HI-LO = tolerance band)  */
#if GLOVE_HAND      /* glove_R (pressure) - calib_R.json */
static const int32_t s_open[5] = {24, 55, 27, 23, 33};
static const int32_t s_fist[5] = {8354, 18122, 16415, 16353, 2046};
static const uint8_t s_slot[5] = {3, 4, 0, 1, 2};   /* map ring,pinky,thumb,index,middle */
/* Per-channel Schmitt thresholds: ring (ch0) + pinky (ch1) get a LOWER bar --
 * 57.5% of the calibrated hard squeeze proved unreachable for the weak fingers
 * in the 2026-07-02 live turn-signal session. Thumb keeps the strict bar (it
 * was comfortable); index/middle stay strict (they are the brake fingers). */
static const int32_t s_hi[5] = {300, 300, JUDGE_HI, JUDGE_HI, JUDGE_HI};
static const int32_t s_lo[5] = {200, 200, JUDGE_LO, JUDGE_LO, JUDGE_LO};
#else               /* glove_L (flex) - calib_L.json */
static const int32_t s_open[5] = {232, 499, 451, 404, 873};
static const int32_t s_fist[5] = {1, 59, 38, 37, 123};
static const uint8_t s_slot[5] = {0, 1, 4, 3, 2};   /* map thumb,index,pinky,ring,middle */
static const int32_t s_hi[5] = {JUDGE_HI, JUDGE_HI, JUDGE_HI, JUDGE_HI, JUDGE_HI};
static const int32_t s_lo[5] = {JUDGE_LO, JUDGE_LO, JUDGE_LO, JUDGE_LO, JUDGE_LO};
#endif
static bool s_active[5];        /* per-channel Schmitt state */

static int32_t judge_norm(int32_t o, int32_t f, int32_t raw)
{
    int32_t v;
    if (f == o)
        return 0;
    v = (raw - o) * 1000 / (f - o);
    return v < 0 ? 0 : (v > 1000 ? 1000 : v);
}

/* ------------------------------------------------------------------ */
/* sensors                                                             */
/* ------------------------------------------------------------------ */
static int mpu_wr(uint8_t reg, uint8_t val)
{
    uint8_t b[2];
    b[0] = reg;
    b[1] = val;
    return gi2c_write(MPU_ADDR, b, 2);
}

static int mpu_read_burst(int16_t *acc, int16_t *gyr)
{
    uint8_t b[14];
    int i;
    if (gi2c_read_reg(MPU_ADDR, 0x3B, b, 14) != 0)
        return -1;
    for (i = 0; i < 3; i++)
        acc[i] = (int16_t)((b[i * 2] << 8) | b[i * 2 + 1]);
    /* b[6..7] = temperature, skipped */
    for (i = 0; i < 3; i++)
        gyr[i] = (int16_t)((b[8 + i * 2] << 8) | b[9 + i * 2]);
    return 0;
}

static int ads_set_mux(int ch)
{
    /* continuous, 860SPS, PGA +-4.096 V, MUX = AINch vs GND */
    uint16_t cfg = 0x8000 | (uint16_t)((0x4 | ch) << 12) | (0x1 << 9)
                 | (0x7 << 5) | 0x0003;
    cfg &= (uint16_t)~(1u << 8);                    /* MODE=0 -> continuous */
    uint8_t b[3];
    b[0] = 0x01;
    b[1] = (uint8_t)(cfg >> 8);
    b[2] = (uint8_t)(cfg & 0xFF);
    return gi2c_write(ADS_ADDR, b, 3);
}

static int ads_read_conv(int16_t *out)
{
    uint8_t b[2];
    if (gi2c_read_reg(ADS_ADDR, 0x00, b, 2) != 0)
        return -1;
    *out = (int16_t)((b[0] << 8) | b[1]);
    return 0;
}

static int sensors_init(void)
{
    I2C_InitTypeDef cfg = {
        .I2C_Speed      = I2C_Speed_100K,   /* proven in SDK unit test; raise later */
        .I2C_AddressBit = I2C_Address_7bit,
        .I2C_Mode       = I2C_Mode_Master,
        .I2C_DMA        = I2C_DMA_Disable,
        .scl_num        = I2C_SCL_USED_GPIO2,
        .sda_num        = I2C_SDA_USED_GPIO3,
    };
    os_printf(LM_APP, LL_INFO, "[glove] s1a: i2c_init_cfg\n");
    if (i2c_init_cfg(&cfg) < 0) {
        os_printf(LM_APP, LL_ERR, "[glove] i2c init failed\n");
        return -1;
    }
    os_printf(LM_APP, LL_INFO, "[glove] s1b: mpu regs\n");
    {
        uint8_t who = 0;
        chip_i2c_pinmux_cfg(I2C_SCL_USED_GPIO2, I2C_SDA_USED_GPIO3);
        if (gi2c_read_reg(MPU_ADDR, 0x75, &who, 1) == 0 && (GI2C->Status & 0x400))
            os_printf(LM_APP, LL_INFO, "[glove] WHO_AM_I=0x%02x (expect 0x70)\n", who);
        else {
            int t, i, low, hits = 0;
            uint8_t reg = 0x75;
            os_printf(LM_APP, LL_ERR, "[glove] WHO_AM_I failed -> diagnostics\n");
            os_printf(LM_APP, LL_INFO,
                      "[glove] IdRev=0x%08x Cfg=0x%08x Setup=0x%08x TPM=0x%08x\n",
                      GI2C->IdRev, GI2C->Cfg, GI2C->Setup, GI2C->TPM);
            /* does SCL actually toggle during a transaction? */
            GI2C->Status = 0x7FFF;
            GI2C->Addr = MPU_ADDR;
            GI2C->Ctrl = 0x1E00 | 1;
            GI2C->Cmd = GI2C_CMD_ISSUE;
            GI2C->Data = 0x75;
            low = 0;
            for (i = 0; i < 20000; i++)
                if (!(GI2C->Status & 0x2000))
                    low++;
            os_printf(LM_APP, LL_INFO,
                      "[glove] SCL-low samples: %d/20000, status=0x%04x\n",
                      low, GI2C->Status);
            GI2C->Cmd = GI2C_CMD_CLRFIFO;
            GI2C->Status = 0x7FFF;
            /* TPM sweep: the 2.1.64-era silicon may need a timing multiplier */
            for (t = 0; t < 16; t++) {
                GI2C->TPM = (unsigned int)t;
                os_usdelay(100);
                if (gi2c_write(MPU_ADDR, &reg, 1) == 0
                    && (GI2C->Status & 0x400)) {
                    os_printf(LM_APP, LL_INFO, "[glove] ACK with TPM=%d\n", t);
                    hits++;
                    break;
                }
            }
            if (!hits) {
                GI2C->TPM = 0;
                os_printf(LM_APP, LL_INFO, "[glove] TPM sweep: no ACK\n");
            }
        }
    }
    /* MPU6500 (WHO_AM_I 0x70): wake, +-500dps, +-2g, DLPF 44 Hz */
    mpu_wr(0x6B, 0x01);
    mpu_wr(0x1B, 0x08);
    mpu_wr(0x1C, 0x00);
    mpu_wr(0x1A, 0x03);

    os_printf(LM_APP, LL_INFO, "[glove] s1c: hal_adc_init\n");
    hal_adc_init();
    /* AUX_0 input lives on chip GPIO14 (J1-10) -> mux the pad to AUX;
     * single-ended reads REQUIRE signal_b = VREF_BUFFER (see drv_aux_adc_single) */
    PIN_FUNC_SET(IO_MUX_GPIO14, FUNC_GPIO14_AUX_0);
    {
        int mv = flex4_read_mv();
        os_printf(LM_APP, LL_INFO, "[glove] flex4 (AUX_0/GPIO14) = %d uV\n", mv);
    }
    chip_i2c_pinmux_cfg(I2C_SCL_USED_GPIO2, I2C_SDA_USED_GPIO3);
    os_printf(LM_APP, LL_INFO, "[glove] s1d: sensors ok\n");
    return 0;
}

/* (normalization moved host-side: device ships raw sensor values) */

/* ------------------------------------------------------------------ */
/* BLE                                                                 */
/* ------------------------------------------------------------------ */
static void glove_adv_start(void)
{
    ECR_BLE_GAP_ADV_PARAMS_T p;
    memset(&p, 0, sizeof(p));
    p.adv_type         = ECR_BLE_GAP_ADV_TYPE_CONN_SCANNABLE_UNDIRECTED;
    p.adv_interval_min = 0x30;                      /* 30 ms */
    p.adv_interval_max = 0x50;                      /* 50 ms */
    p.adv_channel_map  = 0x07;
    ecr_ble_gap_adv_start(&p);
}

static void glove_adv_data_set(void)
{
    /* ADV: flags + complete-list-128 (membership UUID) = 21 bytes */
    static uint8_t adv[21];
    /* SCAN RSP: complete name + complete-list-128 (glove service) */
    static uint8_t rsp[31];
    ECR_BLE_DATA_T a, r;
    int i = 0, n;

    adv[i++] = 0x02; adv[i++] = 0x01; adv[i++] = 0x06;       /* flags */
    adv[i++] = 0x11; adv[i++] = 0x07;                        /* 128-bit list */
    memcpy(&adv[i], UUID_MEMBER, 16); i += 16;
    a.p_data = adv; a.length = i;

    i = 0;
    n = (int)strlen(GLOVE_NAME);
    rsp[i++] = (uint8_t)(n + 1); rsp[i++] = 0x09;            /* complete name */
    memcpy(&rsp[i], GLOVE_NAME, n); i += n;
    rsp[i++] = 0x11; rsp[i++] = 0x07;
    memcpy(&rsp[i], UUID_SVC, 16); i += 16;
    r.p_data = rsp; r.length = i;

    ecr_ble_adv_param_set(&a, &r);
}

static void glove_handle_control(const uint8_t *d, uint16_t len)
{
    if (len < 1)
        return;
    switch (d[0]) {
    case CMD_SET_RATE:
        if (len >= 2 && d[1] >= 20 && d[1] <= 100)
            s_rate_hz = d[1];
        break;
    case CMD_SLEEP: s_paused = true;  break;
    case CMD_WAKE:  s_paused = false; break;
    case CMD_CALIB_START: {
        int i;
        for (i = 0; i < 5; i++) {                   /* restart auto-learn */
            s_cal_min[i] = 0x7FFFFFFF;
            s_cal_max[i] = -0x7FFFFFFF;
        }
        break;
    }
    case CMD_HAPTIC:      /* TODO: PWM motor */
    case CMD_CAPTURE_OPEN:
    case CMD_CAPTURE_FIST:
    case CMD_ZERO_IMU:    /* fusion lives on the A7Z */
    case CMD_SET_RAW_IMU: /* raw variant always on   */
    default:
        break;
    }
}

static void glove_gap_cb(ECR_BLE_GAP_PARAMS_EVT_T *e)
{
    /* NOTE: runs on the (tight-stacked) ble-task -- NO printf in here! */
    switch (e->type) {
    case ECR_BLE_GAP_EVT_CONNECT:
        s_conn = e->conn_handle;
        s_connected = true;
        break;
    case ECR_BLE_GAP_EVT_DISCONNECT:
        s_connected = false;
        s_input_on = false;
        s_status_on = false;
        s_tx_credit = 0;
        glove_adv_start();                          /* spec 21 section 9: <1 s */
        break;
    default:
        break;
    }
}

static void glove_gatt_cb(ECR_BLE_GATT_PARAMS_EVT_T *e)
{
    if (e->type == ECR_BLE_GATT_EVT_NOTIFY_INDICATE_TX) {
        if (s_tx_credit < GLOVE_TX_CREDITS)
            s_tx_credit++;                          /* previous frame on air */
        return;
    }
    if (e->type != ECR_BLE_GATT_EVT_WRITE_REQ)
        return;
    {
        uint16_t h = e->gatt_event.write_report.char_handle;
        const uint8_t *d = e->gatt_event.write_report.report.p_data;
        uint16_t len = e->gatt_event.write_report.report.length;

        /* runs on ble-task: keep it tiny, no printf */
        if (h == s_char[2].handle) {                /* control writes */
            glove_handle_control(d, len);
        } else if (h == s_char[0].handle + 1) {     /* input CCCD (+1 measured) */
            s_input_on = (len >= 1) && (d[0] & 0x03);
            s_tx_credit = GLOVE_TX_CREDITS;         /* fresh stream, full credit */
        } else if (h == s_char[1].handle + 1) {     /* status CCCD */
            s_status_on = (len >= 1) && (d[0] & 0x03);
        }
    }
}

static void glove_gatt_register(void)
{
    ECR_BLE_SERVICE_PARAMS_T *svc = &s_service[0];
    ECR_BLE_CHAR_PARAMS_T *c;

    s_gatt.svc_num   = 1;
    s_gatt.p_service = s_service;

    svc->handle = ECR_BLE_GATT_INVALID_HANDLE;
    svc->svc_uuid.uuid_type = ECR_BLE_UUID_TYPE_128;
    memcpy(svc->svc_uuid.uuid.uuid128, UUID_SVC, 16);
    svc->type     = ECR_BLE_UUID_SERVICE_PRIMARY;
    svc->char_num = 3;
    svc->p_char   = s_char;

    c = &s_char[0];                                 /* input: notify + read */
    c->handle = ECR_BLE_GATT_INVALID_HANDLE;
    c->char_uuid.uuid_type = ECR_BLE_UUID_TYPE_128;
    memcpy(c->char_uuid.uuid.uuid128, UUID_INPUT, 16);
    c->property   = ECR_BLE_GATT_CHAR_PROP_NOTIFY | ECR_BLE_GATT_CHAR_PROP_READ;
    c->permission = ECR_BLE_GATT_PERM_READ | ECR_BLE_GATT_PERM_WRITE;
    c->value_len  = 64;

    c = &s_char[1];                                 /* status: notify + read */
    c->handle = ECR_BLE_GATT_INVALID_HANDLE;
    c->char_uuid.uuid_type = ECR_BLE_UUID_TYPE_128;
    memcpy(c->char_uuid.uuid.uuid128, UUID_STATUS, 16);
    c->property   = ECR_BLE_GATT_CHAR_PROP_NOTIFY | ECR_BLE_GATT_CHAR_PROP_READ;
    c->permission = ECR_BLE_GATT_PERM_READ | ECR_BLE_GATT_PERM_WRITE;
    c->value_len  = 16;

    c = &s_char[2];                                 /* control: write */
    c->handle = ECR_BLE_GATT_INVALID_HANDLE;
    c->char_uuid.uuid_type = ECR_BLE_UUID_TYPE_128;
    memcpy(c->char_uuid.uuid.uuid128, UUID_CTRL, 16);
    c->property   = ECR_BLE_GATT_CHAR_PROP_WRITE | ECR_BLE_GATT_CHAR_PROP_WRITE_NO_RSP;
    c->permission = ECR_BLE_GATT_PERM_READ | ECR_BLE_GATT_PERM_WRITE;
    c->value_len  = 32;

    ecr_ble_gap_callback_register(glove_gap_cb);
    ecr_ble_gatt_callback_register(glove_gatt_cb);
    ecr_ble_reset();
    ecr_ble_gatts_service_add(&s_gatt, false);
    os_printf(LM_APP, LL_INFO,
              "[glove] gatt added: input=%d status=%d ctrl=%d\n",
              s_char[0].handle, s_char[1].handle, s_char[2].handle);
}

/* ------------------------------------------------------------------ */
/* frames (spec 21 sections 3 & 4)                                     */
/* ------------------------------------------------------------------ */
static void send_input_frame(uint8_t seq, const int32_t bend[5],
                             const int16_t acc_mg[3], const int16_t gyr01[3])
{
    uint8_t f[40];
    uint8_t *p = &f[2];
    int i;

    f[0] = 0xAB;
    f[1] = 36;
    p[0] = (uint8_t)((0x1 << 4) | GLOVE_HAND);
    p[1] = seq;
    p[2] = 0;                                       /* gesture: host-side */
    p[3] = FLAG_IMU_OK | FLAG_CALIBRATED;           /* bend judged on-device */
    for (i = 0; i < 5; i++)
        put_i16(&p[4 + i * 2], bend[i]);
    put_i16(&p[14], 32767);                         /* quat identity (A7Z fuses) */
    put_i16(&p[16], 0);
    put_i16(&p[18], 0);
    put_i16(&p[20], 0);
    put_i16(&p[22], 0);                             /* aux */
    for (i = 0; i < 3; i++)
        put_i16(&p[24 + i * 2], acc_mg[i]);
    for (i = 0; i < 3; i++)
        put_i16(&p[30 + i * 2], gyr01[i]);
    f[38] = crc8_smbus(&f[1], 37);                  /* LEN .. payload */
    f[39] = 0x5A;

    ecr_ble_gatts_value_notify(s_conn, s_char[0].handle, f, 40);
}

static void send_status_frame(uint32_t uptime_s)
{
    uint8_t s[8];
    s[0] = 100;                                     /* battery: TODO gauge */
    s[1] = 0x01;
    s[2] = (uint8_t)0x80;                           /* temp n/a */
    s[3] = GLOVE_FW_VER;
    s[4] = (uint8_t)(uptime_s & 0xFF);
    s[5] = (uint8_t)((uptime_s >> 8) & 0xFF);
    s[6] = s_rate_hz;
    s[7] = GLOVE_HAND;
    ecr_ble_gatts_value_set(s_conn, s_char[1].handle, s, 8);
    if (s_status_on)
        ecr_ble_gatts_value_notify(s_conn, s_char[1].handle, s, 8);
}

/* ------------------------------------------------------------------ */
/* main task                                                           */
/* ------------------------------------------------------------------ */
static void glove_task(void *arg)
{
    int16_t acc[3] = {0}, gyr[3] = {0};
    int16_t acc_mg[3] = {0}, gyr01[3] = {0};
    int32_t bend_raw[5] = {0};
    int32_t bend[5] = {0};
    int16_t v;
    int cur = 0, i;
    uint8_t seq = 0;
    uint32_t loops = 0, sent = 0, uptime_ticks = 0, up_s = 0, tx_gap_ms = 0;

    (void)arg;
    os_msleep(5000);                                /* let the BLE stack settle */
    os_printf(LM_APP, LL_INFO, "[glove] step1: sensors_init\n");

    for (i = 0; i < 5; i++) {
        s_cal_min[i] = 0x7FFFFFFF;
        s_cal_max[i] = -0x7FFFFFFF;
    }

    if (sensors_init() != 0)
        os_printf(LM_APP, LL_ERR, "[glove] sensors degraded (i2c fail)\n");
    os_printf(LM_APP, LL_INFO, "[glove] step2: ads warmup\n");

    /* prime all 4 ADS channels once so no bogus zeros enter calibration */
    for (i = 0; i < 4; i++) {
        ads_set_mux(i);
        os_msleep(3);
        if (ads_read_conv(&v) == 0)
            bend_raw[i] = v;
    }
    ads_set_mux(0);
    os_msleep(3);
    cur = 0;

    os_printf(LM_APP, LL_INFO, "[glove] step3: set name\n");
    ecr_ble_set_device_name((uint8_t *)GLOVE_NAME, (uint16_t)strlen(GLOVE_NAME));
    os_printf(LM_APP, LL_INFO, "[glove] step4: gatt register\n");
    glove_gatt_register();
    os_printf(LM_APP, LL_INFO, "[glove] step5: adv data\n");
    glove_adv_data_set();
    os_printf(LM_APP, LL_INFO, "[glove] step6: adv start\n");
    glove_adv_start();
    os_printf(LM_APP, LL_INFO, "[glove] %s advertising\n", GLOVE_NAME);
    s_inited = true;

    while (1) {
        uint32_t period_ms = 1000u / (s_rate_hz ? s_rate_hz : 50);
        if (s_i2c_errs > 200)
            period_ms = 250;        /* sensors dead: keep CLI/console usable */

        /* --- sensor sweep: 2 fast I2C transactions + 1 mux write --- */
        if (mpu_read_burst(acc, gyr) == 0) {
            for (i = 0; i < 3; i++) {
                acc_mg[i] = (int16_t)((int32_t)acc[i] * 1000 / 16384);
                gyr01[i]  = (int16_t)((int32_t)gyr[i] * 50000 / 32768);
            }
        }
        if (ads_read_conv(&v) == 0 && v > -2000)    /* reject ADS noise spikes */
            bend_raw[cur] = v;
        cur = (cur + 1) & 3;
        ads_set_mux(cur);

        /* on-chip AUX ADC for flex[4]; re-assert I2C pads afterwards
         * (aux path touches global pad config) */
        if ((loops & 3) == 0) {
            int mv = flex4_read_mv();
            if (mv > 0)
                bend_raw[4] = mv / 1000;            /* driver returns uV */
            chip_i2c_pinmux_cfg(I2C_SCL_USED_GPIO2, I2C_SDA_USED_GPIO3);
        }
        /* on-device judgment: norm each channel (full raw ADS / aux mV -- the
         * SAME units the PC calib was captured in) -> Schmitt hysteresis ->
         * per-finger boolean, placed into thumb..pinky order via finger_map.
         * Only booleans go on the wire; raw IMU is shipped unchanged below. */
        for (i = 0; i < 5; i++) {
            int32_t n = judge_norm(s_open[i], s_fist[i], bend_raw[i]);
            if (s_active[i]) {
                if (n < s_lo[i])
                    s_active[i] = false;
            } else if (n > s_hi[i]) {
                s_active[i] = true;
            }
            bend[s_slot[i]] = s_active[i] ? 1000 : 0;
        }

        /* time floor: never exceed 40 Hz on air even if TX events lie about
         * completion (some stacks ack on ENQUEUE, defeating the credits) */
        tx_gap_ms += period_ms;
        if (s_input_on && !s_paused && s_tx_credit > 0
            && tx_gap_ms >= 25 && glove_link_ok()) {
            tx_gap_ms = 0;
            s_tx_credit--;
            send_input_frame(seq, bend, acc_mg, gyr01);
            seq++;
            sent++;
        }

        uptime_ticks += period_ms;
        if (uptime_ticks >= 1000) {                 /* ~1 Hz housekeeping */
            uptime_ticks = 0;
            up_s++;
            if (glove_link_ok())
                send_status_frame(up_s);
            os_printf(LM_APP, LL_INFO,
                      "[glove] conn=%d sub=%d sent=%u b=[%d %d %d %d %d]\n",
                      s_connected, s_input_on, sent,
                      (int)bend[0], (int)bend[1], (int)bend[2],
                      (int)bend[3], (int)bend[4]);
        }
        loops++;
        os_msleep(period_ms);
    }
}

void glove_app_init(void)
{
    if (glove_task_handle)
        return;
    glove_task_handle = os_task_create("glove_app", BLE_APPS_PRIORITY,
                                       BLE_APPS_STACK_SIZE, glove_task, NULL);
    os_printf(LM_APP, LL_INFO, "[glove] task created (%d)\n", glove_task_handle);
}
