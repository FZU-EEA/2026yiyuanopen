# npu-detection — RK3568 端侧 NPU 实时检测

跑在 QSM368ZP 板子(RK3568, 0.8 TOPS NPU, 2GB)上的端侧检测管线:网络摄像头(MaixCam，RTSP 推流)→ 板子拉流软解 → NPU 跑 YOLOv8 / RetinaFace+ArcFace → 画框/识别 → MJPEG 输出给 Slint UI 摄像头窗口，并联动 FastAPI 后端的家人在场自动化。

> 模型权重(`*.rknn`)是用下面的转换脚本生成的二进制产物，未纳入仓库；按 `convert/` 重新生成即可。

## 脚本说明

**拉流 + 解码**
- `rtsp_client.py` — 裸 Python RTSP 客户端(TCP 交错、自己解 FU-A/STAP-A H264 包成 Annex-B 到 stdout)。gstreamer 的 rtspsrc 跟 MaixCam 简易 RTSP server 不兼容，所以自己写。参数 `argv[1]` 传摄像头 IP。

**YOLOv8 物体检测**
- `yolov8_npu.py` — letterbox(PIL，免 cv2)、COCO 80 类、原版后处理。
- `yolov8_fast.py` — `post_process_fast`：filter-first 优化，先按类别分数阈值过滤再 DFL 解码，后处理 45ms→2ms。
- `rtsp_yolo_v2.py` — 单路：拉流→软解→YOLOv8 NPU→控制台打印检测。
- `rtsp_yolo_mjpeg.py` — 单路：在帧上画框→JPEG→`:8090/stream` 给 UI；含自动重连。
- `rtsp_yolo_dual.py` — **双路**:两路摄像头(161/194)各开独立 MJPEG 端口(8090/8092)、各自 YOLOv8n 检测;每路独立读线程+自动重连。

**人脸门禁(认家人 + 判进/出方向 → 联动在场)**
- `face_lib.py` — RetinaFace 后处理(PriorBox/解码/NMS，纯 numpy)+ 5 关键点对齐到 112×112(Umeyama 相似变换 + PIL AFFINE，免 cv2)+ ArcFace 出 512 维归一化向量。
- `face_door_monitor.py` — 门口监控:拉流→RetinaFace 检测→ArcFace 识别比对家人模板→IoU 跟踪→虚拟绊线判进/出→`PUT /api/family/{id}/presence` 改在场状态(同人同向冷却)。带录入模式与调试流 `:8093/stream`。
  - `enroll <dad|mom|kid|gran> [n]` 现场采集人脸模板 → `face_templates.npz`
  - `list` 看已录入 / `run` 跑监控
  - env: `DOOR_HOST DET_FPS LINE_X DIR_ENTER SIM_THR`

## 模型转换 (`convert/`)

x86 Linux 上用 Docker(`python:3.10-slim`)+ rknn-toolkit2 2.3.2 把 ONNX 转成 RK3568 `.rknn`:
- `convert_yolov8.sh` / `convert_yolov8s.sh` — YOLOv8n / YOLOv8s，INT8 量化。
- `convert_face.sh` — RetinaFace(检测) + ArcFace/MobileFaceNet(识别，insightface buffalo_s 的 w600k_mbf)，均 fp 非量化。

坑：`onnx==1.16.1`(高版本删了 onnx.mapping)、`protobuf<=4.25.4`、rknn-toolkit2 导入需 torch+opencv；ArcFace 动态 batch 要传 `inputs=['input.1'] input_size_list=[[1,3,112,112]]`。

## 板子部署

- 装 `rknn_toolkit_lite2` wheel；`librknnrt.so` 2.3.2 放 `/usr/lib/`(lite2 写死去那找，兼容老驱动 v0.8.2)。
- 没有 mppvideodec 硬解，用软解 `avdec_h264`(`gstreamer1.0-libav`)；`h264parse` 需从 plugins-bad 外科手术提取 `libgstvideoparsersbad.so`。
- 接线用 shell 管道 `rtsp_client.py {ip} | gst-launch ... ! h264parse ! avdec_h264 ! videoconvert ! RGB ! fdsink`(Python `Popen(stdin=...)` 会丢帧)。
- systemd 常驻建议 `CPUSchedulingPolicy=idle`，避免抢 UI。

## 附:Slint UI GPU 加速(板子卡顿修复)

板子 UI 原本走 CPU 软件渲染只有 ~12fps(`Using Skia Software renderer`)。根因:用户态 `libmali`(g2p0)与内核 Mali kbase(g7p1)版本不匹配，GL 初始化失败回退软渲染。修复:换 `libmali-bifrost-g52-g13p0-gbm.so` + 把 `libgbm.so.1` 也软链到 libmali(并改名 Mesa 的 libgbm 防 ldconfig 撤销、勿手动跑 ldconfig)→ `Using Skia OpenGL renderer`，**12fps → 62fps**，重启持久。
