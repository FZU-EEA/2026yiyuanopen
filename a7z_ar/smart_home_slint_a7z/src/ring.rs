//! 径向环 v4 —— 真·全屋三级控制，接后端实数据。
//!
//! 三级钻取（房间优先）：
//!   Rooms   环=房间；中心核=全屋总览。Select 进入房间。
//!   Devices 环=该房间的真实设备；中心核=房间小结。Select：可调→Adjust，
//!           开关型→直接 toggle 下发。Back 回 Rooms。
//!   Adjust  连续值表盘（灯光%/空调°/窗帘%）。Left/Right 步进，Select 提交→
//!           set_device_value 下发，Back 取消。
//!
//! 纯逻辑、无 Slint/HTTP 依赖（可单测）。main.rs 把 models::State 映射成
//! 这里的 RoomNode/Dev 调 `rebuild`，并执行 `select`/`back`/`commit` 返回的
//! `RingCmd`（真下发到网关）。

/// 钻取层级。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RingLevel {
    Rooms,
    Devices,
    Adjust,
}

impl RingLevel {
    /// 推给 Slint 的 ring_level：0 = 环视图(Rooms/Devices 共用), 1 = Adjust 表盘。
    pub fn ui_level(self) -> i32 {
        match self {
            RingLevel::Rooms | RingLevel::Devices => 0,
            RingLevel::Adjust => 1,
        }
    }
    /// 钻取深度：0 = 房间层, 1 = 设备层(含 Adjust)。驱动中心核显示哪种总览。
    pub fn ui_depth(self) -> i32 {
        match self {
            RingLevel::Rooms => 0,
            RingLevel::Devices | RingLevel::Adjust => 1,
        }
    }
}

/// 一台真实设备（从 models::Device 映射）。
#[derive(Debug, Clone, PartialEq)]
pub struct Dev {
    pub id: String,
    pub name: String,
    pub on: bool,
    /// 当前数值（可调设备：亮度/温度/开度），四舍五入成整数。
    pub value: i32,
    /// 单位后缀 "%"/"°"，开关型为空。
    pub unit: String,
    /// 是否可进入连续值表盘。
    pub adjustable: bool,
    pub min: i32,
    pub max: i32,
    pub step: i32,
    /// 设备类型（图标/分类用）。
    pub kind: String,
}

impl Dev {
    /// 环上/小结显示的值文本。可调→"80%"/"24°"；开关型→开/关或专属标签。
    pub fn display(&self) -> String {
        if self.adjustable {
            format!("{}{}", self.value, self.unit)
        } else {
            match self.kind.as_str() {
                "lock" | "door" => if self.on { "已锁" } else { "已开" }.to_string(),
                // 摄像头 = 隐私开关(取流画面已明确放弃,见 docs/ring-hci-roadmap)。
                "camera" | "cam" => if self.on { "监控中" } else { "已遮蔽" }.to_string(),
                _ => if self.on { "开" } else { "关" }.to_string(),
            }
        }
    }
}

/// 一个房间 + 其设备。
#[derive(Debug, Clone, PartialEq)]
pub struct RoomNode {
    pub id: String,
    pub name: String,
    pub devices: Vec<Dev>,
    /// 房间温度（来自 telemetry），无则 None。
    pub temp: Option<f32>,
}

impl RoomNode {
    pub fn on_count(&self) -> usize {
        self.devices.iter().filter(|d| d.on).count()
    }
    /// 房间小结文本，如 "5 设备 · 3 开 · 26.0°"。
    pub fn summary(&self) -> String {
        let mut s = format!("{} 设备 · {} 开", self.devices.len(), self.on_count());
        if let Some(t) = self.temp {
            s.push_str(&format!(" · {:.1}°", t));
        }
        s
    }
}

/// 全屋总览（中心核 @ Rooms 层）。
#[derive(Debug, Clone, Default, PartialEq)]
pub struct HomeOverview {
    pub total_devices: usize,
    pub total_on: usize,
    pub security: String, // 撤防/在家/离家/睡眠
    pub energy: String,   // "今日 3.2 度"
    pub presence: String, // "在家 3 人"
}

