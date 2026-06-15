//! 径向环：6 段固定模型 + 焦点旋转 + 二级连续值表盘（Adjust）。
//! 纯逻辑，无 Slint 依赖，可单测。
//!
//! M3a：在 M1+M2 的单层环上加一个**层级**（Ring → Adjust）。可调段
//! （灯光/空调/窗帘）Select 进入 Adjust：Left/Right 步进调值（clamp
//! min..max），Select 提交写回 value 文本，Back 取消不改。

/// 环上单段。M3a 加可调性元数据（adjustable/unit/min/max/step）。
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RingSegment {
    pub label: String,   // 完整词：灯光/场景/空调/窗帘/门锁/影音
    pub value: String,   // 当前值文本，如 "80%"
    pub on: bool,
    /// 是否可进入连续值表盘（灯光/空调/窗帘 = true；场景/门锁/影音 = false）。
    pub adjustable: bool,
    /// 单位后缀，写回 value 时拼接（"%"/"°"）。不可调段为空串。
    pub unit: String,
    pub min: i32,
    pub max: i32,
    pub step: i32,
}

impl RingSegment {
    /// 便捷构造一个不可调段（场景/门锁/影音）。
    fn fixed(label: &str, value: &str) -> Self {
        RingSegment {
            label: label.to_string(),
            value: value.to_string(),
            on: false,
            adjustable: false,
            unit: String::new(),
            min: 0,
            max: 0,
            step: 0,
        }
    }
    /// 便捷构造一个可调段（灯光/空调/窗帘）。
    fn dial(label: &str, value: &str, unit: &str, min: i32, max: i32, step: i32) -> Self {
        RingSegment {
            label: label.to_string(),
            value: value.to_string(),
            on: false,
            adjustable: true,
            unit: unit.to_string(),
            min,
            max,
            step,
        }
    }
}

/// 钻取栈的层级（M3a 只有两层；M3b/c 再加 SubRing/Detail）。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RingLevel {
    Ring,
    Adjust,
}

impl RingLevel {
    /// 推给 Slint 的整型编码：0 = Ring，1 = Adjust。
    pub fn as_i32(self) -> i32 {
        match self {
            RingLevel::Ring => 0,
            RingLevel::Adjust => 1,
        }
    }
}

#[derive(Debug, Clone)]
pub struct RingState {
    pub segments: Vec<RingSegment>,
    pub focused: usize,
    /// 当前钻取层级。
    pub level: RingLevel,
    /// Adjust 层级下正在编辑的数值（提交后写回 focused 段 value）。
    pub adjust_value: i32,
}

/// 解析 value 文本前导整数（"80%"→80，"24°"→24，"已锁"→0）。
fn parse_leading_int(s: &str) -> i32 {
    let mut out = String::new();
    for (i, c) in s.char_indices() {
        if c.is_ascii_digit() {
            out.push(c);
        } else if c == '-' && i == 0 {
            out.push(c);
        } else {
            break;
        }
    }
    out.parse().unwrap_or(0)
}

impl RingState {
    /// 默认 6 段（spec §6）。带样例值，使中心核可见非空。
    /// M3a：标注可调性 —— 灯光/空调/窗帘可调，场景/门锁/影音不可调。
    pub fn default_home() -> Self {
        let segments = vec![
            RingSegment::dial("灯光", "80%", "%", 0, 100, 5),
            RingSegment::fixed("场景", "回家"),
            RingSegment::dial("空调", "24°", "°", 16, 30, 1),
            RingSegment::dial("窗帘", "50%", "%", 0, 100, 10),
            RingSegment::fixed("门锁", "已锁"),
            RingSegment::fixed("影音", "♪"),
        ];
        RingState {
            segments,
            focused: 0,
            level: RingLevel::Ring,
            adjust_value: 0,
        }
    }
    /// 顺时针下一段（环绕）。
    pub fn rotate_next(&mut self) {
        if self.segments.is_empty() { return; }
        self.focused = (self.focused + 1) % self.segments.len();
    }
    /// 逆时针上一段（环绕）。
    pub fn rotate_prev(&mut self) {
        if self.segments.is_empty() { return; }
        self.focused = (self.focused + self.segments.len() - 1) % self.segments.len();
    }
    pub fn focused_segment(&self) -> Option<&RingSegment> {
        self.segments.get(self.focused)
    }

