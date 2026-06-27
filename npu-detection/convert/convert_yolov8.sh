#!/usr/bin/env bash
# 在 x86 python:3.10-slim 容器内把 YOLOv8n ONNX 转成 RK3568 INT8 .rknn
set -e
cd /work
export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
export PIP_TRUSTED_HOST=mirrors.aliyun.com
PIP="pip install -q --root-user-action=ignore"

echo "[1/6] 基础依赖 (onnx/opencv/scipy...)"
$PIP "protobuf<=4.25.4" psutil "ruamel.yaml" scipy tqdm fast-histogram "numpy<=1.26.4" "onnx==1.16.1" onnxruntime opencv-python-headless

echo "[2/6] torch (CPU 版)"
$PIP torch --index-url https://download.pytorch.org/whl/cpu

echo "[3/6] rknn-toolkit2 2.3.2 (--no-deps)"
TK2WHL=rknn_toolkit2-2.3.2-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
python - <<'PY'
import urllib.request
fn = "rknn_toolkit2-2.3.2-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
urllib.request.urlretrieve(
  "https://raw.githubusercontent.com/airockchip/rknn-toolkit2/master/rknn-toolkit2/packages/x86_64/" + fn,
  "/tmp/" + fn)
print("  wheel 下载完成")
PY
pip install -q --root-user-action=ignore --no-deps "/tmp/$TK2WHL"
python -c "from rknn.api import RKNN; print('  rknn-toolkit2 import OK')"

echo "[4/6] 下载 rknn_model_zoo (tarball)"
python - <<'PY'
import urllib.request, tarfile, io
d = urllib.request.urlopen("https://github.com/airockchip/rknn_model_zoo/archive/refs/heads/main.tar.gz", timeout=180).read()
tarfile.open(fileobj=io.BytesIO(d)).extractall("/work")
print("  解压完成")
PY
MZ=/work/rknn_model_zoo-main

echo "[5/6] 下载 yolov8n.onnx (airockchip 优化版)"
python - <<'PY'
import urllib.request, os
p="/work/rknn_model_zoo-main/examples/yolov8/model/yolov8n.onnx"
urllib.request.urlretrieve("https://ftrg.zbox.filez.com/v2/delivery/data/95f00b0fc900458ba134f8b180b3f7a1/examples/yolov8/yolov8n.onnx", p)
print("  onnx:", os.path.getsize(p), "bytes")
PY

echo "[6/6] 转换 -> rk3568 i8"
# 把校准集图片路径改成绝对路径，避免 rknn.build 按 cwd 找不到图
sed "s|^\./subset|$MZ/datasets/COCO/subset|" "$MZ/datasets/COCO/coco_subset_20.txt" > /work/coco_abs.txt
sed -i "s|^DATASET_PATH = .*|DATASET_PATH = '/work/coco_abs.txt'|" "$MZ/examples/yolov8/python/convert.py"
cd "$MZ/examples/yolov8/python"
python convert.py ../model/yolov8n.onnx rk3568 i8 /work/yolov8n_rk3568.rknn
echo "=== DONE ==="
ls -la /work/yolov8n_rk3568.rknn
