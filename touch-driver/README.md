# touch-driver — GT911 用户空间触摸方案（QSM368ZP）

GT911 内核驱动在本板上 IRQ 不触发（INT 引脚极性不匹配），改用用户空间轮询：

```
gt911-fast.c (500Hz I2C 轮询) → FIFO → gt911-poll.py (uinput 注入) → 上层 UI
```

| 文件 | 作用 |
|------|------|
| `gt911-fast.c` / `gt911-fast` | C 高速轮询器，aarch64：`gcc -O2 -o gt911-fast gt911-fast.c` |
| `gt911-poll.py` | 读 FIFO，经 `/dev/uinput` 注入触摸事件 |
| `gt911-touch.service` | systemd 单元（`systemctl enable gt911-touch`） |

## 状态：仅旧 UI 栈需要

本方案服务于 pygame（`smart-home-ui/`，已弃用）时代。现行 Slint UI
（`smart-home-slint/`）经 linuxkms 后端**直接读输入设备**，与本服务冲突——
`smart-home.service` 已声明 `Conflicts=gt911-touch.service`。
跑 Slint UI 时请勿启用本服务。
