"""优化后处理: filter-first —— 先按类别分数阈值过滤, 只对通过的少数网格点
做 DFL 解码, 避免对全部 8400 点做 softmax。等价于原 post_process 但快得多。"""
import numpy as np
OBJ_THRESH, NMS_THRESH, IMG = 0.25, 0.45, 640

def _nms(boxes, scores):
    x, y = boxes[:,0], boxes[:,1]
    w, h = boxes[:,2]-boxes[:,0], boxes[:,3]-boxes[:,1]
    areas = w*h; order = scores.argsort()[::-1]; keep=[]
    while order.size>0:
        i=order[0]; keep.append(i)
        xx1=np.maximum(x[i],x[order[1:]]); yy1=np.maximum(y[i],y[order[1:]])
        xx2=np.minimum(x[i]+w[i],x[order[1:]]+w[order[1:]]); yy2=np.minimum(y[i]+h[i],y[order[1:]]+h[order[1:]])
        w1=np.maximum(0.,xx2-xx1+1e-5); h1=np.maximum(0.,yy2-yy1+1e-5)
        inter=w1*h1; ovr=inter/(areas[i]+areas[order[1:]]-inter)
        order=order[np.where(ovr<=NMS_THRESH)[0]+1]
    return np.array(keep)

def post_process_fast(outs):
    ar16 = np.arange(16, dtype=np.float32).reshape(1,16,1)
    B=[]; C=[]; S=[]
    for i in range(3):
        box = np.asarray(outs[i*3]);  cls = np.asarray(outs[i*3+1])
        gh, gw = box.shape[2], box.shape[3]; stride = IMG//gh; Ncell=gh*gw
        cls_f = cls.reshape(80, Ncell)              # (80,N)
        maxs = cls_f.max(0)
        keep = np.where(maxs >= OBJ_THRESH)[0]      # 只留通过阈值的点
        if keep.size == 0: continue
        clsid = cls_f[:, keep].argmax(0)
        scores = maxs[keep]
        # 只对 keep 的点做 DFL
        bk = box.reshape(64, Ncell)[:, keep].reshape(4,16,keep.size)
        bk = bk - bk.max(1, keepdims=True)
        e = np.exp(bk); e /= e.sum(1, keepdims=True)
        ltrb = (e*ar16).sum(1)                      # (4,k)
        cols = (keep % gw).astype(np.float32) + 0.5
        rows = (keep // gw).astype(np.float32) + 0.5
        x1=(cols-ltrb[0])*stride; y1=(rows-ltrb[1])*stride
        x2=(cols+ltrb[2])*stride; y2=(rows+ltrb[3])*stride
        B.append(np.stack([x1,y1,x2,y2],1)); C.append(clsid); S.append(scores)
    if not B: return None,None,None
    boxes=np.concatenate(B); classes=np.concatenate(C); scores=np.concatenate(S)
    nb,nc,ns=[],[],[]
    for c in set(classes.tolist()):
        idx=np.where(classes==c)[0]
        k=_nms(boxes[idx], scores[idx])
        if k.size: nb.append(boxes[idx][k]); nc.append(classes[idx][k]); ns.append(scores[idx][k])
    if not nc: return None,None,None
    return np.concatenate(nb), np.concatenate(nc), np.concatenate(ns)