    /// focused 段的步进（不可调段回退 1，避免除零/死循环）。
    pub fn focused_step(&self) -> i32 {
        self.focused_segment().map(|s| s.step.max(1)).unwrap_or(1)
    }

    /// focused 段单位（"%"/"°"，不可调段空串）。
    pub fn focused_unit(&self) -> &str {
        self.focused_segment().map(|s| s.unit.as_str()).unwrap_or("")
    }

    /// Adjust 进度分数 (0..1) = (value-min)/(max-min)。供 Slint 画弧长。
    /// 非可调或区间退化时返回 0。
    pub fn adjust_fraction(&self) -> f32 {
        if let Some(seg) = self.focused_segment() {
            if seg.max > seg.min {
                return ((self.adjust_value - seg.min) as f32
                    / (seg.max - seg.min) as f32)
                    .clamp(0.0, 1.0);
            }
        }
        0.0
    }

    /// 进入连续值表盘：仅当 focused 段可调时生效。解析当前 value 数字、
    /// clamp 进区间、置 level=Adjust。返回是否成功进入。
    pub fn enter_adjust(&mut self) -> bool {
        if let Some(seg) = self.segments.get(self.focused) {
            if seg.adjustable {
                let v = parse_leading_int(&seg.value).clamp(seg.min, seg.max);
                self.adjust_value = v;
                self.level = RingLevel::Adjust;
                return true;
            }
        }
        false
    }

    /// 步进调值（clamp 到 focused 段 min..max）。仅 Adjust 层级有效。
    pub fn adjust_step(&mut self, delta: i32) {
        if self.level != RingLevel::Adjust { return; }
        if let Some(seg) = self.segments.get(self.focused) {
            self.adjust_value = (self.adjust_value + delta).clamp(seg.min, seg.max);
        }
    }

    /// 提交：把 adjust_value + unit 写回 focused 段的 value 文本，回 Ring。
    pub fn commit_adjust(&mut self) {
        if self.level != RingLevel::Adjust { return; }
        let v = self.adjust_value;
        if let Some(seg) = self.segments.get_mut(self.focused) {
            seg.value = format!("{}{}", v, seg.unit);
        }
        self.level = RingLevel::Ring;
    }

