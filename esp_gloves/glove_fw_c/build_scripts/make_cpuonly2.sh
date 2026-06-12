#!/bin/bash
# cpu-only allinone via a faked board tree whose common_bin holds ONLY the
# official Quectel stub (download agent). No uboot/partition/NV in the image.
set -e
SDK=~/ecr6600
FT=/mnt/e/2026socchina/fcm360/flash_tmp
MAKEONE=$SDK/scripts/bin/makeone_tool/makeone

FB=~/fakeboard
rm -rf "$FB"
mkdir -p "$FB/ecr6600"
cp -r "$SDK/Boards/ecr6600/standalone" "$FB/ecr6600/standalone"
cp -r "$SDK/Boards/ecr6600/common"     "$FB/ecr6600/common"
rm -f "$FB/ecr6600/common/common_bin/"* "$FB/ecr6600/standalone/ref_bin/"*
cp "$FT/ECR6600F_stub_V1.3.5.bin" "$FB/ecr6600/common/common_bin/"
# official partition table piece == bytes currently on flash (verified) ->
# including it rewrites identical content; uboot stays absent/untouched
cp "$FT/official_partition.bin" \
   "$FB/ecr6600/standalone/ref_bin/ECR6600F_Partition_Standalone_0x0_V2.0.0.bin"

build_one () {  # $1 = cpu bin source, $2 = tag
    W=~/cpuonly_$2
    rm -rf "$W"; mkdir -p "$W/bin"
    cp "$1" "$W/ECR6600F_standalone_cpu_0x7000.bin"
    cp "$1" "$W/bin/ECR6600F_standalone_cpu_0x7000.bin"
    "$MAKEONE" -b "$FB/ecr6600/standalone" -o "$W" -a standalone || true
    echo "--- $2 ---"
    ls -la "$W"/*.bin 2>/dev/null || echo "no output"
    if [ -f "$W/ECR6600F_standalone_allinone.bin" ]; then
        cp "$W/ECR6600F_standalone_allinone.bin" "$FT/cpuonly_$2_allinone.bin"
    fi
}

build_one "$FT/official_cpu_0x7000.bin" official
build_one "$SDK/build/standalone/bin/ECR6600F_standalone_cpu_0x7000.bin" glove
echo ALL_DONE
