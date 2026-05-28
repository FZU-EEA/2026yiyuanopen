# Smart Home Slint UI — Frontend Handoff Doc

> 这份文档专给"只改前端 UI/动画"的 AI。改完之后由另一个负责后端/部署的人/Agent 把改动编译到板子上验证。**你 only touch 这份文档明确允许的文件**；后端、Rust、systemd unit、Cargo.toml 都不归你管。

---

## 1. 项目极简背景

- **设备**：RK3568 开发板（aarch64 Linux），800×1280 LCD，64 Hz vsync，旋转 90°
- **UI 框架**：Slint 1.16（Rust），渲染器 Skia GPU-accelerated（OpenGL ES 3.2 on Mali G52）
- **数据来源**：本地 FastAPI 后端 `http://127.0.0.1:8765/api/*` + WebSocket `/api/ws`
- **架构**：前后端完全分离。**UI 只画图**，所有数据/硬件交互在后端
- **你的所有改动**：纯 `.slint` 文件 = UI 描述 + 动画。不写一行 Rust

---

## 2. 你能动的文件目录

```
smart-home-slint/
├── ui/
│   ├── main.slint              ← 顶层 AppWindow，所有页面入口
│   ├── theme.slint             ← 颜色 / 间距 / 字号 / 动效常量 ★ 改全局观感来这
│   └── components/             ← 各组件（每个 .slint 一个）
│       ├── device-card.slint            ← 设备卡（首页主体）
│       ├── favorite-tile.slint          ← 收藏 tile（首页顶部一行）
│       ├── scene-tile.slint             ← 场景 tile（侧边栏）
│       ├── room-row.slint               ← 房间行（侧边栏）
│       ├── family-strip.slint           ← 家庭成员头像条
│       ├── music-card.slint             ← 音乐卡
│       ├── sensor-card.slint            ← 传感器卡
│       ├── ec-hero.slint                ← EC200U 主面板
│       ├── glass-card.slint             ← 玻璃质感卡片基类
│       ├── bottom-nav-bar.slint         ← 底部导航
│       ├── ble-detail-dialog.slint      ← BLE 详情对话框
│       ├── wifi-dialog.slint            ← WiFi 扫描对话框
│       ├── bluetooth-dialog.slint       ← 蓝牙扫描对话框
│       ├── osk.slint                    ← 屏上键盘
│       ├── camera-dialog.slint          ← 摄像头对话框
│       ├── settings-page.slint          ← 设置页
│       ├── energy-page.slint            ← 能源页
│       ├── security-page.slint          ← 安防页
│       ├── mqtt-page.slint              ← MQTT/DSLamp 页
│       ├── xiaomi-page.slint            ← 米家页
│       ├── lock-screen.slint            ← 锁屏
│       ├── doorbell-overlay.slint       ← 门铃浮层
│       └── ... 等等
└── assets/                     ← 字体等资源（一般不动）
```

`new/` 目录是相同内容的快照（用户要求两份并存）。**改动 `smart-home-slint/` 后必须同步到 `new/`**（用 `cp -r` 或同等）。

---

## 3. 红线（绝对不动）

- ❌ `smart-home-slint/src/*.rs` — Rust 实现，已经稳了
- ❌ `smart-home-slint/Cargo.toml` / `Cargo.lock` — 依赖管理，乱动会破坏 Skia 配置
- ❌ `smart-home-slint/tools/*.service` / `*.conf` — systemd / mosquitto 部署文件
- ❌ `smart-home-ui/backend/**` — Python 后端，跟 UI 没关系
- ❌ `assets/MaterialIcons-Regular.otf` — 字体文件

只动 `.slint` 文件。

---

## 4. Slint 语法 30 秒速通

```slint
import { Theme } from "../theme.slint";

export component MyCard inherits Rectangle {
    // 1. 外部传入的参数
    in property <string> title;
    in property <bool> active: false;

    // 2. 内部状态
    property <float> appear-t: 0;
    init => { appear-t = 1.0; }            // 挂载时触发

    // 3. 回调（用户操作 → Rust）
    callback clicked();

    // 4. 视觉属性
    width: 200px;
    height: 120px;
    border-radius: Theme.r-md;
    background: active ? Theme.accent : Theme.glass-card;

    // 5. 动画
    animate background {
        duration: Theme.motion-mid;
        easing: Theme.standard-ease;
    }

    // 6. 嵌套子元素
    Text {
        text: title;
        font-size: Theme.text-lg;
        color: Theme.text1;
    }

    // 7. 触摸捕获
    ta := TouchArea {
        clicked => { root.clicked(); }
    }
}
```

