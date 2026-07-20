package com.yiyuan.smarthome

import android.app.Application
import android.content.Context
import androidx.compose.ui.graphics.ImageBitmap
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.yiyuan.smarthome.data.*
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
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
    val lidar: LidarFrame? = null,                   // 云端 LiDAR 点云检测(本地渲染)
    val monitor: ImageBitmap? = null,                // RK3568 视频流当前帧
    val monitorStatus: String = "未连接",
    val powerHistory: List<Double> = emptyList(),   // 总功率滚动(给曲线)
    val heartHistory: List<Double> = emptyList(),    // 心率滚动
    // BLE 配网(板子当 BLE 主机)
    val bleScanning: Boolean = false,
    val bleDevices: List<BleDevice> = emptyList(),
    val bleSelected: String? = null,                 // 选中的灯 addr
    val bleLampWifi: Boolean = false,
    val bleLampMqtt: Boolean = false,
    val bleProvisioning: Boolean = false,
    val bleProvisionMsg: String = "",
    // 毫米波雷达(走廊人员定位)
    val mmwaveOnline: Boolean = false,
    val mmwave: List<MmwaveTarget> = emptyList(),
    val mmwaveTrails: Map<Int, List<MmwaveTarget>> = emptyMap(),  // 每 id 的轨迹拖尾
    val simActive: Boolean = false,               // 雷达图放点模拟(手动拖拽一个人)
    val simTarget: MmwaveTarget? = null,          // 当前手动放的目标(米)
    val presenceOnline: Boolean = false,
    val presence: List<PresenceInfo> = emptyList(),
    // EC200U 云控制(TTS / 报警 / 短信 / 配置)
    val ecConfig: EcConfig? = null,
    val ecAlert: EcAlertConfig? = null,
    val ecSms: EcSmsConfig? = null,
    val ecCrashPending: Boolean = false,   // 设备正处于碰撞预警 15s 取消窗口
    val ecCrashRemain: Int = 0,            // 剩余秒
    // DSLamp 台灯(MQTT)
    val lamps: List<LampInfo> = emptyList(),
    // 米家设备(MIoT 云 + 电视 6095)
    val xiaomi: List<XiaomiDevice> = emptyList(),
    // 连接方式:true=云端中转(114:8080,任意网络);false=局域网直连(板子 IP)
    val cloudMode: Boolean = true,
)

private const val HIST = 60

class AppViewModel(app: Application) : AndroidViewModel(app) {

    val client = SmartHomeClient()
    val lidarClient = LidarClient()
    val ecCloud = EcCloudClient()
    private val monitorClient = MjpegClient()
    @Volatile var monitorPort = 8090     // 板子 MJPEG 端口默认=8090物体检测(门铃源);8093人脸门禁可在设置手动切

    private val _ui = MutableStateFlow(UiState())
    val ui: StateFlow<UiState> = _ui.asStateFlow()

    // 一次性提示(控制结果),UI 用 Snackbar 显示
    private val _events = MutableSharedFlow<String>(extraBufferCapacity = 4)
    val events = _events.asSharedFlow()
    private fun report(code: Int) {
        val msg = when (code) {
            200, 201, 204 -> return                 // 成功:WS 会回推真实状态,不打扰
            401, 403 -> "未授权:请在设置里填写 Token"
            -1 -> "连接失败:检查板子 IP/端口,且手机与板子同一 WiFi"
            else -> "控制失败:HTTP $code"
        }
        _events.tryEmit(msg)
    }

    private var wsJob: Job? = null
    private var lidarJob: Job? = null
    private var monitorJob: Job? = null
    private var demoJob: Job? = null

    private val prefs = app.getSharedPreferences("yiyuan_cfg", Context.MODE_PRIVATE)

