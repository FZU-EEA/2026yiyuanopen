# AR 智能家居 HUD · 严格设计约束规范 v1.0

> **文件用途**：本规范是给其他 AI agent / UI 工程师执行精准 UI 设计的 **强制约束**。
> 所有 MUST / MUST NOT / NEVER / ALWAYS 条款不可妥协。
> 任何未在本规范中明确允许的视觉模式，默认禁止使用。
> 适用项目：嵌入式系统设计赛 OPTIC Home OS AR 眼镜端。

---

## 0. 硬件目标（不可协商）

| 参数 | 值 | 含义 |
|---|---|---|
| 显示分辨率 | 1920 × 1080 | 单眼，固定画布 |
| 视场角 (FOV) | 45° 对角 | 实际约 38°H × 22°V |
| 像素角度 | ≈ 0.024° / px | < 20px 字号在外周区域不可读 |
| 显示原理 | 透视式 (See-through) | 黑像素 = 不发光 = 真实世界透过 |
| 输入方式 | 注视(gaze) + 捏合(pinch) + 语音 | NO 鼠标、NO 触摸 |

**推论 — 强制约束的来源**：
- 因为黑像素 = 透明 → 任何 background 填充都会"挡住"真实世界 → 严禁大面积非黑色填充
- 因为像素角度大 → 字号必须放大 → 严禁 < 20px 的文字
- 因为 45° FOV 边缘色散 → 内容必须收缩到中心安全区
- 因为无指针输入 → 严禁 hover / active 状态样式

---

## 1. 画布与安全区

### 1.1 全局画布

```
画布尺寸：1920 × 1080 (固定)
单位：px
DOM：<div class="stage"> 必须为 1920 × 1080 固定尺寸
缩放：通过 JS scale-to-fit 适配视口（见 §11）
```

### 1.2 安全区（Safe Zone）

```
左上角：(200, 120)
右下角：(1720, 960)
尺寸：1520 × 840
```

**MUST**：所有 UI 内容必须放置在安全区内。
**MUST NOT**：安全区外 (x<200 或 x>1720 或 y<120 或 y>960) 出现任何文字、数据值、可交互元素。
**ALLOWED in periphery**：仅 §7.5 定义的锚定标记 (Anchor reticle) 可放置在安全区外。

### 1.3 安全区子分区（三段式纵向网格）

```
Header（标题/状态）：y ∈ [0, 140]     高度 140
Gutter-1 (空白)：    y ∈ [140, 180]   高度 40
Main（主内容）：     y ∈ [180, 690]   高度 510
Gutter-2 (空白)：    y ∈ [690, 740]   高度 50
Footer（交互/提示）：y ∈ [740, 840]   高度 100
```

**所有 y 值均为安全区局部坐标**（safe-relative）。即 absolute top:0 = 全局 y=120。

**MUST**：每个屏幕至少明确放置 Header 和 Main；Footer 可省略。
**MUST NOT**：内容跨越 Gutter 区域（Gutter 必须保持空白，作为视觉呼吸）。
**MUST**：相邻 UI 集群之间，间距 ≥ 36px。

---

## 2. 背景与填充规则

### 2.1 背景

```css
html, body { background: #000000; }
.stage { background: #000000; }
.safe { background: transparent; }
```

**MUST**：`html` / `body` / `.stage` 的 background **必须** 为纯 `#000000`。
**NEVER**：使用任何 `linear-gradient`、`radial-gradient`、`background-image`、非黑色 `background-color`。
**NEVER**：使用 `backdrop-filter`、`filter: blur()`（在 AR 透视底上无意义且耗 GPU）。

### 2.2 容器/卡片填充

```
ALLOWED: background: rgba(0,0,0,0.65)   作为半透明黑底用于增强对比 (可选)
ALLOWED: background: rgba(0,0,0, 0~1)   只要色相为纯黑
NEVER:   background: rgba(123,227,255,...) 大于 40×40px 的青色填充
NEVER:   background: 任何非黑色的实心填充
```

**唯一例外**：状态高亮 (`.active` / `.on`) 可使用 `rgba(123,227,255,0.10)` 极淡色调，且必须配合青色描边一起出现。

---

