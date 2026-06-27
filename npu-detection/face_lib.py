#!/usr/bin/env python3
"""人脸门禁公共库: RetinaFace 检测 + 关键点对齐 + ArcFace 识别。纯 numpy+PIL(板子无 cv2)。"""
import numpy as np
from math import ceil
from itertools import product
from PIL import Image

RETINA_SIZE = 320
# ---- RetinaFace 先验框(只算一次) ----
def prior_box(size=RETINA_SIZE):
    min_sizes = [[16, 32], [64, 128], [256, 512]]
    steps = [8, 16, 32]
    fmaps = [[ceil(size/s), ceil(size/s)] for s in steps]
    anchors = []
    for k, f in enumerate(fmaps):
        for i, j in product(range(f[0]), range(f[1])):
            for ms in min_sizes[k]:
                s_kx = ms/size; s_ky = ms/size
                cx = (j+0.5)*steps[k]/size; cy = (i+0.5)*steps[k]/size
                anchors += [cx, cy, s_kx, s_ky]
    return np.array(anchors).reshape(-1, 4)

_PRIORS = prior_box()

def _box_decode(loc, priors):
    v = [0.1, 0.2]
    b = np.concatenate((priors[:, :2] + loc[:, :2]*v[0]*priors[:, 2:],
                        priors[:, 2:]*np.exp(loc[:, 2:]*v[1])), 1)
    b[:, :2] -= b[:, 2:]/2; b[:, 2:] += b[:, :2]
    return b

def _landm_decode(pre, priors):
    v = [0.1, 0.2]
    return np.concatenate([priors[:, :2] + pre[:, i:i+2]*v[0]*priors[:, 2:] for i in range(0, 10, 2)], 1)

def _nms(dets, thr=0.4):
    x1, y1, x2, y2, sc = dets[:, 0], dets[:, 1], dets[:, 2], dets[:, 3], dets[:, 4]
    areas = (x2-x1+1)*(y2-y1+1); order = sc.argsort()[::-1]; keep = []
    while order.size > 0:
        i = order[0]; keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]]); yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]]); yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0, xx2-xx1+1); h = np.maximum(0, yy2-yy1+1); inter = w*h
        ovr = inter/(areas[i]+areas[order[1:]]-inter)
        order = order[np.where(ovr <= thr)[0]+1]
    return keep

def letterbox(img_np, size=RETINA_SIZE, bg=114):
    h, w = img_np.shape[:2]
    r = min(size/w, size/h); nw, nh = int(w*r), int(h*r)
    im = Image.fromarray(img_np).resize((nw, nh), Image.BILINEAR)
    cv = Image.new('RGB', (size, size), (bg, bg, bg))
    ox, oy = (size-nw)//2, (size-nh)//2; cv.paste(im, (ox, oy))
    return np.asarray(cv), r, ox, oy

def detect_faces(rknn_retina, frame_rgb, score_thr=0.5):
    """返回 [(x1,y1,x2,y2,score, 10个关键点...)] 原图坐标。"""
    lb, r, ox, oy = letterbox(frame_rgb)
    out = rknn_retina.inference(inputs=[np.expand_dims(lb, 0)])
    loc, conf, landm = out
    boxes = _box_decode(loc.squeeze(0), _PRIORS)
    scores = conf.squeeze(0)[:, 1]
    lms = _landm_decode(landm.squeeze(0), _PRIORS)
    boxes = boxes*RETINA_SIZE
    boxes[:, 0::2] = (boxes[:, 0::2]-ox)/r; boxes[:, 1::2] = (boxes[:, 1::2]-oy)/r
    lms = lms*RETINA_SIZE
    lms[:, 0::2] = (lms[:, 0::2]-ox)/r; lms[:, 1::2] = (lms[:, 1::2]-oy)/r
    inds = np.where(scores > score_thr)[0]
    if len(inds) == 0:
        return []
    boxes, lms, scores = boxes[inds], lms[inds], scores[inds]
    order = scores.argsort()[::-1]
    boxes, lms, scores = boxes[order], lms[order], scores[order]
    dets = np.hstack((boxes, scores[:, None])).astype(np.float32)
    keep = _nms(dets, 0.4)
    res = []
    for i in keep:
        res.append((*dets[i][:4].tolist(), float(dets[i][4]), *lms[i].tolist()))
    return res

# ---- 关键点对齐(Umeyama 相似变换 -> 112x112) ----
_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                 [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float64)

def _umeyama(src, dst):
    n = src.shape[0]
    sm, dm = src.mean(0), dst.mean(0)
    sd, dd = src-sm, dst-dm
    A = dd.T @ sd / n
    d = np.ones(2)
    if np.linalg.det(A) < 0:
        d[1] = -1
    U, S, Vt = np.linalg.svd(A)
    R = U @ np.diag(d) @ Vt
    scale = (S @ d) / (sd.var(0).sum())
    T = np.eye(3)
    T[:2, :2] = scale*R
    T[:2, 2] = dm - scale*R @ sm
    return T  # src->dst

def align_face(frame_rgb, landmarks10):
    src = np.array(landmarks10, dtype=np.float64).reshape(5, 2)
    T = _umeyama(src, _DST)
    Tinv = np.linalg.inv(T)
    data = (Tinv[0, 0], Tinv[0, 1], Tinv[0, 2], Tinv[1, 0], Tinv[1, 1], Tinv[1, 2])
    aligned = Image.fromarray(frame_rgb).transform((112, 112), Image.AFFINE, data, resample=Image.BILINEAR)
    return np.asarray(aligned)

def embed(rknn_arc, aligned112_rgb):
    out = rknn_arc.inference(inputs=[np.expand_dims(aligned112_rgb, 0)])
    v = np.asarray(out[0]).reshape(-1).astype(np.float32)
    n = np.linalg.norm(v)
    return v/n if n > 0 else v