**核心规则**：
- 属性赋值用 `property: value;`（带类型时 `property <type> name: default;`）
- 子元素是顺序 emit 的（先 emit 的在底层）
- `:=` 是命名 element（`card := Rectangle {}` 可以在其他地方用 `card.width`）
- `=>` 是 callback 实现（`clicked => { ... }`）
- 单位必须带：`px / pt / %` for length，`ms / s` for duration

---

## 5. Theme tokens（`ui/theme.slint`）—— ★ 直接用这些常量保证全局一致

```slint
// 颜色（iOS 系统色）
Theme.accent       // #007AFF 主色蓝
Theme.warm         // #FF9500 橙
Theme.purple       // #AF52DE 紫
Theme.green        // #34C759 成功绿
Theme.rose         // #FF5975 警示粉红
Theme.text1        // #1C1C1E 主文字
Theme.text2        // #3C3C43 次要文字
Theme.text3        // #8E8E93 弱化文字
Theme.glass-card   // rgba(255,255,255,0.62) 玻璃卡背景
Theme.separator    // #DCDAE1 分隔线

// 圆角
Theme.r-sm   // 12px
Theme.r-md   // 18px
Theme.r-lg   // 24px
Theme.r-xl   // 28px
Theme.r-pill // 999px

// 间距
Theme.sp-1 .. sp-6   // 4 / 8 / 12 / 16 / 20 / 24 px

// 字号
Theme.text-xs   // 10px
Theme.text-sm   // 12
Theme.text-md   // 14
Theme.text-lg   // 18
Theme.text-xl   // 24
Theme.text-2xl  // 32
Theme.text-huge // 44

// 动效时长（已调过的最佳值）
Theme.motion-fast      // 180ms  — 颜色变化 / 高亮 / 小图标
Theme.motion-mid       // 280ms  — 主要属性变化
Theme.motion-slow      // 420ms  — 大尺寸过渡

Theme.press-duration   // 200ms  — 按下/弹起反馈，带 spring overshoot
Theme.tab-fade-duration // 240ms — tab 切换淡入

// 缓动（重要）
Theme.standard-ease    // cubic-bezier(0.4, 0, 0.2, 1) — 默认就用它
```

---

## 6. ★ 性能陷阱（血泪经验，必读）

### 6.1 不要用 `animation-tick()` 做连续动画

```slint
// ❌ 致命错误：每帧都 invalidate → lazy 模式失效 → CPU 烧到 60%
property <float> pulse: 0.5 + 0.5 * sin(animation-tick() * 360deg / 3s);

// ✅ 正确：事件触发的一次性 transition
shadow-blur: is-on ? 6px : 0px;
animate shadow-blur {
    duration: Theme.motion-mid;
    easing: Theme.standard-ease;
}
```

任何 `animation-tick()` 驱动的属性都让 Slint 永远不进入 idle 状态，每帧重画。

### 6.2 `cache-rendering-hint: true` — 用对地方才省，用错地方更慢

| 用在哪 | Skia 效果 |
|---|---|
| **大块静态区域**（sidebar / favorites 行 / 顶部 hero） | ✅ 显著加速 |
| **频繁动画的小元素**（带 appear-t / pulse 的卡片） | ❌ 反而更慢，因为每帧 invalidate → 重建 offscreen FBO |

**规则**：只在"几乎不变化"的容器上加 cache hint。已经动画的组件不要加。

### 6.3 在 Layout 子元素上不能直接绑 `y`

```slint
HorizontalLayout {
    Rectangle {
        y: 5px;  // ❌ 编译错误 "y cannot be set, layout is already setting it"
    }
}
```

如果想做"按下下沉"效果，要么 wrap 一个 Rectangle，要么改 `opacity` 而非 `y`，要么把它放在非 Layout 的 Rectangle 里。

`DeviceCard / SceneTile / FavoriteTile` 作为 component **可以**在 component 定义内部用 `y: ...`（外层是 component root，不是 layout 子元素）。

---

## 7. 推荐动画模式

### 7.1 按下反馈（已在所有可点卡片上）