## 3. 颜色令牌（强制使用）

```css
:root{
  --fg:        #ffffff;                       /* 主要前景 */
  --fg-dim:    rgba(255,255,255,0.78);        /* 次要文字 */
  --muted:     rgba(255,255,255,0.46);        /* 辅助/标签 */
  --line:      rgba(140,220,255,0.34);        /* 主描边 */
  --line-soft: rgba(140,220,255,0.16);        /* 弱描边 */
  --accent:    #7be3ff;                       /* 主强调色（青蓝）*/
  --accent-dim:rgba(123,227,255,0.55);        /* 强调淡 */
  --ok:        #7df5b4;                       /* 状态：正常 */
  --warn:      #ffd166;                       /* 状态：警告 */
  --danger:    #ff7a7a;                       /* 状态：危险 */
}
```

### 3.1 颜色使用规则

| 颜色 | 唯一允许用途 |
|---|---|
| `--fg` | 主数值、屏幕标题、卡片名称 |
| `--fg-dim` | 描述文字、副标题 |
| `--muted` | 标签 (label)、单位、辅助 metadata |
| `--line` | 卡片/容器主描边 1.5px |
| `--line-soft` | 内部分隔线 1px |
| `--accent` | 强调标签、激活态描边、关键数据高光、品牌符号 |
| `--ok` | "在线"、"正常"、"已锁"、降低值的箭头 |
| `--warn` | "提醒"、"低优先"、"开启状态" |
| `--danger` | "离线"、"失联"、"危险" |

