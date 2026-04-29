# MQTT 设备协议集合

> 收录 smart-home 后端支持的所有 MQTT 设备协议规范，供固件开发和设备接入参考。

---

## 目录

| 协议 | 设备类型 | 说明 |
|------|---------|------|
| [ws2812-5strip](./ws2812-5strip/SPEC.md) | WS2812 RGB 灯条 | 5 根独立灯条，支持单条/联合/分段点亮 |

---

## 协议编写规范

新增协议文件时请遵循：

```
mqtt-protocols/
├── README.md                    ← 本文件（协议索引）
├── <protocol-name>/
│   ├── SPEC.md                  ← 协议规范（必须）
│   └── EXAMPLE.md               ← 可选：固件示例 / 调试日志
```

### SPEC.md 必须包含

- [x] Topic 命名结构
- [x] Command payload 完整字段定义
- [x] State payload 完整字段定义
- [x] devices.yaml 接入示例
- [x] mosquitto 调试命令

### 新增协议步骤

1. 在 `mqtt-protocols/` 下创建子目录
2. 编写 `SPEC.md`
3. 创建 PR，标题格式：`feat(mqtt): add <protocol-name> protocol`