    init {
        // 读回上次保存的配置(IP/端口/令牌/basic-auth 只填一次;默认云端中转)
        client.host = prefs.getString("host", client.host) ?: client.host
        client.port = prefs.getInt("port", client.port)
        client.token = prefs.getString("token", client.token) ?: client.token
        client.basicUser = prefs.getString("buser", client.basicUser) ?: client.basicUser
        client.basicPass = prefs.getString("bpass", client.basicPass) ?: client.basicPass
        lidarClient.host = prefs.getString("lhost", lidarClient.host) ?: lidarClient.host
        lidarClient.port = prefs.getInt("lport", lidarClient.port)
        ecCloud.host = prefs.getString("echost", ecCloud.host) ?: ecCloud.host
        ecCloud.port = prefs.getInt("ecport", ecCloud.port)
        monitorPort = prefs.getInt("mport", monitorPort)
        _ui.update { it.copy(cloudMode = client.basicUser.isNotBlank()) }
        connect()
    }

    fun setServer(host: String, port: Int, token: String) {
        client.host = host.trim(); client.port = port; client.token = token.trim()
        prefs.edit().putString("host", client.host).putInt("port", client.port)
            .putString("token", client.token).apply()
        connect()
    }

    /** 切换连接方式:云端中转(公网,带 basic-auth) vs 局域网直连(板子 IP,无鉴权)。 */
    fun setCloudMode(cloud: Boolean) {
        if (cloud) {
            client.host = "114.66.31.212"; client.port = 8080
            client.basicUser = "admin"; client.basicPass = "SmartHome2026"
        } else {
            client.host = "192.168.3.199"; client.port = 8765
            client.basicUser = ""; client.basicPass = ""
        }
        prefs.edit().putString("host", client.host).putInt("port", client.port)
            .putString("buser", client.basicUser).putString("bpass", client.basicPass).apply()
        _ui.update { it.copy(cloudMode = cloud) }
        connect()
    }