**MUST**：每屏 **只能使用 1 个 accent**（`--accent` 青蓝）。
**MUST NOT**：同屏出现第二种色相（如紫、绿、橙作为强调）。状态色 (ok/warn/danger) 仅在状态语义下使用，最多 4 个状态点 / 屏。
**NEVER**：自定义新的色相 (不允许引入 #ff00ff、#fc0、#90ee90 等)。

---

## 4. 字体与字号

### 4.1 字体栈

```css
--font-display: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', system-ui, sans-serif;
--font-mono:    'JetBrains Mono', 'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, monospace;
```

**MUST**：display 用于标题/数值；mono 用于标签/单位/时间码。
**NEVER**：使用 serif、cursive、装饰性字体。
**NEVER**：在同屏混入第三种字体家族。

### 4.2 字号阶梯（最小值绝对约束）

| 用途 | 最小字号 | 推荐字号 | 字重 | 字距 |
|---|---|---|---|---|
| 装饰/版权 | **20px** | 20px | 400 | 0.18em |
| 标签 (label/eyebrow) | **20px** | 22px | 500 mono | 0.32em uppercase |
| 元数据 | **20px** | 22px | 400 mono | 0.18em |
| 正文 | **22px** | 22-26px | 400 | normal |
| 描述/sub | **22px** | 24-28px | 400 | 0.04em |
| 按钮/芯片 | **24px** | 24-30px | 400 | 0.04em |
| 卡片名称 | **30px** | 32-38px | 400 | -0.005em |
| 屏幕标题 H1 | **64px** | 76-88px | 200 | -0.03em |
| 关键单值 | **64px** | 80-120px | 200-300 | -0.04em |
| 英雄数值 | **120px** | 132-240px | 100-200 | -0.06em |

**MUST NOT**：任何 < 20px 的可见文字（包括内部分隔的小标签）。
**MUST**：所有数字内容 `font-variant-numeric: tabular-nums`。
**MUST**：所有 mono 标签全大写 + 大字距 (letter-spacing ≥ 0.18em)。
**MUST**：display H1 字重 ≤ 300（细体）。
**NEVER**：使用 700+ 字重（透视底上 bold 会产生光晕模糊）。

### 4.3 行高

- 标题/数值：line-height 0.88–1（紧凑）
- 正文：line-height 1.3–1.5
- 卡片名称：line-height 1.1

---

## 5. 描边、间距、圆角

### 5.1 描边

```
默认描边宽度：1.5px solid var(--line)
弱化描边：    1px solid var(--line-soft)
激活描边：    2.5px solid var(--accent)
状态色描边：  1.5px solid var(--ok|warn|danger)
```

**NEVER**：描边宽度 < 1px 或 > 3px。
**NEVER**：虚线/点线 (`dashed` / `dotted`) — 除非用于 AR 空间锚定线 (§7.5)。

### 5.2 内边距 (padding)

| 容器类型 | 推荐 padding |
|---|---|
| 卡片 (card) | `28px 32px 24px` |
| 容器 (panel) | `28px 32px 26px` |
| 芯片 (chip) | `18px 30px` |
| 按钮 (button) | `22px 40px` |

### 5.3 间距 (gap / margin)

```
最小间距：14px (相邻同类元素)
标准间距：18–24px (元素内部分组)
集群间距：36–48px (独立 UI 集群之间)
```

### 5.4 圆角

```
NEVER: border-radius > 0 (除非用于纯几何符号)
ALLOWED EXCEPTIONS:
  - .dot 状态圆点：border-radius: 50%
  - .orb 语音球：border-radius: 50%
  - 圆形 SVG icon
所有 矩形 / 卡片 / 按钮 / 芯片 / 容器：MUST 圆角为 0
```

### 5.5 角标 (Corner Bracket) — 签名 AR 视觉元素

```css
.element::before, .element::after {
  content:''; position:absolute; width:18px; height:18px;
  border-color: var(--accent); border-style:solid; border-width:2px;
}
.element::before { top:-2px; left:-2px; border-right:0; border-bottom:0; }
.element::after  { bottom:-2px; right:-2px; border-left:0; border-top:0; }
```

**MUST**：所有"激活态"或"主聚焦"容器使用角标。
**MUST NOT**：所有 4 个角同时使用角标（仅左上 + 右下）。

---

## 6. 阴影、模糊、滤镜

### 6.1 阴影

```
NEVER: box-shadow 在 AR 上无物理意义
ALLOWED: 仅 box-shadow 用于 accent 元素的"发光"效果
         例：box-shadow: 0 0 10px var(--accent-dim);
ALLOWED: text-shadow 严禁
```

### 6.2 滤镜

```
NEVER: backdrop-filter
NEVER: filter: blur / brightness / saturate
ALLOWED: 仅 SVG <filter> 用于 glow 效果（极少使用）
```

---

## 7. 组件库（标准化）

### 7.1 标准卡片 (Card)

```html
<div class="card">
  <div class="label">主灯</div>            <!-- 22px mono accent uppercase -->
  <div class="name">客厅吸顶灯</div>       <!-- 34px display fg -->
  <div class="big">
    <span class="v">64</span>              <!-- 116px display fg -->
    <span class="u">%</span>               <!-- 32px mono muted -->
  </div>
  <div class="meter"><span style="width:64%"></span></div>  <!-- 4px tall -->
  <div class="sub">
    <div><span class="lab">色温</span>3000 K</div>
    <div><span class="lab">功率</span>18.4 W</div>
  </div>
</div>
```

**MUST**：卡片高度 ≤ 380px（确保 3 卡 grid 在 main 区放得下）。
**MUST**：卡片必须有 corner bracket（左上 + 右下）。
**MUST NOT**：卡片内嵌套 > 2 层卡片。

### 7.2 状态药丸 (Pill)

```html
<span class="pill on">在线</span>
```

```css
.pill {
  display: inline-block; padding: 10px 22px;
  border: 1.5px solid var(--line);
  font: 400 22px/1 var(--font-mono);
  letter-spacing: 0.22em; text-transform: uppercase;
  color: var(--fg-dim);
}
.pill.on { border-color: var(--ok); color: var(--ok); }
.pill.on::before { /* dot */ }
```

### 7.3 芯片 (Chip)

激活态 = accent 描边 + `rgba(123,227,255,0.10)` 极淡填充 + 内阴影描边。

### 7.4 计量条 (Meter)

```
高度: 4px
背景: rgba(140,220,255,0.10)
填充: var(--accent) + glow shadow
```

**NEVER**：使用渐变填充。仅纯色 + glow。

### 7.5 空间锚定标记 (Anchor Reticle)

放置在安全区外，30 × 30 十字 + 边框，用于暗示 AR 空间追踪。

```css
.anchor {
  width:30px; height:30px; border:2px solid var(--accent);
  position:absolute; pointer-events:none;
}
.anchor::before { /* 垂直竖线 */ }
.anchor::after  { /* 水平横线 */ }
```

**MUST**：每屏 anchor 数量 0–4 个。
**MUST**：anchor 放置在 `(safe.x±50, safe.y±50)` 附近。

### 7.6 语音球 (Voice Orb)

```
尺寸: 64×64 圆形
描边: 2px var(--accent)
内核: 36px 圆点 + 22px glow
动画: 1.6s ease-in-out infinite pulse (transform: scale 1↔0.78, opacity 1↔0.5)
```

**唯一允许的动效**：voice orb 的 pulse；其余元素必须 **静态**（AR 上动效消耗注意力）。

### 7.7 仪表盘 (Dial)

```
SVG viewBox: 通常 0 0 560 560（内部坐标）
渲染尺寸：≤ 440 × 440px（适配 main 高 470）
中心数值：font-size ≤ 168px
```

**MUST**：dial 必须在 main 容器内完整可见（不溢出）。

---

## 8. 元素密度（强制上限）

| 类型 | 单屏最大数量 |
|---|---|
| 卡片 (card) | 3 |
| 芯片 (chip) | 5 |
| 按钮 (button) | 4 |
| 状态药丸 (pill) | 4 |
| 状态点 (dot) | 6 |
| 单值数字 (key metric) | 5 |
| 文字段落 | 3 |
| **可交互元素总计** | **7** |
| **可见元素总计** | **24** |

**MUST NOT**：单屏超出上述任意上限。
**理由**：45° FOV + 1080p + 透视底，密度超过会导致认知过载和视觉竞争。

---

## 9. 布局规则

### 9.1 区域定位（强制）

每个区域必须使用 `position: absolute` 锚定到安全区边界：

```css
/* Header 锚顶部 */
.top { position: absolute; left: 0; right: 0; top: 0; }

/* Main 显式高度 */
.main { position: absolute; left: 0; right: 0; top: 180px; bottom: 170px; }

/* Footer 锚底部 */
.bot { position: absolute; left: 0; right: 0; bottom: 0; }
```

**MUST**：使用 absolute + safe 容器，禁止整页 flex 流式布局（无法保证精确像素位置）。

### 9.2 Grid 强制规则

```
主网格列数：1 / 2 / 3 / 4 / 5
其他列数：严禁（6 列以上密度过高，7+ 不对齐）
gap 推荐值：18 / 24 / 36 / 48 px
```

### 9.3 对齐

**MUST**：所有文字左对齐或居中；数值列右对齐或采用 tabular-nums。
**NEVER**：随机对齐方式；同列内左右混合。

### 9.4 重叠检查（在交付前 MUST 执行）

对每个屏幕计算：
1. 每个 absolute 元素的 `(x, y, width, height)` bounding box
2. 检查两两矩形是否相交
3. 若相交，必须修复（缩小元素、移动位置、或合并）

---

## 10. 禁止的视觉模式（绝对清单）

下列模式 **NEVER** 出现在任何 AR 屏幕：

```
❌ 任何渐变背景（linear-gradient / radial-gradient）
❌ 任何非纯黑的实心大色块（> 200×200px）
❌ 圆角矩形（border-radius > 0 on 矩形容器）
❌ box-shadow 用作视觉装饰（仅允许 accent glow）
❌ backdrop-filter / filter: blur
❌ 装饰性 emoji（✨ 🚀 🎯 🎉 等）
❌ < 20px 文字
❌ > 700 字重
❌ serif 字体作为主字体
❌ hover / active / focus 视觉变化（AR 无指针）
❌ 鼠标光标提示 (cursor: pointer / not-allowed)
❌ 滚动条 (overflow: scroll；任何屏都必须是定屏)
❌ 第二种 accent 色相（仅允许 #7be3ff）
❌ "Feature One / Feature Two" 类占位文字
❌ "10× faster / 99.9% uptime" 类无来源数据
❌ AI 风格暖橙/米色/粉色背景
❌ 模拟现实环境的图片背景（透视底上会被光照遮蔽）
❌ 大于 24px 的虚线 / 点线（仅 anchor 锚线允许）
❌ 多重 transform 嵌套缩放（破坏 fit() 脚本）
```

---

## 11. Scale-to-Fit 脚本（强制使用）

每个屏幕 HTML 文件 **必须** 包含以下脚本（一字不改）：

```html
<script>
  (function(){
    var stage=document.getElementById('stage');
    function fit(){
      var s=Math.min(window.innerWidth/1920, window.innerHeight/1080);
      var tx=(window.innerWidth-1920*s)/2, ty=(window.innerHeight-1080*s)/2;
      stage.style.transform='translate('+tx+'px,'+ty+'px) scale('+s+')';
    }
    window.addEventListener('resize',fit); fit();
  })();
</script>
```

**对应 CSS（强制）**：

```css
*{box-sizing:border-box;margin:0;padding:0}
html, body {
  height:100%; width:100%;
  background:#000; color:#fff;
  font-family: var(--font-display);
  overflow:hidden;
  -webkit-font-smoothing:antialiased;
}
.stage {
  position:fixed; left:0; top:0;
  width:1920px; height:1080px;
  transform-origin:top left;
  overflow:hidden;
  background:#000;
}
.safe {
  position:absolute;
  left:200px; top:120px; right:200px; bottom:120px;
}
```

**MUST**：每屏 root 容器为 `<div class="stage" id="stage"><div class="safe">...</div></div>`。
**MUST**：`overflow:hidden` 永远存在于 html, body, .stage。
**NEVER**：移除 fit() 脚本；任何屏改变缩放方式。

---

## 12. 交互词汇（HUD 标准）

仅以下 3 种交互输入：

| 输入 | 视觉提示符号 | 描述文本 |
|---|---|---|
| 注视 (Gaze) | `⊙` | "0.6 秒预览" / "GAZE" |
| 捏合 (Pinch) | `✌` | "确认" / "PINCH TO CONFIRM" |
| 语音 (Voice) | `●` 配合 voice-orb | "已唤醒" / "VOICE" |

**MUST NOT**：出现 "Click"、"Tap"、"Drag"、"Swipe"、"Hover"、"Right-click"、"Scroll"、键盘提示。

---

## 13. 屏幕标准结构模板

每个 AR 屏 HTML 文件 **必须** 遵循以下骨架：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=1920,initial-scale=1">
  <title>OPTIC HUD · {SCREEN_NAME}</title>
  <style>
    :root { /* §3 颜色 + §4 字体令牌 */ }
    /* §11 base reset + .stage + .safe */
    /* 屏幕专属样式 */
  </style>
</head>
<body>
  <div class="stage" id="stage">
    <!-- §7.5 锚标记 (可选) -->
    <div class="safe">
      <div class="top">    <!-- Header (y 0-140) --> </div>
      <div class="main">   <!-- Main (y 180-690) --> </div>
      <div class="bot">    <!-- Footer (y 740-840) --> </div>
    </div>
  </div>
  <script>/* §11 fit() */</script>
</body>
</html>
```

---

## 14. 内容真实性约束

### 14.1 设备命名

设备名称必须真实可信，对应真实嵌入式品类：
- ✅ "Midea CA-32 变频空调"、"Aqara 智能开关"、"Yeelight 吸顶灯"、"小米米家网关"
- ❌ "Device 1"、"Smart Light"、"Cool Gadget"

### 14.2 协议术语

必须使用真实嵌入式生态协议：
- ✅ Matter 1.3 over Thread / Zigbee 3.0 / Wi-Fi 6 / BLE Mesh / Modbus RTU
- ❌ "SmartProtocol"、"FastConnect"

### 14.3 数值合理性

| 指标 | 合理范围 |
|---|---|
| 边缘 RTT | 1.5 – 8 ms |
| 网关吞吐 | 50 – 200 设备 |
| 家庭实时功率 | 0.5 – 12 kW |
| 光伏输出 | 0 – 6 kW |
| AC 设定温度 | 16 – 30 °C |
| 灯光亮度 | 0 – 100 % / 色温 2700 – 6500 K |

**MUST NOT**：编造不合理数据（如 0.001ms RTT、500kW 家庭功耗）。

---

## 15. 交付前自检清单（P0 必须全部通过）

每屏交付前 **MUST** 逐项核对：

```
[ ] P0 安全区：所有内容在 (200, 120) – (1720, 960) 内
[ ] P0 背景：html/body/.stage 为 #000000，无渐变
[ ] P0 字号：最小可见文字 ≥ 20px
[ ] P0 字重：所有文字字重 ≤ 500
[ ] P0 重叠：使用 §9.4 几何检查，无元素重叠
[ ] P0 圆角：所有矩形 border-radius = 0
[ ] P0 颜色：仅使用 §3 定义的颜色令牌
[ ] P0 密度：可交互元素 ≤ 7、可见元素 ≤ 24
[ ] P0 交互：无 hover/click 视觉、无鼠标提示
[ ] P0 缩放：fit() 脚本完整未改
[ ] P0 锚定：每个 region 用 absolute 锚定，无流式布局崩溃风险

[ ] P1 字体：display + mono 两种家族
[ ] P1 间距：相邻元素 ≥ 14px，独立集群 ≥ 36px
[ ] P1 角标：激活/主聚焦容器有左上 + 右下角标
[ ] P1 状态色：ok/warn/danger 仅在状态语义下使用
[ ] P1 数据：所有数值真实合理（§14.3）

[ ] P2 锚标记：≥ 1 个 anchor 暗示 AR 空间追踪
[ ] P2 单 accent：每屏仅 1 个青蓝主强调色
[ ] P2 标签语：英文标签全大写 + 字距 ≥ 0.18em
```

任意 P0 失败：**MUST NOT** 交付。
任意 P1 失败：必须说明原因后再交付。

---

## 16. 命名与文件组织

```
project/
├── index.html                  # 评审/总览入口
└── screens/
    ├── hud-main.html           # 主控视图
    ├── scene-control.html      # 场景切换
    ├── device-detail.html      # 设备详情
    ├── energy-security.html    # 能源与安防
    └── {custom-screen}.html    # 自定义屏
```

**MUST**：每个 screens/*.html 是独立可单独打开的完整 HTML（自包含样式与脚本）。
**MUST**：每个 screens/*.html 通过 fit() 适配任意视口。
**MUST**：index.html 通过 `<iframe>` 嵌入 screens/*.html 作为预览。

---

## 17. 版本控制

```
当前版本: v1.0
颁布日期: 2026-05-26
适用范围: 嵌入式系统设计赛 OPTIC Home OS · AR HUD 模块全部 UI 屏
```

任何与本规范冲突的实现：**MUST** 修改实现，**NOT** 修改规范。
规范修订需在项目负责人签字 + 评审通过后方可。

---

## 附录 A · 区域几何速查表

| 区域 | x 范围 (safe-local) | y 范围 (safe-local) | 宽 | 高 |
|---|---|---|---|---|
| 全画布 | 0–1920 | 0–1080 | 1920 | 1080 |
| 安全区 | 200–1720 | 120–960 | 1520 | 840 |
| Header | 0–1520 | 0–140 | 1520 | 140 |
| Main | 0–1520 | 180–690 | 1520 | 510 |
| Footer | 0–1520 | 740–840 | 1520 | 100 |

## 附录 B · 颜色十六进制与 OKLCH 对照

```
#000000  oklch(0 0 0)            背景纯黑
#ffffff  oklch(100% 0 0)         主前景白
#7be3ff  oklch(84% 0.14 198)     主强调青蓝
#7df5b4  oklch(89% 0.16 152)     状态绿
#ffd166  oklch(84% 0.15 80)      状态黄
#ff7a7a  oklch(72% 0.18 22)      状态红
```

## 附录 C · 强制依赖文件

无外部 CSS / JS 依赖。所有样式 **MUST** 内联在单一 HTML `<style>` 块中。
所有脚本 **MUST** 内联在单一 HTML `<script>` 块中。
**NEVER**：引用 CDN / Google Fonts / Tailwind / Bootstrap / 任何外部库。

---

**【签收声明】**
执行此规范的 AI agent / 工程师，视为已完整阅读并接受本约束。
任何偏离本规范的设计输出，必须在交付时显式声明偏离项与原因。