/// `select`/`back`/`commit` 要 main.rs 真执行的命令。
#[derive(Debug, Clone, PartialEq)]
pub enum RingCmd {
    /// 开关一台设备（开关型 Select）。
    Toggle(String),
    /// 设置连续值（Adjust 提交）。
    SetValue(String, i32),
    /// 退出环 → 回到 ambient（Rooms 层 Back）。
    Collapse,
}

#[derive(Debug, Clone)]
pub struct RingState {
    pub level: RingLevel,
    pub rooms: Vec<RoomNode>,
    pub room_focus: usize,
    pub device_focus: usize,
    /// Adjust 层正在编辑的值（提交后写回设备）。
    pub adjust_value: i32,
    /// 进入 Adjust 时的原值 —— dirty 判定 + 取消/中断的恢复文案。
    pub adjust_initial: i32,
    /// 状态行瞬态通知（取消/中断提示）。优先级低于离线警示、高于图例。
    pub notice: Option<Notice>,
    /// Adjust 连续同向步进的加速状态 (方向, 连击数, 最后一步时刻)。
    accel: Option<(i32, u32, std::time::Instant)>,
    pub overview: HomeOverview,
}

/// 状态行瞬态通知，显示到 `until` 为止。
#[derive(Debug, Clone, PartialEq)]
pub struct Notice {
    pub kind: i32,
    pub text: String,
    pub until: std::time::Instant,
}

impl RingState {
    /// 空占位（后端数据到达前）。给一个提示性房间避免空环。
    pub fn default_home() -> Self {
        RingState {
            level: RingLevel::Rooms,
            rooms: vec![RoomNode {
                id: String::new(),
                name: "连接中…".to_string(),
                devices: Vec::new(),
                temp: None,
            }],
            room_focus: 0,
            device_focus: 0,
            adjust_value: 0,
            adjust_initial: 0,
            notice: None,
            accel: None,
            overview: HomeOverview::default(),
        }
    }

    /// 用新后端数据替换房间/总览，**保留焦点与层级**（clamp 到合法范围）。
    /// 后端 push 频繁，重建不应把用户正在看的位置打乱。
    pub fn rebuild(&mut self, rooms: Vec<RoomNode>, overview: HomeOverview) {
        self.rooms = rooms;
        self.overview = overview;
        if self.rooms.is_empty() {
            self.rooms.push(RoomNode {
                id: String::new(),
                name: "无设备".to_string(),
                devices: Vec::new(),
                temp: None,
            });
        }
        // clamp 焦点
        self.room_focus = self.room_focus.min(self.rooms.len() - 1);
        let ndev = self.focused_room_dev_count();
        if ndev == 0 {
            // 焦点房间空了 → 退回房间层。若正在 Adjust 编辑,值随强退丢失,
            // 必须告知(WS push 随时可能触发 rebuild,静默丢值不可接受)。
            if self.adjust_dirty() {
                self.notice = Some(Notice {
                    kind: 1,
                    text: "编辑已中断 · 未保存".to_string(),
                    until: std::time::Instant::now() + std::time::Duration::from_secs(3),
                });
            }
            if self.level != RingLevel::Rooms {
                self.level = RingLevel::Rooms;
            }
            self.device_focus = 0;
        } else {
            self.device_focus = self.device_focus.min(ndev - 1);
        }
    }

    /// 收起环时复位到房间层（下次唤出从全屋开始，而不是停在上次的设备/表盘）。
    pub fn reset(&mut self) {
        self.level = RingLevel::Rooms;
    }

    fn focused_room_dev_count(&self) -> usize {
        self.rooms.get(self.room_focus).map(|r| r.devices.len()).unwrap_or(0)
    }

    pub fn focused_room(&self) -> Option<&RoomNode> {
        self.rooms.get(self.room_focus)
    }
    pub fn focused_dev(&self) -> Option<&Dev> {
        self.rooms.get(self.room_focus).and_then(|r| r.devices.get(self.device_focus))
    }

    /// 当前层环上有几段。
    pub fn count(&self) -> usize {
        match self.level {
            RingLevel::Rooms => self.rooms.len(),
            RingLevel::Devices | RingLevel::Adjust => self.focused_room_dev_count(),
        }
    }

