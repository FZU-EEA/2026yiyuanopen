#!/usr/bin/env bash
# 在 x86 python:3.10-slim 容器内转两个人脸模型 -> RK3568 .rknn (均 fp 非量化)
#   RetinaFace_mobile320 (人脸检测+5关键点)  -> retinaface_rk3568.rknn
#   w600k_mbf (ArcFace MobileFaceNet 识别)    -> arcface_rk3568.rknn
set -e
cd /work
export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
export PIP_TRUSTED_HOST=mirrors.aliyun.com
PIP="pip install -q --root-user-action=ignore"

echo "[1/5] 依赖"
$PIP "protobuf<=4.25.4" psutil "ruamel.yaml" scipy tqdm fast-histogram "numpy<=1.26.4" "onnx==1.16.1" onnxruntime opencv-python-headless
$PIP torch --index-url https://download.pytorch.org/whl/cpu   # rknn-toolkit2 import 需要 torch+cv2

echo "[2/5] rknn-toolkit2 2.3.2"
TK2WHL=rknn_toolkit2-2.3.2-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
if [ ! -f "/tmp/$TK2WHL" ]; then
python - <<PY
import urllib.request
fn="$TK2WHL"
urllib.request.urlretrieve("https://raw.githubusercontent.com/airockchip/rknn-toolkit2/master/rknn-toolkit2/packages/x86_64/"+fn,"/tmp/"+fn)
print("  wheel OK")
PY
fi
$PIP --no-deps "/tmp/$TK2WHL"
python -c "from rknn.api import RKNN; print('  rknn import OK')"

echo "[3/5] 下载 onnx (python urllib, slim 无 curl)"
python - <<'PY'
import urllib.request, os, zipfile, ssl
ssl._create_default_https_context = ssl._create_unverified_context
if not os.path.exists("RetinaFace_mobile320.onnx"):
    urllib.request.urlretrieve("https://ftrg.zbox.filez.com/v2/delivery/data/95f00b0fc900458ba134f8b180b3f7a1/examples/RetinaFace/RetinaFace_mobile320.onnx","RetinaFace_mobile320.onnx")
    print("  RetinaFace onnx OK")
if not os.path.exists("w600k_mbf.onnx"):
    if not os.path.exists("buffalo_s.zip"):
        urllib.request.urlretrieve("https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_s.zip","buffalo_s.zip")
    z=zipfile.ZipFile("buffalo_s.zip"); print("  zip:",z.namelist())
    for n in z.namelist():
        if "w600k_mbf" in n:
            open("w600k_mbf.onnx","wb").write(z.read(n)); print("  提取 w600k_mbf.onnx")
PY
ls -la RetinaFace_mobile320.onnx w600k_mbf.onnx

echo "[4/5] 转 RetinaFace -> retinaface_rk3568.rknn"
python - <<'PY'
from rknn.api import RKNN
r=RKNN(verbose=False)
r.config(mean_values=[[104,117,123]], std_values=[[1,1,1]], target_platform='rk3568')
assert r.load_onnx(model='/work/RetinaFace_mobile320.onnx')==0, 'load retina fail'
assert r.build(do_quantization=False)==0, 'build retina fail'
assert r.export_rknn('/work/retinaface_rk3568.rknn')==0, 'export retina fail'
print("  retinaface_rk3568.rknn OK")
PY

echo "[5/5] 转 ArcFace(w600k_mbf) -> arcface_rk3568.rknn"
python - <<'PY'
from rknn.api import RKNN
r=RKNN(verbose=False)
# insightface 识别: RGB, (x-127.5)/127.5, 112x112
r.config(mean_values=[[127.5,127.5,127.5]], std_values=[[127.5,127.5,127.5]], target_platform='rk3568')
assert r.load_onnx(model='/work/w600k_mbf.onnx', inputs=['input.1'], input_size_list=[[1,3,112,112]])==0, 'load arc fail'
assert r.build(do_quantization=False)==0, 'build arc fail'
assert r.export_rknn('/work/arcface_rk3568.rknn')==0, 'export arc fail'
print("  arcface_rk3568.rknn OK")
PY
echo "=== 全部完成 ==="
ls -la /work/retinaface_rk3568.rknn /work/arcface_rk3568.rknn
