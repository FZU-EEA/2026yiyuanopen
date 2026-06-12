# OPTIC AR HUD · 几何与布局速查 v1.0

> 这是给执行 agent 的 **可计算几何参考**。所有坐标均以 .safe 容器为原点。

---

## 1. 画布与安全区

```
全画布:        1920 × 1080  (px, 固定)
.safe 容器:    1520 × 840   (left:200 top:120 right:200 bottom:120)
.safe 原点:    (200, 120) 全局 → (0, 0) safe-local
```

## 2. 三段式纵向网格 (safe-local 坐标)

```
Header   y ∈ [0,   140]   高 140   ← 屏幕标题 + 右上状态
Gutter-1 y ∈ [140, 180]   高 40    ← 空白
Main     y ∈ [180, 690]   高 510   ← 主内容
Gutter-2 y ∈ [690, 740]   高 50    ← 空白
Footer   y ∈ [740, 840]   高 100   ← 底部交互/提示
```

**关键 absolute 锚定**：

```css
.top  { position:absolute; left:0; right:0; top:0; }
.main { position:absolute; left:0; right:0; top:180px; bottom:170px; }
.bot  { position:absolute; left:0; right:0; bottom:0; }
```

`.main` 隐含高度：`840 - 180 - 170 = 490px`（与 510 略差 20px 用作主区与底缓冲）。
若需要 .main 完整 510px，将 `bottom:170px` 改为 `bottom:150px`。

---

## 3. Grid 列模板（强制）

| 用途 | grid-template-columns | gap |
|---|---|---|
| 三卡水平 | `1fr 1fr 1fr` | 36px |
| 主+副（左大）| `1.1fr 1fr` 或 `1.3fr 1fr` | 36px |
| 中央 dial + 控件 | `1fr 1fr` | 60px |
| 模式按键 4 选 1 | `1fr 1fr 1fr 1fr` | 14px |
| 场景选择 5 卡（中间放大）| `1fr 1fr 1.35fr 1fr 1fr` | 18px |
| ± 调节 (左/中/右) | `1fr auto 1fr` | 18px |
| 2×2 瓦片 | `1fr 1fr` (gap 14) × 2 行 | 14px |
| 顶部三向流 | `1fr 1fr 1fr` | 14px |
| 底部事件行 | `auto 1fr 1fr 1fr` | 48px |

---

## 4. 间距阶梯

```
14 px   相邻同类元素（按键之间、瓦片之间）
18 px   元素内部分组（数值 + 单位）
24 px   组件内部 padding 间距
36 px   独立 UI 集群之间
48 px   大区块之间（如 voice ↔ chips ↔ gestures）
60 px   主+副两栏（dial ↔ controls）
```

---

## 5. 元素高度参考（防溢出）

| 组件 | 典型高度 | 备注 |
|---|---|---|
| 卡片 (card) | 280–340 px | 含 28/32 内边距 |
| 仪表盘 (dial) | 440 × 440 | 中心数字 168px |
| 模式按键单格 | 100 px | padding 24 上下 |
| 状态药丸 (pill) | 44 px | padding 10 上下 + 字号 22 |
| 芯片 (chip) | 64 px | padding 18 上下 + 字号 24 |
| 按钮 (btn) | 70 px | padding 22 上下 + 字号 26 |
| 计量条 (meter) | 4 px | 高度严格 |
| 语音球 (orb) | 64 × 64 | 圆形 |
| 锚标记 (anchor) | 30 × 30 | 仅安全区外允许 |

---

## 6. 重叠检测算法（交付前 MUST 执行）

```pseudocode
for screen in [hud-main, scene-control, device-detail, energy-security, ...]:
    boxes = [
        # 每个 absolute 元素的 (x, y, w, h) safe-local 坐标
        ("top",   0, 0, 1520, 140),
        ("main",  0, 180, 1520, 510),
        ("bot",   0, 740, 1520, 100),
        # 加上每个卡片/按钮的 bounding box
    ]
    for (A, B) in combinations(boxes, 2):
        if intersects(A, B):
            FAIL("Overlap between {A.name} and {B.name}")
```

**已知合法的接触**：相邻 grid 单元之间的 gap 边缘允许 0px 接触（视觉上有 18+ gap 即可）。

**禁止**：任意两个非父子关系的 absolute 元素 bounding box 相交。

---

## 7. 已交付屏幕的几何验证记录

| 屏幕 | top y | main y | bot y | 间隙验证 |
|---|---|---|---|---|
| hud-main      | 0-140 | 290-629 (3 卡 grid)            | 744-840  | cards↔bot 115px ✓ |
| scene-control | 0-140 | 170-449 (5 卡) + 580-704 (delta) | 760-840 | picker↔delta 131px / delta↔bot 56px ✓ |
| device-detail | 0-140 | 200-670 (dial 440)            | bot+170  | dial 适配 470 高 main ✓ |
| energy-security | 0-140 | 190-670 (power 391/sec 448) | 776-840 | main↔bot 106px ✓ |

---

## 8. 视口适配（已通过 scale-to-fit）

```js
scale = min(viewport_w / 1920, viewport_h / 1080)
translate_x = (viewport_w - 1920 * scale) / 2
translate_y = (viewport_h - 1080 * scale) / 2
```

适配后画布始终居中、保持 16:9 比例。不会产生横向/纵向滚动条。