    /// 当前层焦点下标（Rooms→room_focus，Devices→device_focus）。
    pub fn focused(&self) -> usize {
        match self.level {
            RingLevel::Rooms => self.room_focus,
            RingLevel::Devices | RingLevel::Adjust => self.device_focus,
        }
    }

    pub fn rotate_next(&mut self) {
        let n = self.count();
        if n == 0 {
            return;
        }
        match self.level {
            RingLevel::Rooms => self.room_focus = (self.room_focus + 1) % n,
            RingLevel::Devices => self.device_focus = (self.device_focus + 1) % n,
            RingLevel::Adjust => {}
        }
    }
    pub fn rotate_prev(&mut self) {
        let n = self.count();
        if n == 0 {
            return;
        }
        match self.level {
            RingLevel::Rooms => self.room_focus = (self.room_focus + n - 1) % n,
            RingLevel::Devices => self.device_focus = (self.device_focus + n - 1) % n,
            RingLevel::Adjust => {}
        }
    }

    /// Select：钻入/切换/提交。返回需 main.rs 下发的命令（如有）。
    pub fn select(&mut self) -> Option<RingCmd> {
        match self.level {
            RingLevel::Rooms => {
                if self.focused_room_dev_count() > 0 {
                    self.level = RingLevel::Devices;
                    self.device_focus = 0;
                }
                None
            }
            RingLevel::Devices => {
                let (adjustable, value, id, on) = {
                    let d = self.focused_dev()?;
                    (d.adjustable, d.value, d.id.clone(), d.on)
                };
                if adjustable {
                    self.adjust_value = value;
                    self.adjust_initial = value;
                    self.accel = None;
                    self.level = RingLevel::Adjust;
                    None
                } else {
                    // 开关型：本地乐观翻转 + 下发 toggle。
                    if let Some(d) = self.rooms.get_mut(self.room_focus).and_then(|r| r.devices.get_mut(self.device_focus)) {
                        d.on = !on;
                    }
                    Some(RingCmd::Toggle(id))
                }
            }
            RingLevel::Adjust => {
                let v = self.adjust_value;
                let id = self.focused_dev().map(|d| d.id.clone());
                if let Some(d) = self.rooms.get_mut(self.room_focus).and_then(|r| r.devices.get_mut(self.device_focus)) {
                    d.value = v;
                    d.on = v > 0 || d.kind == "ac" || d.kind == "aircon";
                }
                self.level = RingLevel::Devices;
                id.map(|id| RingCmd::SetValue(id, v))
            }
        }
    }

    /// Back：退栈。Rooms 层 → Collapse（回 ambient）。
    pub fn back(&mut self) -> Option<RingCmd> {
        match self.level {
            RingLevel::Rooms => Some(RingCmd::Collapse),
            RingLevel::Devices => {
                self.level = RingLevel::Rooms;
                None
            }
            RingLevel::Adjust => {
                // 取消，不写回。改过值时明确告知恢复到多少——静默丢值
                // 会被误读为"保存了"。
                if self.adjust_dirty() {
                    self.notice = Some(Notice {
                        kind: 2,
                        text: format!("已取消 · 恢复 {}{}", self.adjust_initial, self.focused_unit()),
                        until: std::time::Instant::now() + std::time::Duration::from_millis(1500),
                    });
                }
                self.level = RingLevel::Devices;
                None
            }
        }
    }

    /// Adjust 层的编辑值是否偏离进入时的原值。
    pub fn adjust_dirty(&self) -> bool {
        self.level == RingLevel::Adjust && self.adjust_value != self.adjust_initial
    }

