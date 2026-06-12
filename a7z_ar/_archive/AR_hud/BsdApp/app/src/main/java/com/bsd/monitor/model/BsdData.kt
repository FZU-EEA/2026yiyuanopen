package com.bsd.monitor.model

data class BsdTarget(
    val range: Int,
    val angle: Int,
    val velocity: Int,
    val id: Int
) {
    val zone: Zone
        get() = when {
            angle < -13 -> Zone.LEFT
            angle > 13  -> Zone.RIGHT
            else        -> Zone.CENTER
        }

    /** 0 = safe, 1 = caution, 2 = warning */
    val threat: Int
        get() = when {
            range < 8  -> 2
            range < 20 -> 1
            else       -> 0
        }

    val speedKmh: Float
        get() = velocity * 3.6f
}

enum class Zone { LEFT, CENTER, RIGHT }

data class BsdState(
    val targets: List<BsdTarget> = emptyList(),
    val frameCount: Int = 0
)
