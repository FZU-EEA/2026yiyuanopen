//! 径向环：6 段固定模型 + 焦点旋转。纯逻辑，无 Slint 依赖，可单测。

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RingSegment {
    pub label: String,   // 完整词：灯光/场景/空调/窗帘/门锁/影音
    pub value: String,   // 当前值文本，如 "80%"
    pub on: bool,
}

#[derive(Debug, Clone)]
pub struct RingState {
    pub segments: Vec<RingSegment>,
    pub focused: usize,
}

impl RingState {
    /// 默认 6 段（spec §6）。带样例值，使中心核可见非空。
    pub fn default_home() -> Self {
        let entries = [
            ("灯光", "80%"),
            ("场景", "回家"),
            ("空调", "24°"),
            ("窗帘", "50%"),
            ("门锁", "已锁"),
            ("影音", "♪"),
        ];
        RingState {
            segments: entries.iter().map(|(n, v)| RingSegment {
                label: n.to_string(), value: v.to_string(), on: false,
            }).collect(),
            focused: 0,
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
}