    // ---------------- 演示模式 ----------------
    fun toggleDemo() {
        if (_ui.value.demoMode) { _ui.update { UiState() }; connect(); return }
        wsJob?.cancel(); lidarJob?.cancel()
        _ui.value = DemoData.state().copy(demoMode = true)
        demoJob?.cancel()
        demoJob = viewModelScope.launch {                 // 假 LiDAR 点云动起来 + 曲线滚动
            var t = 0.0
            while (true) {
                t += 0.15
                _ui.update { s ->
                    val mm = DemoData.mmwaveTargets(t)
                    s.copy(
                        lidar = DemoData.lidarFrame(t),
                        mmwaveOnline = true,
                        mmwave = mm,
                        mmwaveTrails = appendTrails(s.mmwaveTrails, mm),
                        presenceOnline = true,
                        presence = DemoData.presenceSensors(t),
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
                try { client.connect().collect { ev ->
                    applyEvent(ev)
                    if (ev is WsEvent.Connected) { refreshLamps(); refreshEcCloud(); refreshXiaomi() }  // 补拉台灯/EC/米家
                } } catch (_: Throwable) {}
                _ui.update { it.copy(connected = false, statusLine = "断开,5s 后重连…") }
                delay(5000)
            }
        }
    }

    fun startLidar() {
        if (_ui.value.demoMode || lidarJob?.isActive == true) return
        lidarJob = viewModelScope.launch {
            lidarClient.connect().collect { f -> _ui.update { it.copy(lidar = f) } }
        }
    }

    fun stopLidar() { lidarJob?.cancel(); lidarJob = null }

    fun setLidarServer(host: String, port: Int) {
        lidarClient.host = host.trim(); lidarClient.port = port
        prefs.edit().putString("lhost", lidarClient.host).putInt("lport", lidarClient.port).apply()
        lidarJob?.cancel(); lidarJob = null
        if (!_ui.value.demoMode) startLidar()
    }

    // ---------------- EC200U 云控制(TTS / 报警 / 配置,直连云 5000) ----------------
    fun refreshEcCloud() {
        if (_ui.value.demoMode) return
        viewModelScope.launch {
            val cfg = ecCloud.fetchConfig()
            val alert = ecCloud.fetchAlert()
            val sms = ecCloud.fetchSms()
            _ui.update { it.copy(
                ecConfig = cfg ?: it.ecConfig,
                ecAlert = alert ?: it.ecAlert,
                ecSms = sms ?: it.ecSms,
            ) }
        }
        startEcCrashWatch()
    }

    /** 轮询云端 /data/latest 的 crash_pending/crash_remain,驱动原生碰撞取消横幅倒计时。 */
    private var ecCrashJob: kotlinx.coroutines.Job? = null
    private fun startEcCrashWatch() {
        if (_ui.value.demoMode || ecCrashJob?.isActive == true) return
        ecCrashJob = viewModelScope.launch {
            while (true) {
                val p = ecCloud.fetchCrashPending()
                if (p != null) _ui.update { it.copy(ecCrashPending = p.pending, ecCrashRemain = p.remain) }
                delay(1500)
            }
        }
    }

    /** 「保存到设备」——和 web 一致,POST /crash/save 下发 CFG:CRASH 到设备并持久化。
     * 这是唯一真正让碰撞配置到达设备的入口(拨号号码取紧急联系人)。 */
    fun ecSaveCrash() {
        if (_ui.value.demoMode) { _events.tryEmit("演示模式:不下发"); return }
        val s = _ui.value
        val callNum = (s.ecConfig?.emergencyPhone ?: s.ecAlert?.number ?: "").trim()
        val callEn = s.ecAlert?.enabled ?: false
        val thr = s.ecAlert?.threshold ?: s.ecConfig?.threshold ?: 25.0
        val smsNum = (s.ecSms?.number ?: "").trim()
        val smsEn = s.ecSms?.enabled ?: false
        val smsText = s.ecSms?.text ?: "检测到碰撞，请求救援！"
        viewModelScope.launch {
            val code = ecCloud.saveCrash(callNum, callEn, thr, smsNum, smsEn, smsText)
            _events.tryEmit(if (code in 200..299) "已保存并下发到设备" else "保存失败(设备离线?下次在线自动下发)")
        }
    }

    fun ecSetSmsEnabled(on: Boolean) {
        _ui.update { it.copy(ecSms = (it.ecSms ?: EcSmsConfig()).copy(enabled = on)) }
    }
    fun ecSetSmsNumber(number: String) {
        _ui.update { it.copy(ecSms = (it.ecSms ?: EcSmsConfig()).copy(number = number.trim())) }
    }
    fun ecSetSmsText(text: String) {
        _ui.update { it.copy(ecSms = (it.ecSms ?: EcSmsConfig()).copy(text = text)) }
    }

    /** 发一条测试短信(用当前短信号码,空则用报警号码)。 */
    fun ecSendSmsTest() {
        if (_ui.value.demoMode) return
        val s = _ui.value
        val num = (s.ecSms?.number?.ifBlank { null }
            ?: s.ecConfig?.emergencyPhone ?: s.ecAlert?.number ?: "").trim()
        if (num.isEmpty()) { _events.tryEmit("先填短信号码或紧急联系人"); return }
        val text = s.ecSms?.text ?: "检测到碰撞，请求救援！"
        viewModelScope.launch {
            val code = ecCloud.sendSms(num, text)
            _events.tryEmit(if (code in 200..299) "测试短信已下发 $num" else "短信下发失败(设备离线?)")
        }
    }

    /** 测试触发碰撞报警(服务器 force)。 */
    fun ecTestAlert() {
        if (_ui.value.demoMode) return
        viewModelScope.launch {
            val code = ecCloud.triggerTest()
            _events.tryEmit(if (code in 200..299) "已触发测试报警" else "触发失败(设备离线?)")
        }
    }

    /** 碰撞预警 15s 窗口内取消(和 web 横幅的取消按钮一致)。 */
    fun ecCancelCrash() {
        _ui.update { it.copy(ecCrashPending = false) }   // 立即收起横幅,后台确认
        viewModelScope.launch {
            val code = ecCloud.cancelCrash()
            _events.tryEmit(if (code in 200..299) "已取消碰撞报警" else "取消失败")
        }
    }

    fun ecTts(text: String) {
        val t = text.trim()
        if (t.isEmpty()) return
        viewModelScope.launch {
            val code = ecCloud.tts(t)
            _events.tryEmit(if (code in 200..299) "已下发语音播报" else "语音下发失败(设备离线?)")
        }
    }

    fun ecSetPhone(number: String) {
        _ui.update { it.copy(ecConfig = (it.ecConfig ?: EcConfig()).copy(phoneNumber = number.trim())) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(ecCloud.setPhone(number.trim())) }
    }

    fun ecSetEmergency(number: String) {
        _ui.update { it.copy(ecConfig = (it.ecConfig ?: EcConfig()).copy(emergencyPhone = number.trim())) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(ecCloud.setEmergency(number.trim())) }
    }

    fun ecSetThreshold(value: Double) {
        _ui.update { s ->
            s.copy(ecConfig = (s.ecConfig ?: EcConfig()).copy(threshold = value),
                   ecAlert = (s.ecAlert ?: EcAlertConfig()).copy(threshold = value))
        }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(ecCloud.setAlertThreshold(value)) }
    }

    fun ecSetAlertEnabled(on: Boolean) {
        _ui.update { it.copy(ecAlert = (it.ecAlert ?: EcAlertConfig()).copy(enabled = on)) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(ecCloud.setAlertEnabled(on)) }
    }

    fun ecCall(number: String) {
        val n = number.trim()
        if (n.isEmpty()) return
        viewModelScope.launch {
            val code = ecCloud.call(n)
            _events.tryEmit(if (code in 200..299) "已发起呼叫 $n" else "呼叫失败(设备离线?)")
        }
    }

    fun setEcServer(host: String, port: Int) {
        ecCloud.host = host.trim(); ecCloud.port = port
        prefs.edit().putString("echost", ecCloud.host).putInt("ecport", ecCloud.port).apply()
        refreshEcCloud()
    }

    // ---------------- 监控(板子 MJPEG 视频流) ----------------
    fun startMonitor() {
        if (_ui.value.demoMode || monitorJob?.isActive == true) return
        monitorJob = viewModelScope.launch {
            while (true) {
                // 云中转:走 nginx /cam 代理(→反向隧道→板子摄像头),带 basic-auth;
                // 局域网直连:板子 IP + 摄像头端口(8093人脸/8090物体)。
                val cloud = client.basicUser.isNotBlank()
                val url = if (cloud) "http://${client.host}:${client.port}/cam/stream"
                          else "http://${client.host}:$monitorPort/stream"
                val auth = if (cloud) okhttp3.Credentials.basic(client.basicUser, client.basicPass) else null
                val label = if (cloud) "云端摄像头" else "${client.host}:$monitorPort"
                _ui.update { it.copy(monitorStatus = "连接 $label …") }
                try {
                    monitorClient.stream(url, auth)
                        .collect { bmp -> _ui.update { it.copy(monitor = bmp, monitorStatus = "直播中") } }
                } catch (_: Throwable) {}
                _ui.update { it.copy(monitorStatus = "断开,3s 重连…") }
                delay(3000)
            }
        }
    }

    fun stopMonitor() { monitorJob?.cancel(); monitorJob = null }

    fun changeMonitorPort(p: Int) {
        monitorPort = p
        prefs.edit().putInt("mport", p).apply()
        monitorJob?.cancel(); monitorJob = null
        _ui.update { it.copy(monitor = null) }
        if (!_ui.value.demoMode) startMonitor()
    }

    // ---------------- 控制(演示时本地改,联机时走 REST,WS 回推真值) ----------------
    // 全部乐观更新: 点击立即改本地状态(动画即时反馈), 真机模式下 WS 回推真值纠正
    fun toggleDevice(id: String) {
        mutateDevice(id) { it.copy(on = !it.on) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.toggleDevice(id)) }
    }
    fun setDeviceValue(id: String, v: Double) {
        mutateDevice(id) { it.copy(value = v, on = true) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.setDeviceValue(id, v)) }
    }
    fun activateScene(id: String) { if (!_ui.value.demoMode) viewModelScope.launch { report(client.activateScene(id)) } }

    // ---------------- 毫米波"放点模拟"(雷达图手动放一个人并拖拽) ----------------
    private var lastSimPostMs = 0L
    fun setMmwaveSim(active: Boolean) {
        _ui.update { it.copy(simActive = active, simTarget = if (active) it.simTarget else null) }
        if (!active && !_ui.value.demoMode) viewModelScope.launch { client.clearMmwaveSim() }
    }
    /** 拖拽中调用:立即更新本地标点,节流(~11Hz)推给板子同步到 web。 */
    fun updateMmwaveSim(x: Float, y: Float) {
        _ui.update { it.copy(simActive = true, simTarget = MmwaveTarget(1, x, y, 0f)) }
        if (_ui.value.demoMode) return
        val now = System.currentTimeMillis()
        if (now - lastSimPostMs < 90) return
        lastSimPostMs = now
        viewModelScope.launch { client.postMmwaveSim(x, y) }
    }
    /** 抬手时调用:确保最终位置一定同步(不受节流丢弃)。 */
    fun commitMmwaveSim() {
        val t = _ui.value.simTarget ?: return
        if (_ui.value.demoMode) return
        lastSimPostMs = System.currentTimeMillis()
        viewModelScope.launch { client.postMmwaveSim(t.x, t.y) }
    }
    fun setSecurityMode(m: String) {
        _ui.update { it.copy(securityMode = m) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.setSecurityMode(m)) }
    }
    fun setPresence(id: String, present: Boolean) {
        _ui.update { s -> s.copy(family = s.family.map { if (it.id == id) it.copy(present = present) else it }) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.setFamilyPresence(id, present)) }
    }

    private fun mutateDevice(id: String, f: (DeviceState) -> DeviceState) = _ui.update { s ->
        s.copy(rooms = s.rooms.map { r -> r.copy(devices = r.devices.map { if (it.id == id) f(it) else it }) })
    }

    // ---------------- BLE 配网(触发 REST,结果经 WS 回推;演示模式本地造数据) ----------------
    fun bleScan() {
        _ui.update { it.copy(bleScanning = true, bleDevices = emptyList()) }
        if (_ui.value.demoMode) {
            viewModelScope.launch {
                delay(1200)
                _ui.update { it.copy(bleScanning = false, bleDevices = DemoData.bleDevices()) }
            }
            return
        }
        viewModelScope.launch { report(client.bleScan()) }
    }
    fun bleSelect(addr: String) {
        _ui.update { it.copy(bleSelected = addr, bleLampWifi = false, bleLampMqtt = false, bleProvisionMsg = "") }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.bleConnect(addr)) }
    }
    fun bleProvision(ssid: String, password: String) {
        val addr = _ui.value.bleSelected ?: return
        _ui.update { it.copy(bleProvisioning = true, bleProvisionMsg = "写入 Wi-Fi 凭据…") }
        if (_ui.value.demoMode) {
            viewModelScope.launch {
                delay(900); _ui.update { it.copy(bleLampWifi = true, bleProvisionMsg = "Wi-Fi 已连接") }
                delay(900); _ui.update { it.copy(bleProvisioning = false, bleLampMqtt = true, bleProvisionMsg = "配网完成") }
            }
            return
        }
        viewModelScope.launch { report(client.bleProvision(addr, ssid, password)) }
    }
    fun bleReset() = _ui.update {
        it.copy(bleSelected = null, bleProvisioning = false, bleProvisionMsg = "",
            bleLampWifi = false, bleLampMqtt = false)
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
            is WsEvent.BleScanResult -> s.copy(
                bleScanning = ev.scanning,
                bleDevices = if (ev.scanning) s.bleDevices else ev.devices)
            is WsEvent.BleLampState ->
                if (ev.addr == s.bleSelected) s.copy(bleLampWifi = ev.wifi, bleLampMqtt = ev.mqtt) else s
            is WsEvent.BleProvisionStatus -> s.copy(
                bleProvisioning = ev.state !in setOf("done", "error", "timeout"),
                bleProvisionMsg = ev.message)
            is WsEvent.MmwaveUpdate -> if (s.simActive) s else s.copy(  // 模拟中忽略回声,本地放点为准
                mmwaveOnline = ev.online,
                mmwave = ev.targets,
                mmwaveTrails = appendTrails(s.mmwaveTrails, ev.targets))
            is WsEvent.LampsUpdate -> s.copy(lamps = ev.lamps)
            is WsEvent.PresenceUpdate -> s.copy(
                presenceOnline = ev.online,
                presence = ev.sensors)
            is WsEvent.XiaomiUpdate -> s.copy(xiaomi = ev.devices)
        }
    }

    // ---------------- DSLamp 台灯控制(乐观:先改本地,再 REST,WS 回推真值) ----------------
    fun refreshLamps() {
        if (_ui.value.demoMode) return
        viewModelScope.launch { val l = client.fetchLamps(); _ui.update { it.copy(lamps = l) } }
    }
    private fun mutateLamp(suffix: String, f: (LampInfo) -> LampInfo) = _ui.update { s ->
        s.copy(lamps = s.lamps.map { if (it.suffix == suffix) f(it) else it })
    }
    fun lampToggle(suffix: String) {
        val on = !( _ui.value.lamps.firstOrNull { it.suffix == suffix }?.power ?: false)
        mutateLamp(suffix) { it.copy(power = on) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.lampSetPower(suffix, on)) }
    }
    fun lampBrightness(suffix: String, v: Float) {
        mutateLamp(suffix) { it.copy(brightness = v, power = true) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.lampSetBrightness(suffix, v)) }
    }
    fun lampColor(suffix: String, r: Int, g: Int, b: Int) {
        mutateLamp(suffix) { it.copy(color = listOf(r, g, b), effect = "static", power = true) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.lampSetColor(suffix, r, g, b)) }
    }
    fun lampEffect(suffix: String, effect: String) {
        mutateLamp(suffix) { it.copy(effect = effect, power = effect != "off") }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.lampSetEffect(suffix, effect)) }
    }

    // ---------------- 米家设备(MIoT 云 + 电视 6095,乐观更新) ----------------
    fun refreshXiaomi() {
        if (_ui.value.demoMode) return
        viewModelScope.launch { val d = client.fetchXiaomi(); _ui.update { it.copy(xiaomi = d) } }
    }
    fun xiaomiToggle(did: String) {
        val on = !(_ui.value.xiaomi.firstOrNull { it.did == did }?.on ?: false)
        _ui.update { s -> s.copy(xiaomi = s.xiaomi.map { if (it.did == did) it.copy(on = on) else it }) }
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.xiaomiSetPower(did, on)) }
    }
    /** 电视/显示器遥控按键(key_up/…/key_power/…);后端经 6095 下发。 */
    fun xiaomiKey(did: String, key: String) {
        if (_ui.value.demoMode) return
        viewModelScope.launch { report(client.xiaomiAction(did, key)) }
    }

    /** 把当前目标追加进各 id 的轨迹拖尾(限长);消失的 id 自动移除。 */
    private fun appendTrails(old: Map<Int, List<MmwaveTarget>>, cur: List<MmwaveTarget>) =
        cur.associate { t -> t.id to ((old[t.id] ?: emptyList()) + t).takeLast(MMWAVE_TRAIL) }
}

private const val MMWAVE_TRAIL = 24     // 轨迹保留点数