```slint
ta := TouchArea {
    clicked => { root.clicked(); }
}
y: ta.pressed ? 4px : 0px;          // 下沉 4px
opacity: ta.pressed ? 0.88 : 1.0;   // 微弱变暗
animate y, opacity {
    duration: Theme.press-duration;          // 200ms
    easing: cubic-bezier(0.34, 1.56, 0.64, 1); // spring overshoot
}
```

### 7.2 入场动画（带 stagger 间隔）

```slint
in property <duration> appear-delay: 0ms;  // 父组件传入
property <float> appear-t: 0;
init => { appear-t = 1.0; }
animate appear-t {
    duration: 280ms;
    delay: appear-delay;       // ← 关键：per-instance 延迟
    easing: cubic-bezier(0.4, 0, 0.2, 1);  // = Theme.standard-ease 内联
}
opacity: appear-t;
y: (1.0 - appear-t) * 4px;     // 上滑 4px (越小越平滑)
```

父组件使用：
```slint
for f[i] in favorites: FavoriteTile {
    appear-delay: i * 30ms;    // 6 个 tile 错峰 0/30/60/90/120/150ms
    // ... other props
}
```

### 7.3 状态切换（颜色/背景）

```slint
background: active ? Theme.accent : Theme.glass-card;
animate background {
    duration: Theme.motion-mid;
    easing: Theme.standard-ease;
}
```

### 7.4 弹簧"激活"反馈（场景被选中、toggle thumb）

```slint
property <float> active-t: active ? 1.0 : 0.0;
animate active-t {
    duration: 350ms;
    easing: cubic-bezier(0.34, 1.56, 0.64, 1);  // 弹回式 overshoot
}
// 用 active-t 驱动 size / scale / border-width 等
border-width: 1px + active-t * 1px;
```

---

## 8. 当前 UI 数据绑定（Rust 端已暴露给你的）

这些 properties / callbacks 直接在 `main.slint` 顶部已经声明，你不需要再加，可以放心引用：

### 主页数据（首页相关）
```slint
rooms: [Room]                  // 房间列表
current-room-id: string        // 当前选中房间
current-room-name: string      // 当前房间名
current-devices: [DeviceData]  // 当前房间的设备
favorites: [FavoriteData]      // 收藏的设备
scenes: [SceneData]            // 场景
family: [FamilyMemberData]     // 家庭成员
now-playing: MusicData         // 当前播放
ec-has-data: bool              // 是否有 EC200U 数据
ec-metrics: [EcMetric]         // EC200U 指标数组
```

### Tab 切换 / Dialog 开关
```slint
active-tab: string             // "home" / "energy" / "security" / "settings" / ...
show-wifi-dialog: bool
show-bt-dialog: bool
show-device-dialog: bool
show-osk: bool                 // 屏上键盘
show-lock-screen: bool
// 等等，主要的 dialog 都有对应 bool
```

### 回调（用户操作 → Rust）
```slint
device-toggled(string)          // 设备开关
scene-activated(string)         // 激活场景
room-selected(string)           // 切换房间
wifi-radio-toggled(bool)
bt-power-toggled(bool)
// 等等
```

**核心规则**：你**不能新增** in/out property 或 callback —— 那需要 Rust 端配合。但所有现有的都可以自由使用 / 重新组织。

---

## 9. 改完之后的提交流程

1. 改 `smart-home-slint/ui/...` 下的 `.slint` 文件
2. **同步**到 `new/ui/...`（保持两份完全一致）
   ```bash
   cp smart-home-slint/ui/components/foo.slint new/ui/components/foo.slint
   ```
3. git commit，commit message 要说清"改了什么观感 / 性能影响预期"
4. push 到 main 或开 PR

**不需要你**：编译 Rust、推到板子、跑 FPS 测试 —— 这些由部署 AI 接手。

---

## 10. 常见任务速查

| 我想做这个 | 改哪个文件 |
|---|---|
| 改主色 / 暗黑模式 | `ui/theme.slint` 改 Theme.accent / bg / text1-4 |
| 改动画感觉（更慢/更快） | `ui/theme.slint` 改 motion-fast/mid/slow |
| 改卡片圆角 | `ui/theme.slint` 改 r-sm/md/lg/xl |
| 设备卡片样式 | `ui/components/device-card.slint` |
| 首页布局（顶部 hero / favorites / device grid 顺序） | `ui/main.slint` 搜 `active-tab == "home"` |
| 加一个新的 button 风格 | 复制 `glass-card.slint` 改 |
| 改底部 nav 高度 / 风格 | `ui/components/bottom-nav-bar.slint` |
| 添加进入页面的过渡 | tab 块里改 `animate mount-t {}` |
| Dialog 弹出动画 | dialog 文件里改 `animate mount-t {}` |
| WiFi 列表行外观 | `ui/components/wifi-dialog.slint` 的 `WifiRow` |
| 蓝牙列表行外观 | `ui/components/bluetooth-dialog.slint` 的 `BtRow` |

