package com.yiyuan.smarthome

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.yiyuan.smarthome.data.*
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlin.math.cos
import kotlin.math.sin

data class UiState(
    val connected: Boolean = false,
    val demoMode: Boolean = false,
    val statusLine: String = "未连接",
    val rooms: List<Room> = emptyList(),
    val scenes: List<Scene> = emptyList(),
    val telemetry: Map<String, RoomTelemetry> = emptyMap(),
    val securityMode: String = "disarm",
    val family: List<FamilyMember> = emptyList(),
    val ec200u: Ec200uMetrics? = null,
    val ec200uHasData: Boolean = false,
    val asr: String = "",
    val radar: RadarState = RadarState(),
    val powerHistory: List<Double> = emptyList(),   // 总功率滚动(给曲线)
    val heartHistory: List<Double> = emptyList(),    // 心率滚动
)

private const val HIST = 60

class AppViewModel(app: Application) : AndroidViewModel(app) {

    val client = SmartHomeClient()
    private val radarClient = RadarBleClient(app)

    private val _ui = MutableStateFlow(UiState())
    val ui: StateFlow<UiState> = _ui.asStateFlow()

    private var wsJob: Job? = null
    private var radarJob: Job? = null
    private var demoJob: Job? = null

    init { connect() }

    fun setServer(host: String, port: Int, token: String) {
        client.host = host.trim(); client.port = port; client.token = token.trim()
        connect()
    }

    // ---------------- 演示模式 ----------------
    fun toggleDemo() {
        if (_ui.value.demoMode) { _ui.update { UiState() }; connect(); return }
        wsJob?.cancel(); radarJob?.cancel()
        _ui.value = DemoData.state().copy(demoMode = true)
        demoJob?.cancel()
        demoJob = viewModelScope.launch {                 // 让雷达目标动起来 + 曲线滚动
            var t = 0.0
            while (true) {
                t += 0.15
                _ui.update { s ->
                    val tg = listOf(
                        RadarTarget((3 + 1.5f * sin(t)).toFloat(), (15 * cos(t * 0.7)).toFloat(), sin(t).toFloat(), 1),
                        RadarTarget((6 + 2f * cos(t * 0.5)).toFloat(), (-20 * sin(t * 0.4)).toFloat(), (-cos(t)).toFloat(), 2),
                        RadarTarget(9f, (5 * sin(t * 0.9)).toFloat(), 0f, 3),
                    )
                    s.copy(
                        radar = s.radar.copy(targets = tg, connected = true, status = "演示"),
                        powerHistory = (s.powerHistory + (900 + 350 * sin(t))).takeLast(HIST),
                        heartHistory = (s.heartHistory + (74 + 6 * sin(t * 0.8))).takeLast(HIST),
                    )
                }
                delay(150)
            }
        }
    }

    fun connect() {
        if (_ui.value.demoMode) return
        wsJob?.cancel()
        wsJob = viewModelScope.launch {
            while (true) {
                _ui.update { it.copy(statusLine = "连接 ${client.host}:${client.port} …") }
                try { client.connect().collect { applyEvent(it) } } catch (_: Throwable) {}
                _ui.update { it.copy(connected = false, statusLine = "断开,5s 后重连…") }
                delay(5000)
            }
        }
    }

    fun startRadar() {
        if (_ui.value.demoMode || radarJob?.isActive == true) return
        radarJob = viewModelScope.launch {
            radarClient.connect().collect { st -> _ui.update { it.copy(radar = st) } }
        }
    }

    // ---------------- 控制(演示时本地改,联机时走 REST,WS 回推真值) ----------------
    fun toggleDevice(id: String) {
        if (_ui.value.demoMode) { mutateDevice(id) { it.copy(on = !it.on) }; return }
        viewModelScope.launch { client.toggleDevice(id) }
    }
    fun setDeviceValue(id: String, v: Double) {
        if (_ui.value.demoMode) { mutateDevice(id) { it.copy(value = v, on = true) }; return }
        viewModelScope.launch { client.setDeviceValue(id, v) }
    }
    fun activateScene(id: String) { if (!_ui.value.demoMode) viewModelScope.launch { client.activateScene(id) } }
    fun setSecurityMode(m: String) {
        if (_ui.value.demoMode) { _ui.update { it.copy(securityMode = m) }; return }
        viewModelScope.launch { client.setSecurityMode(m) }
    }
    fun setPresence(id: String, present: Boolean) {
        if (_ui.value.demoMode) { _ui.update { s -> s.copy(family = s.family.map { if (it.id == id) it.copy(present = present) else it }) }; return }
        viewModelScope.launch { client.setFamilyPresence(id, present) }
    }

    private fun mutateDevice(id: String, f: (DeviceState) -> DeviceState) = _ui.update { s ->
        s.copy(rooms = s.rooms.map { r -> r.copy(devices = r.devices.map { if (it.id == id) f(it) else it }) })
    }

    // ---------------- WS 事件并入状态 ----------------
    private fun applyEvent(ev: WsEvent) = _ui.update { s ->
        when (ev) {
            is WsEvent.Connected -> s.copy(connected = true, statusLine = "已连接")
            is WsEvent.Disconnected -> s.copy(connected = false, statusLine = "断开:${ev.reason}")
            is WsEvent.Hello -> ev.snapshot.let { snap ->
                s.copy(rooms = snap.rooms, scenes = snap.scenes,
                    telemetry = snap.telemetry.rooms.associateBy { it.roomId },
                    securityMode = snap.securityMode, family = snap.family,
                    statusLine = "已连接 · ${snap.rooms.size} 房间")
            }
            is WsEvent.DeviceUpdate -> s.copy(rooms = s.rooms.map { r ->
                r.copy(devices = r.devices.map { if (it.id == ev.device.id) ev.device else it }) })
            is WsEvent.SceneActivated -> s
            is WsEvent.TelemetryUpdate -> {
                val tele = ev.telemetry.rooms.associateBy { it.roomId }
                val totalW = ev.telemetry.rooms.sumOf { it.powerW }
                s.copy(telemetry = tele, powerHistory = (s.powerHistory + totalW).takeLast(HIST))
            }
            is WsEvent.SecurityModeChanged -> s.copy(securityMode = ev.mode)
            is WsEvent.FamilyUpdate -> s.copy(family = ev.family)
            is WsEvent.Ec200uUpdate -> {
                val hb = ev.latest?.heartBpm?.toDouble()
                s.copy(ec200u = ev.latest ?: s.ec200u, ec200uHasData = ev.hasData,
                    heartHistory = if (hb != null) (s.heartHistory + hb).takeLast(HIST) else s.heartHistory)
            }
            is WsEvent.AsrUpdate -> s.copy(asr = ev.text)
            is WsEvent.RadarUpdate -> s.copy(radar = RadarState(ev.connected, ev.targets, "WS"))
        }
    }
}