    /// focused 设备步进（仅 Adjust 层）。连续同向步进非线性加速:
    /// 1-3 步 ×1、4-7 步 ×2、8+ 步 ×4 —— 0→100% 从 20 格腕扭(≈230°,
    /// 超出前臂旋转 ROM)压到 ~7 格(≈75° 舒适区)。反向或停顿 >500ms 复位。
    pub fn adjust_step(&mut self, dir: i32) {
        if self.level != RingLevel::Adjust {
            return;
        }
        let now = std::time::Instant::now();
        let dir_s = dir.signum();
        let streak = match self.accel {
            Some((d, n, t)) if d == dir_s && now.duration_since(t).as_millis() <= 500 => n + 1,
            _ => 1,
        };
        self.accel = Some((dir_s, streak, now));
        let mult = if streak >= 8 { 4 } else if streak >= 4 { 2 } else { 1 };
        if let Some(d) = self.focused_dev() {
            let step = d.step.max(1) * mult * dir_s;
            self.adjust_value = (self.adjust_value + step).clamp(d.min, d.max);
        }
    }

    /// focused 设备的步进绝对值（main.rs 不需要，但保留对称）。
    pub fn focused_step(&self) -> i32 {
        self.focused_dev().map(|d| d.step.max(1)).unwrap_or(1)
    }
    pub fn focused_unit(&self) -> &str {
        self.focused_dev().map(|d| d.unit.as_str()).unwrap_or("")
    }
    /// Adjust 进度 0..1（驱动表盘弧长）。
    pub fn adjust_fraction(&self) -> f32 {
        if let Some(d) = self.focused_dev() {
            if d.max > d.min {
                return ((self.adjust_value - d.min) as f32 / (d.max - d.min) as f32).clamp(0.0, 1.0);
            }
        }
        0.0
    }

    /// 当前层环段的 (label, value, on)，供 push_to_ui 构造 RingSegmentData。
    pub fn ui_segments(&self) -> Vec<(String, String, bool)> {
        match self.level {
            RingLevel::Rooms => self
                .rooms
                .iter()
                .map(|r| (r.name.clone(), format!("{}开", r.on_count()), r.on_count() > 0))
                .collect(),
            RingLevel::Devices | RingLevel::Adjust => self
                .focused_room()
                .map(|r| r.devices.iter().map(|d| (d.name.clone(), d.display(), d.on)).collect())
                .unwrap_or_default(),
        }
    }

    /// 中心核标题（面包屑）：Rooms→"全屋"，Devices/Adjust→房间名。
    pub fn center_title(&self) -> String {
        match self.level {
            RingLevel::Rooms => "全屋".to_string(),
            _ => self.focused_room().map(|r| r.name.clone()).unwrap_or_default(),
        }
    }

    /// 中心核两行小结。
    pub fn center_line1(&self) -> String {
        match self.level {
            RingLevel::Rooms => format!("{}/{} 开", self.overview.total_on, self.overview.total_devices),
            _ => self.focused_room().map(|r| r.summary()).unwrap_or_default(),
        }
    }
    pub fn center_line2(&self) -> String {
        match self.level {
            RingLevel::Rooms => {
                let mut s = self.overview.security.clone();
                if !self.overview.presence.is_empty() {
                    if !s.is_empty() {
                        s.push_str(" · ");
                    }
                    s.push_str(&self.overview.presence);
                }
                if !self.overview.energy.is_empty() {
                    if !s.is_empty() {
                        s.push_str(" · ");
                    }
                    s.push_str(&self.overview.energy);
                }
                s
            }
            _ => self.focused_dev().map(|d| format!("{} · {}", d.name, d.display())).unwrap_or_default(),
        }
    }
}

/// 环底部状态行。0 隐藏 / 1 警示(琥珀) / 2 提示(cyan dim)。
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RingStatus {
    pub kind: i32,
    pub text: String,
}