---

## 11. 测试你的改动（不上板子）

最好用 **Slint VS Code 扩展**（Live Preview）：

```bash
# 安装 (Windows / macOS / Linux 都行)
code --install-extension Slint.slint
```

然后在 VS Code 打开任何 `.slint` 文件，命令面板 `Slint: Open Preview` 即可。改文件 → Ctrl+S → 预览立刻刷新。

预览里使用的是真实 Slint 渲染器（Skia 或 software 取决于平台），观感跟板子上 90% 一致——除了字体（板子用 Material Icons，预览也用，没问题）和 800×1280 分辨率（预览窗口可调）。

---

## 12. 如果不确定该做什么

- 数据/Rust 相关的问题 → 留个 `// TODO: ask backend AI to add property X` 注释，**别自己加**
- 性能相关 → 默认遵循"不用 animation-tick / 不在动画组件上 cache" 两条
- 视觉风格 → Theme tokens 选最近的；别引入新色值除非必要
- 不确定能不能编译 → 在 VS Code Live Preview 先验证

---

## 13. 当前已知"还想做但没做"的动画

留给后续 AI 选做：

1. **场景激活 ripple** — 点击 scene-tile 时从中心扩散的涟漪（Material Design 那种）
2. **数字平滑插值** — 温度/湿度数字变化不要跳，用 1-2 秒线性 tween
3. **滚动 bounce overscroll** — Flickable 滚到底/顶时回弹
4. **底部 nav slide pill** — 当前选中的 tab 用一个 sliding pill 而非纯背景色变化
5. **音乐卡封面播放时呼吸** — 注意：这个**不能**用 `animation-tick()`，要用周期性 Slint Timer 触发离散值切换

---

## 14. 提问 / 反馈通道

如果改完发现：
- 板子上行为跟 VS Code 预览不一样 → 部署 AI 处理
- 想要新的数据绑定（让 Rust 暴露新属性） → 部署 AI 处理
- 想要更强的渲染特效（比如真正的 blur） → 部署 AI 评估 Skia 能否支持

**你只需要专心做：好看 + 流畅。**

---

## 附录 A：典型完整 component 示例

```slint
import { Theme } from "../theme.slint";

export component MyShinyCard inherits Rectangle {
    in property <string> title;
    in property <bool> is-active: false;
    in property <duration> appear-delay: 0ms;
    callback tapped();

    // 入场 + 按下 复合 y / opacity
    property <float> appear-t: 0;
    init => { appear-t = 1.0; }
    animate appear-t {
        duration: 280ms;
        delay: appear-delay;
        easing: Theme.standard-ease;
    }

    min-width: 160px;
    min-height: 100px;
    border-radius: Theme.r-md;
    background: is-active ? Theme.accent.with-alpha(0.15) : Theme.glass-card;
    border-width: 1px;
    border-color: is-active ? Theme.accent.with-alpha(0.4) : Theme.glass-stroke;
    animate background, border-color {
        duration: Theme.motion-mid;
        easing: Theme.standard-ease;
    }

    VerticalLayout {
        padding: 16px;
        spacing: 8px;
        Text {
            text: title;
            font-size: Theme.text-lg;
            font-weight: 600;
            color: Theme.text1;
        }
    }

    ta := TouchArea {
        clicked => { root.tapped(); }
    }

    // 入场上滑 + 按下下沉复合
    y: (ta.pressed ? 4px : 0px) + (1.0 - appear-t) * 4px;
    opacity: appear-t * (ta.pressed ? 0.88 : 1.0);
    animate y {
        duration: Theme.press-duration;
        easing: cubic-bezier(0.34, 1.56, 0.64, 1);
    }
}
```

这是当前 UI 用的标准 idiom。复制 / 改造它就行。

---

**祝顺利。改完记得同步 `new/`。**
