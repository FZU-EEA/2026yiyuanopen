#!/usr/bin/env python3
"""RK3568 YOLOv8n 目标检测 — NPU 推理 + 后处理。

后处理移植自 rknn_model_zoo/examples/yolov8/python/yolov8.py，两处改动以
适配板子(无 torch、无 cv2):
  * dfl(): 原版用 torch.softmax，改成纯 numpy softmax
  * 预处理 letterbox: 原版用 cv2，改成 PIL
用法: python3 yolov8_npu.py [model.rknn] [image.jpg]
"""
import sys
import time
import numpy as np
from rknnlite.api import RKNNLite

OBJ_THRESH, NMS_THRESH = 0.25, 0.45
IMG_SIZE = (640, 640)  # (w, h)
CLASSES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
    "truck", "boat", "traffic light", "fire hydrant", "stop sign",
    "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag",
    "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon",
    "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)


def dfl(position):
    # Distribution Focal Loss — 纯 numpy softmax 版（原版用 torch）
    n, c, h, w = position.shape
    p_num = 4
    mc = c // p_num
    y = position.reshape(n, p_num, mc, h, w)
    y = y - y.max(axis=2, keepdims=True)
    y = np.exp(y)
    y = y / y.sum(axis=2, keepdims=True)
    acc = np.arange(mc).reshape(1, 1, mc, 1, 1).astype(np.float32)
    return (y * acc).sum(2)


def box_process(position):
    grid_h, grid_w = position.shape[2:4]
    col, row = np.meshgrid(np.arange(grid_w), np.arange(grid_h))
    col = col.reshape(1, 1, grid_h, grid_w)
    row = row.reshape(1, 1, grid_h, grid_w)
    grid = np.concatenate((col, row), axis=1)
    stride = np.array([IMG_SIZE[1] // grid_h, IMG_SIZE[0] // grid_w]).reshape(1, 2, 1, 1)
    position = dfl(position)
    xy1 = grid + 0.5 - position[:, 0:2]
    xy2 = grid + 0.5 + position[:, 2:4]
    return np.concatenate((xy1 * stride, xy2 * stride), axis=1)


def filter_boxes(boxes, bc, bcp):
    bc = bc.reshape(-1)
    cms = np.max(bcp, axis=-1)
    cls = np.argmax(bcp, axis=-1)
    pos = np.where(cms * bc >= OBJ_THRESH)
    return boxes[pos], cls[pos], (cms * bc)[pos]


def nms_boxes(boxes, scores):
    x, y = boxes[:, 0], boxes[:, 1]
    w, h = boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]
    areas = w * h
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(x[i], x[order[1:]])
        yy1 = np.maximum(y[i], y[order[1:]])
        xx2 = np.minimum(x[i] + w[i], x[order[1:]] + w[order[1:]])
        yy2 = np.minimum(y[i] + h[i], y[order[1:]] + h[order[1:]])
        w1 = np.maximum(0.0, xx2 - xx1 + 1e-5)
        h1 = np.maximum(0.0, yy2 - yy1 + 1e-5)
        inter = w1 * h1
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(ovr <= NMS_THRESH)[0] + 1]
    return np.array(keep)


def post_process(outs):
    boxes, scores, cc = [], [], []
    pb = len(outs) // 3
    for i in range(3):
        boxes.append(box_process(outs[pb * i]))
        cc.append(outs[pb * i + 1])
        scores.append(np.ones_like(outs[pb * i + 1][:, :1], dtype=np.float32))

    def fl(v):
        ch = v.shape[1]
        return v.transpose(0, 2, 3, 1).reshape(-1, ch)

    boxes = np.concatenate([fl(v) for v in boxes])
    cc = np.concatenate([fl(v) for v in cc])
    scores = np.concatenate([fl(v) for v in scores])
    boxes, classes, scores = filter_boxes(boxes, scores, cc)
    nb, ncl, ns = [], [], []
    for c in set(classes):
        inds = np.where(classes == c)
        b, cl, s = boxes[inds], classes[inds], scores[inds]
        keep = nms_boxes(b, s)
        if len(keep):
            nb.append(b[keep])
            ncl.append(cl[keep])
            ns.append(s[keep])
    if not ncl:
        return None, None, None
    return np.concatenate(nb), np.concatenate(ncl), np.concatenate(ns)


def letterbox(img, new=(640, 640)):
    from PIL import Image
    h, w = img.shape[:2]
    r = min(new[1] / h, new[0] / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    resized = np.array(Image.fromarray(img).resize((nw, nh)))
    canvas = np.zeros((new[1], new[0], 3), dtype=np.uint8)
    top, left = (new[1] - nh) // 2, (new[0] - nw) // 2
    canvas[top:top + nh, left:left + nw] = resized
    return canvas


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "./yolov8n_rk3568.rknn"
    img_path = sys.argv[2] if len(sys.argv) > 2 else "./bus.jpg"

    rknn = RKNNLite()
    if rknn.load_rknn(model) != 0:
        print("load_rknn 失败"); sys.exit(1)
    if rknn.init_runtime() != 0:
        print("init_runtime 失败"); sys.exit(2)

    from PIL import Image
    src = np.array(Image.open(img_path).convert("RGB"))
    inp = np.expand_dims(letterbox(src), 0)

    rknn.inference(inputs=[inp])  # 预热
    N = 20
    t0 = time.time()
    for _ in range(N):
        outs = rknn.inference(inputs=[inp])
    dt = (time.time() - t0) / N * 1000.0

    boxes, classes, scores = post_process(outs)
    print(f"--> 推理: {dt:.1f} ms/帧  ({1000.0 / dt:.1f} FPS)")
    if classes is None:
        print("    未检测到目标")
    else:
        print(f"    检测到 {len(classes)} 个目标 (640 坐标系):")
        for b, c, s in sorted(zip(boxes, classes, scores), key=lambda z: -z[2]):
            print(f"      {CLASSES[int(c)]:14s} conf={s:.2f}  box={b.astype(int).tolist()}")
    rknn.release()
    print("=== YOLOv8n 检测完成 ===")


if __name__ == "__main__":
    main()