/// 离线/未保存 状态行。`online` = 网关后端是否可达(来自 ui.get_gateway_online());
/// `level` = 当前环层级。四态见 spec §3。纯逻辑、无 Slint 依赖,可单测。
pub fn ring_status(online: bool, level: RingLevel) -> RingStatus {
    match (online, level) {
        // 离线:命令到不了真设备 / 提交不会被网关确认。
        (false, RingLevel::Adjust) => RingStatus { kind: 1, text: "未保存 · ⚠ 离线不会确认".into() },
        (false, _) => RingStatus { kind: 1, text: "⚠ 网关离线 · 命令未确认".into() },
        // 在线:Adjust 表盘提示"尚未提交";其余层无状态行。话术必须用手势
        // 名而不是键盘键名——"Enter"是 uinput 实现细节,手套用户没有 Enter。
        (true, RingLevel::Adjust) => RingStatus { kind: 2, text: "未保存 · 捏=保存 · 拳=取消".into() },
        (true, _) => RingStatus { kind: 0, text: String::new() },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dev(id: &str, name: &str, on: bool, value: i32, unit: &str, adjustable: bool, kind: &str) -> Dev {
        let (min, max, step) = if unit == "%" { (0, 100, 5) } else if unit == "°" { (16, 30, 1) } else { (0, 0, 0) };
        Dev { id: id.into(), name: name.into(), on, value, unit: unit.into(), adjustable, min, max, step, kind: kind.into() }
    }

    fn sample() -> RingState {
        let mut r = RingState::default_home();
        r.rebuild(
            vec![
                RoomNode {
                    id: "living".into(),
                    name: "客厅".into(),
                    temp: Some(26.0),
                    devices: vec![
                        dev("l1", "吊灯", true, 80, "%", true, "light"),
                        dev("ac1", "空调", true, 24, "°", true, "ac"),
                        dev("lock1", "门锁", true, 0, "", false, "lock"),
                    ],
                },
                RoomNode { id: "bed".into(), name: "主卧".into(), temp: Some(24.0), devices: vec![dev("l2", "床头灯", false, 0, "%", true, "light")] },
            ],
            HomeOverview { total_devices: 4, total_on: 3, security: "撤防".into(), energy: "今日 3.2 度".into(), presence: "在家 3 人".into() },
        );
        r
    }

    #[test]
    fn starts_at_rooms_with_overview() {
        let r = sample();
        assert_eq!(r.level, RingLevel::Rooms);
        assert_eq!(r.count(), 2); // 两个房间
        assert_eq!(r.center_title(), "全屋");
        assert_eq!(r.center_line1(), "3/4 开");
    }

    #[test]
    fn rooms_rotate_and_drill_into_devices() {
        let mut r = sample();
        assert_eq!(r.focused_room().unwrap().name, "客厅");
        assert_eq!(r.select(), None); // 进客厅
        assert_eq!(r.level, RingLevel::Devices);
        assert_eq!(r.count(), 3); // 客厅 3 设备
        assert_eq!(r.center_title(), "客厅");
        assert_eq!(r.ui_segments()[0].0, "吊灯");
    }

    #[test]
    fn adjustable_device_enters_dial_and_commits() {
        let mut r = sample();
        r.select(); // → Devices (客厅), focus 吊灯(adjustable %)
        assert_eq!(r.focused_dev().unwrap().name, "吊灯");
        assert_eq!(r.select(), None); // 进 Adjust
        assert_eq!(r.level, RingLevel::Adjust);
        assert_eq!(r.adjust_value, 80);
        r.adjust_step(1); // +5 → 85
        assert_eq!(r.adjust_value, 85);
        // 提交 → 下发 SetValue + 写回本地 + 回 Devices
        assert_eq!(r.select(), Some(RingCmd::SetValue("l1".into(), 85)));
        assert_eq!(r.level, RingLevel::Devices);
        assert_eq!(r.focused_dev().unwrap().value, 85);
    }

    #[test]
    fn onoff_device_toggles_and_emits_cmd() {
        let mut r = sample();
        r.select(); // → Devices 客厅
        r.rotate_next(); r.rotate_next(); // → 门锁(index2, 不可调)
        assert_eq!(r.focused_dev().unwrap().name, "门锁");
        assert!(r.focused_dev().unwrap().on);
        let cmd = r.select();
        assert_eq!(cmd, Some(RingCmd::Toggle("lock1".into())));
        assert!(!r.focused_dev().unwrap().on); // 乐观翻转
    }

    #[test]
    fn back_pops_levels_then_collapses() {
        let mut r = sample();
        r.select(); // Rooms→Devices
        assert_eq!(r.back(), None);
        assert_eq!(r.level, RingLevel::Rooms);
        assert_eq!(r.back(), Some(RingCmd::Collapse)); // Rooms 层 Back → 退环
    }

    #[test]
    fn adjust_back_cancels_without_writeback() {
        let mut r = sample();
        r.select(); // Devices
        r.select(); // Adjust 吊灯@80
        r.adjust_step(1); // 85 in-flight
        assert_eq!(r.back(), None); // 取消
        assert_eq!(r.level, RingLevel::Devices);
        assert_eq!(r.focused_dev().unwrap().value, 80); // 未写回
    }

    #[test]
    fn rebuild_preserves_focus_and_clamps() {
        let mut r = sample();
        r.select(); // Devices, focus 0
        r.rotate_next(); // device_focus 1 (空调)
        // 重建：客厅只剩 1 设备 → device_focus clamp 到 0
        r.rebuild(
            vec![RoomNode { id: "living".into(), name: "客厅".into(), temp: Some(25.0), devices: vec![dev("l1", "吊灯", true, 80, "%", true, "light")] }],
            HomeOverview::default(),
        );
        assert_eq!(r.device_focus, 0);
        assert_eq!(r.room_focus, 0);
    }

    #[test]
    fn adjust_step_clamps_range() {
        let mut r = sample();
        r.select(); r.select(); // Adjust 吊灯 @80 (0..100 step5)
        for _ in 0..10 { r.adjust_step(1); }
        assert_eq!(r.adjust_value, 100);
        for _ in 0..40 { r.adjust_step(-1); }
        assert_eq!(r.adjust_value, 0);
    }

    #[test]
    fn ring_status_offline_rooms_warns() {
        let s = ring_status(false, RingLevel::Rooms);
        assert_eq!(s.kind, 1);
        assert!(s.text.contains("网关离线"));
    }

    #[test]
    fn ring_status_offline_adjust_warns_unsaved() {
        let s = ring_status(false, RingLevel::Adjust);
        assert_eq!(s.kind, 1);
        assert!(s.text.contains("未保存"));
        assert!(s.text.contains("离线"));
    }

    #[test]
    fn ring_status_online_adjust_hints_save() {
        let s = ring_status(true, RingLevel::Adjust);
        assert_eq!(s.kind, 2);
        // 话术用手势名(捏/拳),不泄漏 uinput 键盘键名。
        assert!(s.text.contains("捏"));
        assert!(!s.text.contains("Enter"));
    }

    #[test]
    fn adjust_accel_speeds_up_and_resets_on_reverse() {
        let mut r = sample();
        r.select(); // 客厅 → Devices
        r.select(); // 吊灯 80% → Adjust
        assert_eq!(r.adjust_value, 80);
        // 前 3 步 ×1 (step=5):80 → 65
        for _ in 0..3 { r.adjust_step(-1); }
        assert_eq!(r.adjust_value, 65);
        // 第 4-7 步 ×2:65 - 4*10 = 25
        for _ in 0..4 { r.adjust_step(-1); }
        assert_eq!(r.adjust_value, 25);
        // 反向立即回到 ×1:25 + 5 = 30
        r.adjust_step(1);
        assert_eq!(r.adjust_value, 30);
    }

    #[test]
    fn adjust_cancel_sets_restore_notice() {
        let mut r = sample();
        r.select();
        r.select(); // Adjust @80
        r.adjust_step(-1); // dirty
        assert!(r.adjust_dirty());
        r.back(); // cancel
        let n = r.notice.as_ref().expect("cancel notice");
        assert_eq!(n.kind, 2);
        assert!(n.text.contains("恢复 80"));
        assert_eq!(r.level, RingLevel::Devices);
    }

    #[test]
    fn camera_displays_privacy_labels() {
        let cam_on = dev("c1", "门口摄像头", true, 0, "", false, "camera");
        let cam_off = dev("c2", "客厅摄像头", false, 0, "", false, "camera");
        assert_eq!(cam_on.display(), "监控中");
        assert_eq!(cam_off.display(), "已遮蔽");
    }

    #[test]
    fn ring_status_online_devices_hidden() {
        let s = ring_status(true, RingLevel::Devices);
        assert_eq!(s.kind, 0);
        assert!(s.text.is_empty());
    }
}
