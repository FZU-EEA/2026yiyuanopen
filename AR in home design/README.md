# AR in Home Design · 设计交付包

面向 **嵌入式系统设计赛 OPTIC Home OS** AR 眼镜端 UI 模块的严格设计规范与参考实现。
本目录是给其他 AI agent / UI 工程师 **直接消费** 的设计源，不是可读文档。

---

## 目录结构

```
AR in home design/
├── README.md                                ← 你正在读
├── AR-HOME-DESIGN-CONSTRAINTS.md            ← 主规范 (657 行, 17 章+3 附录)
│                                              强制约束 MUST / MUST NOT / NEVER / ALWAYS
│                                              所有 UI 设计的最高权威
│
├── design-system/                           ← 可复用设计资产
│   ├── tokens.css                           ← CSS 变量令牌 + 基础重置
│   ├── components.css                       ← 14 个标准组件类
│   ├── scale-to-fit.js                      ← 强制 1920×1080 适配脚本
│   ├── screen-template.html                 ← 新屏起点模板（复制即用）
│   └── geometry-spec.md                     ← 坐标 / 间距 / 重叠检测速查
│
└── reference-screens/                       ← 已交付的参考实现 (P0 全部通过)
    ├── launcher-index.html                  ← 评审版总览页
    ├── hud-main.html                        ← 主控视图：时间 + 3 设备卡 + 场景芯片
    ├── scene-control.html                   ← 情景模式：5 卡水平选择 + delta 预测
    ├── device-detail.html                   ← 设备详情：变频空调闭环 + 440px 仪表
    └── energy-security.html                 ← 能源 + 安防：实时功率 + 4 瓦片 + 事件
```

---

## 给执行 agent 的指令（按此顺序消费）

1. **先读规范** — `AR-HOME-DESIGN-CONSTRAINTS.md`
   特别注意第 0、1、2、3、4、10、11 章（硬件目标 / 安全区 / 背景 / 颜色 / 字号 / 禁止清单 / 强制脚本）。

2. **新建屏幕** — 复制 `design-system/screen-template.html` 为起点。
   不要从空白 HTML 开始；模板已经把令牌、安全区、scale-to-fit 全部内联。

3. **填内容** — 在 `region-main` 内组合 `design-system/components.css` 提供的组件类。
   不要自己写新组件类；如确实需要扩展，遵循规范第 7 章命名约定，并在第二个 `<style>` 块声明。

4. **参考实现** — 看 `reference-screens/*.html` 找最接近的布局模式照着改。
   它们的 SVG 仪表、grid 模板、状态色用法都是已验证可用的。

5. **几何自检** — 写完后用 `design-system/geometry-spec.md` 第 6 节的算法核对所有 absolute 元素 bounding box，必须无重叠。

6. **P0 自检** — 用规范第 15 章清单逐项打勾，任何 P0 失败禁止交付。

---

## 硬约束摘要（最容易踩的坑）

| 错误模式 | 正确做法 |
|---|---|
| 用 `linear-gradient` 当背景 | 背景必须 `#000000`，黑像素 = AR 透视 |
| 文字 < 20px | AR 像素角度 ≈ 0.024°，最小可见 20px |
| 圆角矩形（`border-radius` > 0） | 所有矩形容器圆角为 0；圆形元素例外 |
| 同屏出现紫/绿/橙作强调 | 唯一 accent = `#7be3ff`；状态色仅在语义下用 |
| `hover` / `cursor: pointer` 样式 | AR 无指针，禁止任何 hover/click 视觉变化 |
| `box-shadow` 做装饰 | 仅 accent glow 允许 |
| 自己写 scale 脚本 | 必须用 `scale-to-fit.js` 一字不改 |
| 卡片塞超过 380px 高 | 三卡 grid 必须放进 510px 高的 main 区 |
| 单屏元素 > 24 个 | 45° FOV 上认知过载，每屏 ≤ 24 元素 / ≤ 7 可交互 |

---

## 设计语言一句话总结

**深色透视 HUD + 单一青蓝主色 + 玻璃描边面板 + 等宽数据**
**为 45° FOV 1080p AR 眼镜优化：内容收缩、字号放大、黑底透明。**

---

## 版本

```
v1.0 · 2026-05-26 · 嵌入式系统设计赛 OPTIC Home OS · AR HUD 模块
```

所有偏离本规范的输出，须在交付时显式说明偏离项与理由。
