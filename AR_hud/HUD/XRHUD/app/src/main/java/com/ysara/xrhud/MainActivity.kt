package com.ysara.xrhud

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.SurfaceTexture
import android.hardware.Camera
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.TextureView
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

/**
 * XR HUD 主Activity
 * 后置摄像头预览 + HUD叠加，模拟XR眼镜透视效果
 */
class MainActivity : AppCompatActivity() {

    private lateinit var hudView: HudView
    private lateinit var bleManager: BleManager
    private var camera: Camera? = null
    private var cameraStarted = false

    companion object {
        private const val TAG = "MainActivity"
        private const val PERMISSION_REQUEST_CODE = 1001
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setupImmersiveMode()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        // FrameLayout: 摄像头预览在底层，HUD在上层
        val root = FrameLayout(this)

        // 摄像头预览层
        val cameraView = TextureView(this)
        cameraView.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(surface: SurfaceTexture, w: Int, h: Int) {
                startCamera(surface, w, h)
            }
            override fun onSurfaceTextureSizeChanged(surface: SurfaceTexture, w: Int, h: Int) {}
            override fun onSurfaceTextureDestroyed(surface: SurfaceTexture): Boolean {
                stopCamera()
                return true
            }
            override fun onSurfaceTextureUpdated(surface: SurfaceTexture) {}
        }
        root.addView(cameraView, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT
        ))

        // HUD叠加层 (透明背景)
        hudView = HudView(this)
        hudView.setLayerType(View.LAYER_TYPE_SOFTWARE, null)
        root.addView(hudView, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT
        ))

        setContentView(root)

        // 蓝牙
        bleManager = BleManager(this) { data ->
            hudView.hudData = data
        }
        bleManager.onConnectionStateChanged = { connected ->
            runOnUiThread {
                Toast.makeText(this,
                    if (connected) "ESP32 已连接" else "ESP32 已断开，正在重连...",
                    Toast.LENGTH_SHORT).show()
            }
        }
        bleManager.onStatusMessage = { msg ->
            runOnUiThread { Toast.makeText(this, msg, Toast.LENGTH_SHORT).show() }
        }

        checkPermissions()
    }

    @Suppress("DEPRECATION")
    private fun startCamera(surface: SurfaceTexture, viewW: Int, viewH: Int) {
        if (cameraStarted) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
            != PackageManager.PERMISSION_GRANTED) return

        try {
            // 打开后置摄像头
            camera = Camera.open(Camera.CameraInfo.CAMERA_FACING_BACK)
            val params = camera!!.parameters

            // 选择最接近预览尺寸的分辨率
            val sizes = params.supportedPreviewSizes
            val target = findBestSize(sizes, viewW, viewH)
            if (target != null) {
                params.setPreviewSize(target.width, target.height)
            }

            // 自动对焦
            val focusModes = params.supportedFocusModes
            if (focusModes.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO)) {
                params.focusMode = Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO
            }

            camera!!.parameters = params
            camera!!.setPreviewTexture(surface)
            camera!!.startPreview()
            cameraStarted = true
            Log.d(TAG, "摄像头已启动")
        } catch (e: Exception) {
            Log.e(TAG, "摄像头启动失败", e)
        }
    }

    @Suppress("DEPRECATION")
    private fun findBestSize(sizes: List<Camera.Size>, targetW: Int, targetH: Int): Camera.Size? {
        return sizes.minByOrNull {
            Math.abs(it.width - targetW) + Math.abs(it.height - targetH)
        }
    }

    @Suppress("DEPRECATION")
    private fun stopCamera() {
        camera?.let {
            it.stopPreview()
            it.release()
        }
        camera = null
        cameraStarted = false
    }

    private fun checkPermissions() {
        val perms = mutableListOf<String>()

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
            != PackageManager.PERMISSION_GRANTED) {
            perms.add(Manifest.permission.CAMERA)
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN)
                != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.BLUETOOTH_SCAN)
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT)
                != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.BLUETOOTH_CONNECT)
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION)
            != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.ACCESS_FINE_LOCATION)

        if (perms.isNotEmpty()) {
            ActivityCompat.requestPermissions(this, perms.toTypedArray(), PERMISSION_REQUEST_CODE)
        } else {
            bleManager.startScan()
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == PERMISSION_REQUEST_CODE) {
            if (grantResults.all { it == PackageManager.PERMISSION_GRANTED }) {
                bleManager.startScan()
            } else {
                Toast.makeText(this, "需要摄像头、蓝牙和位置权限", Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun setupImmersiveMode() {
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
            or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) setupImmersiveMode()
    }

    override fun onDestroy() {
        super.onDestroy()
        stopCamera()
        bleManager.disconnect()
    }
}
