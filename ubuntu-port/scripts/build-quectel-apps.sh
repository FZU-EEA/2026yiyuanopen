#!/bin/bash
set -e
CC=/sdk/prebuilts/gcc/linux-x86/aarch64/gcc-arm-10.3-2021.07-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-gcc

echo "=== 1. libqlwifi ==="
cd /sdk/external/quectel-core/libqlwifi
HOSTAP=/sdk/external/quectel-core/fc6xe/chss_host_LEA/chss_proc/host/AIO/apps/hostap/src
$CC -shared -fPIC -o libqlwifi.so src/ql_wifi.c -Iinc -I$HOSTAP/common -I$HOSTAP/utils -ldl -lpthread
cp libqlwifi.so /out/
cp inc/ql_wifi.h /out/
echo "libqlwifi OK"

echo "=== 2. audiotest ==="
cd /sdk/external/quectel-app/audiotest
TINYALSA=/sdk/external/rk_pcba_3568/tinyalsa
# Create tinyalsa include structure
mkdir -p /tmp/tinyalsa-inc/tinyalsa
cp $TINYALSA/asoundlib.h /tmp/tinyalsa-inc/tinyalsa/
# Compile tinyalsa pcm.c + mixer.c as objects
$CC -c $TINYALSA/pcm.c -o /tmp/pcm.o -I/tmp/tinyalsa-inc
$CC -c $TINYALSA/mixer.c -o /tmp/mixer.o -I/tmp/tinyalsa-inc 2>/dev/null || true
# Compile audiotest
$CC -o audiotest src/audiotest.c /tmp/pcm.o /tmp/mixer.o -Isrc -I/tmp/tinyalsa-inc -lpthread -lm 2>/dev/null || \
$CC -o audiotest src/audiotest.c /tmp/pcm.o -Isrc -I/tmp/tinyalsa-inc -lpthread -lm
cp audiotest /out/
echo "audiotest OK"

echo "=== 3. lcdtest ==="
cd /sdk/external/quectel-app/lcdtest
DRM_INC=/sdk/external/security/librkcrypto/third_party/libdrm/include
DRM_INC2=/sdk/external/camera_engine_rkaiq/tests/rkisp_demo/demo/include
$CC -o lcdtest src/modetest.c src/buffers.c src/cursor.c src/format.c src/kms.c src/pattern.c \
    -Isrc -I$DRM_INC -I$DRM_INC2 -I$DRM_INC/drm -ldrm 2>&1 || \
$CC -o lcdtest src/modetest.c src/buffers.c src/cursor.c src/format.c src/kms.c src/pattern.c \
    -Isrc -I$DRM_INC -I$DRM_INC2 -I$DRM_INC/drm -DHAVE_LIBDRM=0 2>&1 || \
echo "lcdtest needs runtime libdrm, will try on board"
if [ -f lcdtest ]; then cp lcdtest /out/ && echo "lcdtest OK"; fi

echo "=== 4. time_serviced ==="
cd /sdk/external/quectel-app/time-services
$CC -o time_serviced \
    src/time_daemon.c src/time_common.c src/time_sync.c \
    -Isrc \
    -I/sdk/external/quectel-core/diag-commonsys-intf/include \
    -I/sdk/external/quectel-core/dsutils/inc \
    -I/sdk/external/quectel-core/libqlmisc/usr/include \
    -I/sdk/external/quectel-core/libcutils \
    -I/sdk/external/system/core/include \
    -lpthread -ldl 2>&1
if [ -f time_serviced ]; then cp time_serviced /out/ && echo "time_serviced OK"; else echo "time_serviced FAILED"; fi

echo "=== 5. wifidemo ==="
cd /sdk/external/quectel-app/wifidemo
$CC -o wifidemo src/wifi.c \
    -I/sdk/external/quectel-core/libqlwifi/inc \
    -L/out -lqlwifi -Wl,-rpath,/usr/lib/aarch64-linux-gnu 2>&1
if [ -f wifidemo ]; then cp wifidemo /out/ && echo "wifidemo OK"; else echo "wifidemo FAILED"; fi

echo "=== Results ==="
ls -la /out/
