# new — 集成冲刺期间的临时工作副本（已冻结）

> **这不是正式项目。** 2026-05-28 前后从 `smart-home-slint/` 派生的 scratch 副本，
> 用于 "AR HMD ↔ qsm368 网关" 集成冲刺的 phase 0/A/B/C 实验
> （见 `a7z_ar/docs/CHANGELOG-2026-05-31.md`），此后未再维护。

与正式代码的关系：

- 网关本机 UI 的正式代码：[`smart-home-slint/`](../smart-home-slint/)
- A7Z 客户端的正式代码：[`a7z_ar/smart_home_slint_a7z/`](../a7z_ar/smart_home_slint_a7z/)
  （在本副本的基础上继续演进，新增 `gesture_source.rs`、`v2_nav.rs` 等）

本副本的 `DEFAULT_BACKEND` 已切到 `http://127.0.0.1:8765`（Phase 8 本机后端模型），
src 中无 AR 专属代码——内容本质仍是网关 UI，故未并入 `a7z_ar/`。
确认无须回溯后可整目录删除。
