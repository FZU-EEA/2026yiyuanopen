# 极坐标(θ,r) → 走廊坐标(px,py),纯函数,可在 CPython 单测
import math


def polar_to_local(theta_deg, r):
    """雷达极坐标 → 雷达局部直角:xr=沿走廊分量, yr=横跨(沿 boresight)分量"""
    t = math.radians(theta_deg)
    return r * math.sin(t), r * math.cos(t)


def to_corridor(target, cal):
    """target: {"theta","r"} 或已给 {"x","y"};cal: {OX,SX,OY,SY} 仿射标定

    实测确认(非最初假设):雷达 x=深度距离(数值越大离雷达越远,实测持续为负值,
    取绝对值消除符号影响),y=左右侧偏(决定灯条上的具体位置)。
    px(灯条位置) ← y ;  py(远近/聚焦程度) ← |x|
    """
    if "x" in target and "y" in target:
        # 两点标定实测(2026-07-21): 人沿灯条走 y 变(1.08->5.06)、x 几乎不动
        #   -> y=沿灯条(平行)=灯条位置;  x=深度(垂直)=远近/聚焦
        lateral = target["y"]
        depth = target["x"]
    else:
        lateral, depth = polar_to_local(target["theta"], target["r"])
    px = cal["OX"] + cal["SX"] * lateral        # 沿灯条位置 (m)
    py = cal["OY"] + cal["SY"] * abs(depth)     # 远近/聚焦距离 (m),越大越泛光
    return px, py


def solve_affine_1d(a0, out0, a1, out1):
    """两点标定:解 out = off + scale*a"""
    if a1 == a0:
        return out0, 1.0
    scale = (out1 - out0) / (a1 - a0)
    off = out0 - scale * a0
    return off, scale
