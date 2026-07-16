package com.yiyuan.smarthome.data

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.util.UUID

/**
 * ESP32 直连 BLE 配网(和固件 netprov.py 对齐):App 当 BLE 中心,扫描附近设备,
 * 连上后把 Wi-Fi 凭据写进去,并订阅状态通知看配网结果。免板子中转。
 *
 * 协议:服务 6e401100…;写特征 6e401101…(写 "ssid\npassword");
 *       通知特征 6e401102…(设备回 WAIT/CONNECTING/OK <ip>/FAIL:…)。
 */
class EspProvBle(private val appContext: Context) {

    enum class Phase { UNSUPPORTED, IDLE, SCANNING, CONNECTING, WRITING, WAITING, DONE, FAILED }
    data class Dev(val addr: String, val name: String, val rssi: Int)
    data class State(
        val phase: Phase = Phase.IDLE,
        val msg: String = "未开始",
        val devices: List<Dev> = emptyList(),
        val ip: String = "",
    )

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state

    private val adapter: BluetoothAdapter? =
        (appContext.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
    val supported get() = adapter != null

    private var gatt: BluetoothGatt? = null
    private var scanning = false
    private var pendingSsid = ""
    private var pendingPass = ""
    private val found = LinkedHashMap<String, Dev>()

    companion object {
        val SVC: UUID = UUID.fromString("6e401100-b5a3-f393-e0a9-e50e24dcca9e")
        val CREDS: UUID = UUID.fromString("6e401101-b5a3-f393-e0a9-e50e24dcca9e")
        val STATUS: UUID = UUID.fromString("6e401102-b5a3-f393-e0a9-e50e24dcca9e")
        val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }

    private fun set(p: Phase, m: String, ip: String = _state.value.ip) {
        _state.value = _state.value.copy(phase = p, msg = m, ip = ip)
    }

    // ---------------- 扫描 ----------------
    @SuppressLint("MissingPermission")
    fun startScan() {
        val ad = adapter
        if (ad == null) { set(Phase.UNSUPPORTED, "此设备不支持蓝牙"); return }
        if (!ad.isEnabled) { set(Phase.FAILED, "请先打开手机蓝牙"); return }
        val sc = ad.bluetoothLeScanner ?: run { set(Phase.FAILED, "蓝牙扫描不可用"); return }
        found.clear()
        _state.value = _state.value.copy(phase = Phase.SCANNING, msg = "扫描中…", devices = emptyList())
        scanning = true
        try {
            sc.startScan(null, ScanSettings.Builder()
                .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), scanCb)
        } catch (e: SecurityException) { set(Phase.FAILED, "缺少蓝牙权限") }
    }

    @SuppressLint("MissingPermission")
    fun stopScan() {
        if (!scanning) return
        scanning = false
        try { adapter?.bluetoothLeScanner?.stopScan(scanCb) } catch (_: Exception) {}
    }