    /// 取消：回 Ring，不改 value。
    pub fn cancel_adjust(&mut self) {
        self.level = RingLevel::Ring;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_has_six_full_word_segments() {
        let r = RingState::default_home();
        assert_eq!(r.segments.len(), 6);
        assert_eq!(r.segments[0].label, "灯光");
        assert_eq!(r.segments[0].value, "80%"); // 中心核样例值
        assert_eq!(r.focused, 0);
        assert_eq!(r.level, RingLevel::Ring);
    }

    #[test]
    fn default_adjustability_matches_spec() {
        let r = RingState::default_home();
        // 灯光(可调,%,0..100,5)
        assert!(r.segments[0].adjustable);
        assert_eq!(r.segments[0].unit, "%");
        assert_eq!((r.segments[0].min, r.segments[0].max, r.segments[0].step), (0, 100, 5));
        // 场景 不可调
        assert!(!r.segments[1].adjustable);
        // 空调(可调,°,16..30,1)
        assert!(r.segments[2].adjustable);
        assert_eq!(r.segments[2].unit, "°");
        assert_eq!((r.segments[2].min, r.segments[2].max, r.segments[2].step), (16, 30, 1));
        // 窗帘(可调,%,0..100,10)
        assert!(r.segments[3].adjustable);
        assert_eq!((r.segments[3].min, r.segments[3].max, r.segments[3].step), (0, 100, 10));
        // 门锁 / 影音 不可调
        assert!(!r.segments[4].adjustable);
        assert!(!r.segments[5].adjustable);
    }

    #[test]
    fn left_then_right_returns_to_start() {
        let mut r = RingState::default_home();
        r.rotate_prev(); // Left:  0 → 5
        assert_eq!(r.focused, 5);
        r.rotate_next(); // Right: 5 → 0
        assert_eq!(r.focused, 0);
    }

    #[test]
    fn rotate_next_wraps() {
        let mut r = RingState::default_home();
        for _ in 0..5 { r.rotate_next(); }
        assert_eq!(r.focused, 5);
        r.rotate_next();
        assert_eq!(r.focused, 0); // 环绕
    }

    #[test]
    fn rotate_prev_wraps() {
        let mut r = RingState::default_home();
        r.rotate_prev();
        assert_eq!(r.focused, 5); // 0 → 5 环绕
    }

    // ---- M3a Adjust 逻辑 ----

    #[test]
    fn enter_adjust_only_on_adjustable_segment() {
        let mut r = RingState::default_home();
        // focused 0 = 灯光 (可调) → 进入成功
        assert!(r.enter_adjust());
        assert_eq!(r.level, RingLevel::Adjust);
        assert_eq!(r.adjust_value, 80); // 解析 "80%"

        // 回 Ring，转到 场景 (不可调) → 进入失败，level 不变
        r.cancel_adjust();
        r.rotate_next(); // → 场景 (index 1)
        assert_eq!(r.segments[r.focused].label, "场景");
        assert!(!r.enter_adjust());
        assert_eq!(r.level, RingLevel::Ring);
    }

    #[test]
    fn enter_adjust_parses_temperature_value() {
        let mut r = RingState::default_home();
        r.rotate_next(); r.rotate_next(); // → 空调 (index 2)
        assert_eq!(r.segments[r.focused].label, "空调");
        assert!(r.enter_adjust());
        assert_eq!(r.adjust_value, 24); // 解析 "24°"
    }

    #[test]
    fn step_clamps_to_max() {
        let mut r = RingState::default_home();
        r.enter_adjust(); // 灯光 @ 80, max 100, step 5
        r.adjust_step(5);
        assert_eq!(r.adjust_value, 85);
        r.adjust_step(5);
        assert_eq!(r.adjust_value, 90);
        // 冲到上限并 clamp
        for _ in 0..10 { r.adjust_step(5); }
        assert_eq!(r.adjust_value, 100); // clamp 到 max，不越界
    }

    #[test]
    fn step_clamps_to_min() {
        let mut r = RingState::default_home();
        r.enter_adjust(); // 灯光 @ 80
        for _ in 0..50 { r.adjust_step(-5); }
        assert_eq!(r.adjust_value, 0); // clamp 到 min
    }

    #[test]
    fn step_noop_outside_adjust_level() {
        let mut r = RingState::default_home();
        // 未进入 Adjust，adjust_step 应不动数值
        assert_eq!(r.level, RingLevel::Ring);
        r.adjust_step(5);
        assert_eq!(r.adjust_value, 0);
    }

    #[test]
    fn commit_writes_value_text_back() {
        let mut r = RingState::default_home();
        r.enter_adjust(); // 灯光 @ 80
        r.adjust_step(5); // → 85
        r.commit_adjust();
        assert_eq!(r.level, RingLevel::Ring);
        assert_eq!(r.segments[0].value, "85%"); // 写回带单位
    }

    #[test]
    fn commit_temperature_keeps_degree_unit() {
        let mut r = RingState::default_home();
        r.rotate_next(); r.rotate_next(); // → 空调
        r.enter_adjust(); // @ 24, step 1
        r.adjust_step(1);
        r.adjust_step(1); // → 26
        r.commit_adjust();
        assert_eq!(r.segments[2].value, "26°");
    }

    #[test]
    fn cancel_does_not_change_value() {
        let mut r = RingState::default_home();
        r.enter_adjust(); // 灯光 @ 80
        r.adjust_step(5); // → 85 (in-flight)
        r.cancel_adjust();
        assert_eq!(r.level, RingLevel::Ring);
        assert_eq!(r.segments[0].value, "80%"); // 原值不变
    }

    #[test]
    fn adjust_fraction_tracks_value() {
        let mut r = RingState::default_home();
        r.enter_adjust(); // 灯光 @ 80, range 0..100
        assert!((r.adjust_fraction() - 0.8).abs() < 1e-6);
        r.adjust_step(20); // clamp → 100
        assert!((r.adjust_fraction() - 1.0).abs() < 1e-6);
    }
}
