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

data class UiState(
    val connected: Boolean = false,
    val statusLine: String = "未连接",
    val rooms: List<Room> = emptyList(),
    val scenes: List<Scene> = emptyList(),
    val telemetry: Map<String, RoomTelemetry> = emptyMap(),  // roomId -> telemetry
    val securityMode: String = "disarm",
    val family: List<FamilyMember> = emptyList(),
    val ec200u: Ec200uMetrics? = null,
    val ec200uHasData: Boolean = false,
    val asr: String = "",
    val radar: RadarState = RadarState(),
)

class AppViewModel(app: Application) : AndroidViewModel(app) {

    val client = SmartHomeClient()
    private val radarClient = RadarBleClient(app)

    private val _ui = MutableStateFlow(UiState())
    val ui: StateFlow<UiState> = _ui.asStateFlow()

    private var wsJob: Job? = null
    private var radarJob: Job? = null

    init { connect() }

    fun setServer(host: String, port: Int, token: String) {
        client.host = host.trim()
        client.port = port
        client.token = token.trim()
        connect()
    }

    /** 连接 WS,断线自动重连。 */
    fun connect() {
        wsJob?.cancel()
        wsJob = viewModelScope.launch {
            while (true) {
                _ui.update { it.copy(statusLine = "连接 ${client.host}:${client.port} …") }
                try {
                    client.connect().collect { ev -> applyEvent(ev) }
                } catch (_: Throwable) { /* 流异常,走重连 */ }
                _ui.update { it.copy(connected = false, statusLine = "断开,5s 后重连…") }
                delay(5000)
            }
        }
    }

    fun startRadar() {
        if (radarJob?.isActive == true) return
        radarJob = viewModelScope.launch {
            radarClient.connect().collect { st -> _ui.update { it.copy(radar = st) } }
        }
    }

    fun stopRadar() { radarJob?.cancel(); radarJob = null; _ui.update { it.copy(radar = RadarState()) } }

    // ---------------- 控制动作(WS 会回推真实状态) ----------------
    fun toggleDevice(id: String) = viewModelScope.launch { client.toggleDevice(id) }
    fun setDeviceValue(id: String, v: Double) = viewModelScope.launch { client.setDeviceValue(id, v) }
    fun activateScene(id: String) = viewModelScope.launch { client.activateScene(id) }
    fun setSecurityMode(m: String) = viewModelScope.launch { client.setSecurityMode(m) }
    fun setPresence(id: String, present: Boolean) = viewModelScope.launch { client.setFamilyPresence(id, present) }

    // ---------------- 把 WS 事件并进状态 ----------------
    private fun applyEvent(ev: WsEvent) = _ui.update { s ->
        when (ev) {
            is WsEvent.Connected -> s.copy(connected = true, statusLine = "已连接")
            is WsEvent.Disconnected -> s.copy(connected = false, statusLine = "断开:${ev.reason}")
            is WsEvent.Hello -> {
                val snap = ev.snapshot
                s.copy(
                    rooms = snap.rooms,
                    scenes = snap.scenes,
                    telemetry = snap.telemetry.rooms.associateBy { it.roomId },
                    securityMode = snap.securityMode,
                    family = snap.family,
                    statusLine = "已连接 · ${snap.rooms.size} 房间",
                )
            }
            is WsEvent.DeviceUpdate -> s.copy(rooms = s.rooms.map { room ->
                if (room.id != ev.roomId && room.devices.none { it.id == ev.device.id }) room
                else room.copy(devices = room.devices.map { if (it.id == ev.device.id) ev.device else it })
            })
            is WsEvent.SceneActivated -> s
            is WsEvent.TelemetryUpdate -> s.copy(telemetry = ev.telemetry.rooms.associateBy { it.roomId })
            is WsEvent.SecurityModeChanged -> s.copy(securityMode = ev.mode)
            is WsEvent.FamilyUpdate -> s.copy(family = ev.family)
            is WsEvent.Ec200uUpdate -> s.copy(ec200u = ev.latest ?: s.ec200u, ec200uHasData = ev.hasData)
            is WsEvent.AsrUpdate -> s.copy(asr = ev.text)
        }
    }
}