    private val scanCb = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(type: Int, r: ScanResult) {
            val dev = r.device ?: return
            val name = try { dev.name } catch (_: SecurityException) { null } ?: r.scanRecord?.deviceName ?: return
            if (name.isBlank()) return
            found[dev.address] = Dev(dev.address, name, r.rssi)
            _state.value = _state.value.copy(devices = found.values.sortedByDescending { it.rssi })
        }
        override fun onScanFailed(code: Int) { scanning = false; set(Phase.FAILED, "扫描失败($code)") }
    }

    // ---------------- 配网(连一台设备 + 写凭据) ----------------
    @SuppressLint("MissingPermission")
    fun provision(addr: String, ssid: String, password: String) {
        val ad = adapter ?: return
        stopScan()
        pendingSsid = ssid; pendingPass = password
        set(Phase.CONNECTING, "连接设备…")
        try {
            val dev = ad.getRemoteDevice(addr)
            gatt = dev.connectGatt(appContext, false, gattCb, BluetoothDevice.TRANSPORT_LE)
        } catch (e: Exception) { set(Phase.FAILED, "连接失败:${e.message}") }
    }

    private val gattCb = object : BluetoothGattCallback() {
        @SuppressLint("MissingPermission")
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                // 先协商大 MTU,再发现服务——否则默认 23B 写不下完整 ssid\npassword(会被截断)
                set(Phase.CONNECTING, "协商 MTU…")
                val asked = try { g.requestMtu(247) } catch (_: SecurityException) { false }
                if (!asked) try { g.discoverServices() } catch (_: SecurityException) {}
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                try { g.close() } catch (_: Exception) {}
                if (gatt === g) gatt = null
                when {
                    _state.value.phase == Phase.DONE -> {}
                    // 固件只有收到凭据存好才会重启断开——所以"写完凭据后断开"= 配网成功
                    wroteOnce -> set(Phase.DONE, "凭据已发送,设备重启联网中")
                    else -> set(Phase.FAILED, "连接断开")
                }
            }
        }

        @SuppressLint("MissingPermission")
        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            set(Phase.CONNECTING, "发现服务…(MTU $mtu)")
            try { g.discoverServices() } catch (_: SecurityException) {}
        }

        @SuppressLint("MissingPermission")
        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val svc = g.getService(SVC)
            if (svc == null) { set(Phase.FAILED, "该设备不是可配网设备(无配网服务)"); return }
            // ★ 直接写凭据(和 nRF Connect 一样,这是核心操作,不依赖"先订阅通知"那一步)。
            //   订阅状态通知放到写完之后(onCharacteristicWrite),订阅失败也不影响配网本身。
            writeCreds(g, svc)
        }

        @SuppressLint("MissingPermission")
        override fun onCharacteristicWrite(g: BluetoothGatt, ch: BluetoothGattCharacteristic, status: Int) {
            if (ch.uuid == CREDS) {
                if (status != BluetoothGatt.GATT_SUCCESS)
                    set(Phase.FAILED, "凭据写入被拒(status $status,可能太长/特征不可写)")
                subscribeStatus(g)   // 写完再订阅,拿设备回的 OK/FAIL(拿不到也没关系,断开=成功)
            }
        }

        private fun statusText(v: ByteArray) = String(v).trim()

        override fun onCharacteristicChanged(g: BluetoothGatt, ch: BluetoothGattCharacteristic, value: ByteArray) {
            handleStatus(statusText(value))
        }
        @Deprecated("<=API32")
        override fun onCharacteristicChanged(g: BluetoothGatt, ch: BluetoothGattCharacteristic) {
            @Suppress("DEPRECATION") handleStatus(statusText(ch.value ?: return))
        }
    }

    @SuppressLint("MissingPermission")
    private fun subscribeStatus(g: BluetoothGatt) {
        val st = g.getService(SVC)?.getCharacteristic(STATUS) ?: return
        val cccd = st.getDescriptor(CCCD) ?: return
        try {
            g.setCharacteristicNotification(st, true)
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeDescriptor(cccd, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
            } else {
                @Suppress("DEPRECATION") cccd.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                @Suppress("DEPRECATION") g.writeDescriptor(cccd)
            }
        } catch (_: Exception) {}
    }

    private var wroteOnce = false
    @SuppressLint("MissingPermission")
    private fun writeCreds(g: BluetoothGatt, svc: android.bluetooth.BluetoothGattService) {
        if (wroteOnce) return
        val ch = svc.getCharacteristic(CREDS) ?: run { set(Phase.FAILED, "无写入特征"); return }
        wroteOnce = true
        set(Phase.WRITING, "写入 Wi-Fi 凭据…")
        val data = ("$pendingSsid\n$pendingPass").toByteArray()
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeCharacteristic(ch, data, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT)
            } else {
                @Suppress("DEPRECATION") ch.value = data
                @Suppress("DEPRECATION") ch.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                @Suppress("DEPRECATION") g.writeCharacteristic(ch)
            }
            set(Phase.WAITING, "已发送,等待设备联网…")
        } catch (e: Exception) { set(Phase.FAILED, "写入失败:${e.message}") }
    }

    private fun handleStatus(s: String) {
        when {
            s.startsWith("OK") -> { val ip = s.removePrefix("OK").trim(); set(Phase.DONE, "配网成功", ip); disconnect() }
            s.startsWith("FAIL") -> set(Phase.FAILED, "设备联网失败(" + s.substringAfter(":", "").ifBlank { "检查 Wi-Fi 名/密码" } + ")")
            s.startsWith("CONNECTING") -> set(Phase.WAITING, "设备正在连 Wi-Fi…")
            s.startsWith("WAIT") -> {}
            else -> {}
        }
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        stopScan(); wroteOnce = false
        val g = gatt; gatt = null
        try { g?.disconnect(); g?.close() } catch (_: Exception) {}
    }

    fun reset() { disconnect(); _state.value = State() }
}
