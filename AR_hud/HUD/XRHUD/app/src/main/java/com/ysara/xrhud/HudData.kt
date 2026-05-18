package com.ysara.xrhud

/**
 * XR HUD 显示数据模型
 * 所有导航和状态数据通过蓝牙从ESP32接收
 */
data class HudData(
    var heartRate: Int = 0,                    // 当前心率 (bpm)
    var speed: Int = 0,                        // 当前速度 (km/h)
    var destination: String = "--",            // 目的地名称
    var remainingTime: String = "--:--",       // 剩余时间
    var remainingDistance: String = "--",       // 剩余距离
    var currentLocation: String = "--",        // 当前位置
    var nextTurnDirection: TurnDirection = TurnDirection.NONE,  // 下一个转向方向
    var nextTurnDistance: String = "--",        // 距下一个转向的距离
    var leftSignal: Boolean = false,           // 左转向灯
    var rightSignal: Boolean = false           // 右转向灯
)

enum class TurnDirection {
    NONE,
    LEFT,
    RIGHT,
    STRAIGHT,
    U_TURN,
    SLIGHT_LEFT,
    SLIGHT_RIGHT
}
