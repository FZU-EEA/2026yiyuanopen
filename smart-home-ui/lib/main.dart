import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'data.dart';
import 'shadow_cache.dart';
import 'theme.dart';

/// MJPEG-over-HTTP endpoint for the real CSI camera. Default points
/// at the local `cam-mjpeg.service` that runs on the display board
/// itself (UI + camera share the same device). Override at build
/// time for dev machines:
///   flutter run --dart-define=CAM_URL=http://192.168.6.195:8090/stream
const String _camUrl = String.fromEnvironment(
  'CAM_URL',
  defaultValue: 'http://127.0.0.1:8090/stream',
);

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  // Pre-rasterize the commonly-used shadow textures once, so the
  // first frame that tries to use one doesn't pay the
  // Picture.toImageSync cost inline.
  preloadCommonShadows();
  FlutterError.onError = (details) {
    FlutterError.presentError(details);
    print(details.exceptionAsString());
    print(details.stack);
  };
  ui.PlatformDispatcher.instance.onError = (error, stack) {
    print(error);
    print(stack);
    return false;
  };
  runApp(const SmartHomeApp());
}

class SmartHomeApp extends StatelessWidget {
  const SmartHomeApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'Smart Home',
      theme: ThemeData(
        useMaterial3: true,
        // Bundled Chinese-capable font; family name must match pubspec.yaml.
        // Without this, glyphs fall back to the engine default which has no
        // CJK coverage and renders Chinese as "?".
        fontFamily: 'NotoSansCJK',
        scaffoldBackgroundColor: AppColors.bg1,
      ),
      home: const SmartHomePage(),
    );
  }
}

class SmartHomePage extends StatefulWidget {
  const SmartHomePage({super.key});

  @override
  State<SmartHomePage> createState() => _SmartHomePageState();
}

class _SmartHomePageState extends State<SmartHomePage> {
  final HomeRepository _repo = HomeRepository();
  int _currentRoom = 0;
  int _activeScene = -1;
  int _currentTab = 0;
  int _timingSamples = 0;
  double _rasterWorstMs = 0;
  int _overBudgetFrames = 0;

  // Screen saver state
  Timer? _idleTimer;
  bool _screenSaverActive = false;
  int _screenSaverTimeoutSeconds = 60;

  // Notification banner — last activity event, auto-clears after a
  // few seconds. When null, the banner is hidden.
  ActivityEntry? _banner;
  Timer? _bannerTimer;
  StreamSubscription<ActivityEntry>? _activitySub;
  // Doorbell full-screen overlay — shown when a motion event with
  // kind=='doorbell' arrives.
  MotionEventInfo? _doorbell;
  Timer? _doorbellTimer;
  StreamSubscription<MotionEventInfo>? _motionSub;
  StreamSubscription<bool>? _bleSub;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addTimingsCallback(_handleFrameTimings);
    _repo.init();
    _activitySub = _repo.activityStream.listen(_onNewActivity);
    _motionSub = _repo.motionStream.listen(_onMotionEvent);
    _bleSub = _repo.bleConnectionStream.listen(_onBleConnectionChange);
    _restartIdleTimer();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeTimingsCallback(_handleFrameTimings);
    _idleTimer?.cancel();
    _bannerTimer?.cancel();
    _doorbellTimer?.cancel();
    _activitySub?.cancel();
    _motionSub?.cancel();
    _bleSub?.cancel();
    _repo.dispose();
    super.dispose();
  }

  void _onMotionEvent(MotionEventInfo ev) {
    if (!mounted) return;
    // Only doorbells raise the full-screen overlay. Regular motion
    // events already get a notification banner via activity_append.
    if (ev.kind != 'doorbell') return;
    setState(() => _doorbell = ev);
    _doorbellTimer?.cancel();
    _doorbellTimer = Timer(const Duration(seconds: 15), () {
      if (!mounted) return;
      setState(() => _doorbell = null);
    });
  }

  void _dismissDoorbell() {
    _doorbellTimer?.cancel();
    setState(() => _doorbell = null);
  }

  void _onNewActivity(ActivityEntry entry) {
    if (!mounted) return;
    // Suppress noisy device slider events — only show scene/automation/
    // toggle events and system events in the banner. Device toggles
    // pass through because they arrive as 'device' with an "已开启"
    // suffix; we can't easily distinguish them from slider updates
    // downstream, so we simply show all device events but dedupe by
    // id (setValue already dedupes at the backend).
    setState(() => _banner = entry);
    _bannerTimer?.cancel();
    _bannerTimer = Timer(const Duration(seconds: 4), () {
      if (!mounted) return;
      setState(() => _banner = null);
    });
  }

  void _dismissBanner() {
    _bannerTimer?.cancel();
    setState(() => _banner = null);
  }

  void _onBleConnectionChange(bool connected) {
    if (!mounted) return;
    _onNewActivity(ActivityEntry(
      id: -1,
      timestamp: DateTime.now(),
      category: 'system',
      title: connected ? 'FCM360 BLE 已连接' : 'FCM360 BLE 已断开',
      subtitle: connected ? '蓝牙设备在线' : '正在自动重连...',
      icon: 'info',
    ));
  }

  /// Clamp _currentRoom if the rooms list shrank. Called inside the
  /// ListenableBuilder for the IndexedStack so we don't need a
  /// dedicated repo listener + global setState that would rebuild
  /// the entire Scaffold on every telemetry tick (main perf issue
  /// pre-Phase-E).
  void _clampCurrentRoom() {
    if (_repo.rooms.isNotEmpty && _currentRoom >= _repo.rooms.length) {
      _currentRoom = 0;
    }
  }

  // -------------------------------------------------------------------
  // Idle / screen saver
  // -------------------------------------------------------------------

  void _restartIdleTimer() {
    _idleTimer?.cancel();
    if (_screenSaverTimeoutSeconds <= 0) return;
    _idleTimer = Timer(
      Duration(seconds: _screenSaverTimeoutSeconds),
      _enterScreenSaver,
    );
  }

  void _enterScreenSaver() {
    if (!mounted) return;
    setState(() => _screenSaverActive = true);
  }

  void _onUserInteraction([_]) {
    if (_screenSaverActive) {
      setState(() => _screenSaverActive = false);
    }
    _restartIdleTimer();
  }

  void _setScreenSaverTimeout(int seconds) {
    setState(() {
      _screenSaverTimeoutSeconds = seconds;
      _restartIdleTimer();
    });
  }

  void _handleFrameTimings(List<ui.FrameTiming> timings) {
    for (final timing in timings) {
      _timingSamples += 1;
      final rasterMs = timing.rasterDuration.inMicroseconds / 1000.0;
      _rasterWorstMs = rasterMs > _rasterWorstMs ? rasterMs : _rasterWorstMs;
      if (rasterMs > 16.6) {
        _overBudgetFrames += 1;
      }
      if (_timingSamples % 120 == 0) {
        print(
          'frame timing sample: overBudget=$_overBudgetFrames/120 '
          'worstRaster=${_rasterWorstMs.toStringAsFixed(2)}ms '
          'latestRaster=${rasterMs.toStringAsFixed(2)}ms '
          'latestBuild=${(timing.buildDuration.inMicroseconds / 1000.0).toStringAsFixed(2)}ms',
        );
        _rasterWorstMs = 0;
        _overBudgetFrames = 0;
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Listener(
        behavior: HitTestBehavior.translucent,
        onPointerDown: _onUserInteraction,
        onPointerMove: _onUserInteraction,
        child: Stack(
          fit: StackFit.expand,
          children: [
            // Animated background — never rebuilds after the first
            // frame (const).
            const RepaintBoundary(child: _AppBackground()),
            // Main content rebuilds only when the repo notifies OR
            // when our own local state (_currentTab, _currentRoom,
            // _activeScene) changes. The Scaffold, Stack, background,
            // screen saver, and notification banner are outside this
            // builder and stay stable on every telemetry tick.
            ListenableBuilder(
              listenable: _repo,
              builder: (context, _) {
                final rooms = _repo.rooms;
                final scenes = _repo.scenes;
                final ready = _repo.isReady && rooms.isNotEmpty;
                if (!ready) {
                  return _LoadingOverlay(error: _repo.lastError);
                }
                _clampCurrentRoom();
                return Padding(
                  padding: const EdgeInsets.only(bottom: 84),
                  child: IndexedStack(
                    index: _currentTab,
                    children: [
                      // Every tab is wrapped in TickerMode so
                      // AnimationControllers in inactive tabs pause
                      // instead of driving needless repaints.
                      _PerfTab(
                        active: _currentTab == 0,
                        child: _HomePage(
                          repo: _repo,
                          rooms: rooms,
                          scenes: scenes,
                          currentRoom: _currentRoom,
                          activeScene: _activeScene,
                          onRoomTap: (i) => setState(() => _currentRoom = i),
                          onSceneTap: (i) {
                            setState(() => _activeScene = i);
                            _repo.activateScene(scenes[i].id);
                          },
                          onSceneLongPress: (i) => _showSceneDetail(scenes[i]),
                          onActivityTap: _showActivityTimeline,
                          onDeviceTap: _showDeviceDialog,
                          onMusicCommand: (cmd) => _repo.musicCommand(cmd),
                        ),
                      ),
                      _PerfTab(
                        active: _currentTab == 1,
                        child: _EnergyPage(repo: _repo),
                      ),
                      _PerfTab(
                        active: _currentTab == 2,
                        child: _AutomationsPage(repo: _repo),
                      ),
                      _PerfTab(
                        active: _currentTab == 3,
                        child: _SecurityPage(
                          repo: _repo, onDeviceTap: _showDeviceDialog),
                      ),
                      _PerfTab(
                        active: _currentTab == 4,
                        child: _SettingsPage(
                          repo: _repo,
                          screenSaverSeconds: _screenSaverTimeoutSeconds,
                          onChangeScreenSaver: _setScreenSaverTimeout,
                        ),
                      ),
                    ],
                  ),
                );
              },
            ),
            // Bottom nav is always visible — the initial loading
            // state is brief and the nav is cheap. Wrapping it in
            // ListenableBuilder would make its repaint area grow
            // on every repo notification for no benefit.
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: RepaintBoundary(
                child: _BottomNavBar(
                  currentIndex: _currentTab,
                  onTap: (i) => setState(() => _currentTab = i),
                ),
              ),
            ),
            // Notification banner — slides down from top whenever a
            // new activity event arrives. Sits under the screen saver.
            // Left offset skips the fixed sidebar so the banner only
            // covers the content area, never the rooms/scenes column.
            // Safe to always render because `_banner` is only set
            // by the activityStream listener, which fires after
            // the repo is ready.
            Positioned(
              top: 0,
              left: AppMetrics.sidebarWidth,
              right: 0,
              child: RepaintBoundary(
                child: _NotificationBanner(
                  entry: _banner,
                  onTap: _dismissBanner,
                ),
              ),
            ),
            // Doorbell full-screen overlay — blocking modal. Sits
            // above the banner but below the screen saver.
            if (_doorbell != null)
              _DoorbellOverlay(
                event: _doorbell!,
                onDismiss: _dismissDoorbell,
                onUnlock: () {
                  // Find the door lock device and set its value to 1.
                  for (final r in _repo.rooms) {
                    for (final d in r.devices) {
                      if (d.type == 'lock') {
                        d.setValue(1, turnOnIfNeeded: true);
                        break;
                      }
                    }
                  }
                  _dismissDoorbell();
                },
              ),
            // Screen saver overlay, above everything.
            //
            // TickerMode(enabled: _screenSaverActive) pauses the
            // screen saver's 4 AnimationControllers (breath, colon,
            // hint, orb pulse) when the saver is not on screen.
            // Without this the controllers keep ticking at ~60fps
            // even behind opacity=0, burning GPU for nothing.
            IgnorePointer(
              ignoring: !_screenSaverActive,
              child: AnimatedOpacity(
                duration: const Duration(milliseconds: 400),
                curve: Curves.easeOut,
                opacity: _screenSaverActive ? 1.0 : 0.0,
                child: TickerMode(
                  enabled: _screenSaverActive,
                  child: _ScreenSaver(
                    weather: _repo.weather,
                    rooms: _repo.rooms,
                    roomTelemetryOf: _repo.telemetryFor,
                    nowPlaying: _repo.nowPlaying,
                    repo: _repo,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _showSceneDetail(Scene scene) async {
    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'scene-detail',
      barrierColor: AppColors.overlayDark.withOpacity(0.36),
      transitionDuration: const Duration(milliseconds: 200),
      pageBuilder: (_, __, ___) {
        return Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(
              child: _SceneDetailDialog(
                scene: scene,
                repo: _repo,
              ),
            ),
          ),
        );
      },
      transitionBuilder: (_, animation, __, child) {
        final curved = CurvedAnimation(
          parent: animation,
          curve: Curves.easeOutCubic,
          reverseCurve: Curves.easeInCubic,
        );
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.94, end: 1).animate(curved),
            child: child,
          ),
        );
      },
    );
  }

  Future<void> _showActivityTimeline() async {
    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'activity',
      barrierColor: AppColors.overlayDark.withOpacity(0.36),
      transitionDuration: const Duration(milliseconds: 200),
      pageBuilder: (_, __, ___) {
        return Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(
              child: _ActivityTimelineDialog(repo: _repo),
            ),
          ),
        );
      },
      transitionBuilder: (_, animation, __, child) {
        final curved = CurvedAnimation(
          parent: animation,
          curve: Curves.easeOutCubic,
          reverseCurve: Curves.easeInCubic,
        );
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.94, end: 1).animate(curved),
            child: child,
          ),
        );
      },
    );
  }

  Future<void> _showAdvancedDevicePanel(Device device) async {
    // Routes to a device-type-specific full-screen dialog. Only TV
    // and AC have one right now; everything else just re-opens the
    // detail dialog.
    if (device.type == 'tv') {
      await showGeneralDialog<void>(
        context: context,
        barrierDismissible: true,
        barrierLabel: 'tv-remote',
        barrierColor: AppColors.overlayDark.withOpacity(0.5),
        transitionDuration: const Duration(milliseconds: 220),
        pageBuilder: (_, __, ___) => Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(child: _TvRemoteDialog(device: device)),
          ),
        ),
        transitionBuilder: _dialogTransition,
      );
    } else if (device.type == 'ac') {
      await showGeneralDialog<void>(
        context: context,
        barrierDismissible: true,
        barrierLabel: 'ac-panel',
        barrierColor: AppColors.overlayDark.withOpacity(0.5),
        transitionDuration: const Duration(milliseconds: 220),
        pageBuilder: (_, __, ___) => Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(child: _AcPanelDialog(device: device)),
          ),
        ),
        transitionBuilder: _dialogTransition,
      );
    } else {
      await _showDeviceDialog(device);
    }
  }

  Widget _dialogTransition(
    BuildContext _, Animation<double> animation, Animation<double> __, Widget child,
  ) {
    final curved = CurvedAnimation(
      parent: animation,
      curve: Curves.easeOutCubic,
      reverseCurve: Curves.easeInCubic,
    );
    return FadeTransition(
      opacity: curved,
      child: ScaleTransition(
        scale: Tween<double>(begin: 0.94, end: 1).animate(curved),
        child: child,
      ),
    );
  }

  Future<void> _showDeviceDialog(Device device) async {
    // Walk all rooms to find the device's own room name (it may be in
    // a non-current tab, e.g. the Security lock card opens it from
    // the Security page).
    String foundRoomName = _repo.rooms[_currentRoom].name;
    for (final r in _repo.rooms) {
      if (r.devices.contains(device)) {
        foundRoomName = r.name;
        break;
      }
    }
    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'device-dialog',
      barrierColor: AppColors.overlayDark.withOpacity(0.36),
      transitionDuration: const Duration(milliseconds: 220),
      pageBuilder: (_, __, ___) {
        return Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(
              child: _DeviceDetailDialog(
                device: device,
                roomName: foundRoomName,
                repo: _repo,
                onOpenAdvanced: (dev) {
                  Navigator.of(context).pop();
                  _showAdvancedDevicePanel(dev);
                },
              ),
            ),
          ),
        );
      },
      transitionBuilder: (_, animation, __, child) {
        final curved = CurvedAnimation(
          parent: animation,
          curve: Curves.easeOutCubic,
          reverseCurve: Curves.easeInCubic,
        );
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.94, end: 1).animate(curved),
            child: child,
          ),
        );
      },
    );
  }
}

// ---------------------------------------------------------------------------
// _PerfTab — thin wrapper used around every IndexedStack child. Pairs
// `TickerMode` (pauses AnimationControllers in inactive tabs) with a
// `RepaintBoundary` (isolates each tab's repaint region so a
// high-frequency repaint in one tab doesn't drag the others).
// ---------------------------------------------------------------------------

class _PerfTab extends StatelessWidget {
  const _PerfTab({required this.active, required this.child});
  final bool active;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return TickerMode(
      enabled: active,
      child: RepaintBoundary(child: child),
    );
  }
}

class _AppBackground extends StatelessWidget {
  const _AppBackground();

  @override
  Widget build(BuildContext context) {
    return const CustomPaint(
      painter: _BackgroundPainter(),
      child: SizedBox.expand(),
    );
  }
}

class _BackgroundPainter extends CustomPainter {
  const _BackgroundPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final backgroundPaint = Paint()
      ..shader = const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [AppColors.bg1, AppColors.bg2, AppColors.bg3],
        stops: [0.0, 0.55, 1.0],
      ).createShader(rect);
    canvas.drawRect(rect, backgroundPaint);

    _paintGlow(
      canvas,
      center: const Offset(-120, -140),
      radius: 230,
      color: AppColors.ambientGold,
    );
    _paintGlow(
      canvas,
      center: Offset(size.width + 120, -80),
      radius: 190,
      color: AppColors.ambientSky,
    );
    _paintGlow(
      canvas,
      center: Offset(size.width * 0.5 + 80, size.height + 180),
      radius: 260,
      color: AppColors.ambientMint,
    );
  }

  void _paintGlow(
    Canvas canvas, {
    required Offset center,
    required double radius,
    required Color color,
  }) {
    final glowPaint = Paint()
      ..shader = ui.Gradient.radial(
        center,
        radius,
        [color, color.withOpacity(0)],
        const [0, 1],
      );
    canvas.drawCircle(center, radius, glowPaint);
  }

  @override
  bool shouldRepaint(covariant _BackgroundPainter oldDelegate) {
    return false;
  }
}

class _StaticDeviceGrid extends StatelessWidget {
  const _StaticDeviceGrid({
    required this.devices,
    required this.onDeviceTap,
  });

  final List<Device> devices;
  final ValueChanged<Device> onDeviceTap;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final cardWidth =
            (constraints.maxWidth - AppMetrics.cardGap * (AppMetrics.cardColumns - 1)) /
                AppMetrics.cardColumns;
        return SingleChildScrollView(
          child: Wrap(
            spacing: AppMetrics.cardGap,
            runSpacing: AppMetrics.cardGap,
            children: [
              for (final device in devices)
                SizedBox(
                  width: cardWidth,
                  height: AppMetrics.cardHeight,
                  child: RepaintBoundary(
                    child: _DeviceCard(
                      device: device,
                      onTap: () => onDeviceTap(device),
                    ),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }
}

class _Sidebar extends StatelessWidget {
  const _Sidebar({
    required this.repo,
    required this.rooms,
    required this.scenes,
    required this.currentRoom,
    required this.activeScene,
    required this.onRoomTap,
    required this.onSceneTap,
    required this.onSceneLongPress,
    required this.onActivityTap,
    this.connected = true,
    this.weather,
    this.nowPlaying,
    this.onMusicCommand,
    this.family = const [],
    this.onFamilyTap,
  });

  final HomeRepository repo;

  final List<Room> rooms;
  final List<Scene> scenes;
  final int currentRoom;
  final int activeScene;
  final bool connected;
  final Weather? weather;
  final NowPlaying? nowPlaying;
  final ValueChanged<int> onRoomTap;
  final ValueChanged<int> onSceneTap;
  final ValueChanged<int> onSceneLongPress;
  final VoidCallback onActivityTap;
  final ValueChanged<String>? onMusicCommand;
  final List<FamilyMemberInfo> family;
  final ValueChanged<String>? onFamilyTap;

  @override
  Widget build(BuildContext context) {
    final now = TimeOfDay.now();
    final date = DateTime.now();

    return SizedBox(
      width: AppMetrics.sidebarWidth,
      child: Padding(
        padding: const EdgeInsets.all(AppMetrics.sidebarInset),
        child: _FrostedPanel(
          sigma: AppMetrics.sidebarBlur,
          radius: AppMetrics.panelRadius,
          blur: false,
          tint: AppColors.sidebarBg,
          borderColor: AppColors.sidebarBorder,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Fixed top block: clock.
              _ClockBlock(now: now, date: date),
              const Divider(height: 16, color: AppColors.separator),
              // Scrollable middle block: rooms + scenes. Wrapping in
              // Expanded + SingleChildScrollView prevents the fixed
              // bottom block (music + connection + weather) from
              // overlapping the room/scene tiles when there are many
              // rooms and scenes.
              Expanded(
                child: SingleChildScrollView(
                  physics: const BouncingScrollPhysics(),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      ...List.generate(rooms.length, (index) {
                        final room = rooms[index];
                        return _SidebarRoomTile(
                          name: room.name,
                          onCount: room.onCount,
                          selected: index == currentRoom,
                          onTap: () => onRoomTap(index),
                        );
                      }),
                      const Divider(height: 24, color: AppColors.separator),
                      const Padding(
                        padding: EdgeInsets.only(left: 14, bottom: 6),
                        child: Text(
                          '场景',
                          style: TextStyle(fontSize: 13, color: AppColors.text3),
                        ),
                      ),
                      ...List.generate(scenes.length, (index) {
                        final scene = scenes[index];
                        return _SidebarSceneTile(
                          name: scene.name,
                          color: Color(scene.color),
                          active: index == activeScene,
                          onTap: () => onSceneTap(index),
                          onLongPress: () => onSceneLongPress(index),
                        );
                      }),
                    ],
                  ),
                ),
              ),
              // Fixed bottom block: family presence + music widget +
              // connection indicator + weather line. These have
              // deterministic height so the sidebar never overflows.
              // BLE device status (FCM360)
              const Divider(height: 16, color: AppColors.separator),
              Material(
                color: Colors.transparent,
                child: InkWell(
                  borderRadius: BorderRadius.circular(14),
                  onTap: () => _showBleDetail(context, repo),
                  child: _BleStatusTile(repo: repo),
                ),
              ),
              if (family.isNotEmpty) ...[
                const Divider(height: 16, color: AppColors.separator),
                _FamilyStrip(
                  members: family,
                  onTap: onFamilyTap ?? (_) {},
                ),
              ],
              if (nowPlaying != null) ...[
                const Divider(height: 16, color: AppColors.separator),
                _MusicMiniWidget(
                  nowPlaying: nowPlaying!,
                  onCommand: onMusicCommand ?? (_) {},
                ),
              ],
              const Divider(height: 16, color: AppColors.separator),
              Padding(
                padding: const EdgeInsets.only(left: 14, top: 4, right: 8),
                child: Row(
                  children: [
                    Container(
                      width: 8,
                      height: 8,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: connected ? AppColors.green : AppColors.text4,
                      ),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      connected ? '在线' : '离线',
                      style: const TextStyle(
                        fontSize: 13,
                        color: AppColors.text4,
                      ),
                    ),
                    const Spacer(),
                    // Activity timeline shortcut — opens a full-history
                    // dialog so the user can scroll past what the banner
                    // flashes briefly.
                    Material(
                      color: Colors.transparent,
                      shape: const CircleBorder(),
                      child: InkWell(
                        customBorder: const CircleBorder(),
                        onTap: onActivityTap,
                        child: const Padding(
                          padding: EdgeInsets.all(6),
                          child: Icon(
                            Icons.history,
                            size: 18,
                            color: AppColors.text3,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 14, top: 2),
                child: _WeatherLine(weather: weather),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ClockBlock extends StatelessWidget {
  const _ClockBlock({required this.now, required this.date});

  final TimeOfDay now;
  final DateTime date;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(left: 14, top: 6, right: 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Time-of-day greeting above the clock — makes the sidebar
          // feel less like a static panel.
          Text(
            _greeting(now.hour),
            style: const TextStyle(
              fontSize: 13,
              color: AppColors.text4,
              letterSpacing: 0.5,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            '${_fmt2(now.hour)}:${_fmt2(now.minute)}',
            style: const TextStyle(
              fontSize: 44,
              fontWeight: FontWeight.w700,
              color: AppColors.text1,
              height: 1.05,
              fontFeatures: [ui.FontFeature.tabularFigures()],
            ),
          ),
          const SizedBox(height: 4),
          Text(
            '${date.month}月${date.day}日 · ${_weekday(date.weekday)}',
            style: const TextStyle(
              fontSize: 13,
              color: AppColors.text3,
            ),
          ),
        ],
      ),
    );
  }

  static String _fmt2(int n) => n.toString().padLeft(2, '0');

  static String _greeting(int hour) {
    if (hour < 5) return '夜深了';
    if (hour < 11) return '早上好';
    if (hour < 13) return '中午好';
    if (hour < 18) return '下午好';
    if (hour < 22) return '晚上好';
    return '夜深了';
  }

  static String _weekday(int w) {
    const names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
    return names[(w - 1).clamp(0, 6)];
  }
}

class _SidebarRoomTile extends StatelessWidget {
  const _SidebarRoomTile({
    required this.name,
    required this.onCount,
    required this.selected,
    required this.onTap,
  });

  final String name;
  final int onCount;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: onTap,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 180),
            height: 48,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                color: selected
                    ? AppColors.accent.withOpacity(0.15)
                    : Colors.transparent,
              ),
              gradient: selected
                  ? LinearGradient(
                      colors: [
                        AppColors.glassHighlight.withOpacity(0.45),
                        AppColors.accent.withOpacity(0.08),
                      ],
                    )
                  : null,
            ),
            child: Row(
              children: [
                Text(
                  name,
                  style: TextStyle(
                    fontSize: 18,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                    color: selected ? AppColors.text1 : AppColors.text4,
                  ),
                ),
                const Spacer(),
                if (onCount > 0)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: AppColors.accent,
                      borderRadius: BorderRadius.circular(11),
                    ),
                    child: Text(
                      '$onCount',
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _SidebarSceneTile extends StatelessWidget {
  const _SidebarSceneTile({
    required this.name,
    required this.color,
    required this.active,
    required this.onTap,
    this.onLongPress,
  });

  final String name;
  final Color color;
  final bool active;
  final VoidCallback onTap;
  final VoidCallback? onLongPress;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: onTap,
          onLongPress: onLongPress,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 180),
            height: 38,
            padding: const EdgeInsets.symmetric(horizontal: 14),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(12),
              color: active
                  ? Color.alphaBlend(color.withOpacity(0.18), AppColors.pillOff)
                  : AppColors.pillOff.withOpacity(0.72),
              border: Border.all(
                color: active ? color.withOpacity(0.24) : Colors.transparent,
              ),
            ),
            child: Row(
              children: [
                Container(
                  width: 10,
                  height: 10,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 10),
                Text(
                  name,
                  style: const TextStyle(
                    fontSize: 15,
                    color: AppColors.text2,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _RoomView extends StatelessWidget {
  const _RoomView({
    required this.room,
    required this.telemetry,
    required this.repo,
    required this.onDeviceTap,
  });

  final Room room;
  final RoomTelemetry telemetry;
  final HomeRepository repo;
  final ValueChanged<Device> onDeviceTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(
        left: AppMetrics.pageEdge,
        right: AppMetrics.pageEdge,
        top: 22,
        bottom: 22,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                room.name,
                style: const TextStyle(
                  fontSize: 38,
                  fontWeight: FontWeight.w800,
                  color: AppColors.text1,
                ),
              ),
              const SizedBox(width: 14),
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Text(
                  '${room.onCount} 个设备运行中',
                  style: const TextStyle(
                    fontSize: 15,
                    color: AppColors.text3,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          if (repo.favorites.isNotEmpty) ...[
            _FavoritesRow(repo: repo, onLongPress: onDeviceTap),
            const SizedBox(height: 12),
          ],
          _Ec200uPanel(repo: repo),
          const SizedBox(height: 12),
          _AqAdviceBar(telemetry: telemetry),
          _SensorStrip(telemetry: telemetry),
          const SizedBox(height: 14),
          Expanded(
            child: RepaintBoundary(
              child: _StaticDeviceGrid(
                devices: room.devices,
                onDeviceTap: onDeviceTap,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _DeviceCard extends StatefulWidget {
  const _DeviceCard({
    required this.device,
    required this.onTap,
  });

  final Device device;
  final VoidCallback onTap;

  @override
  State<_DeviceCard> createState() => _DeviceCardState();
}

class _DeviceCardState extends State<_DeviceCard> {
  double _press = 0;

  @override
  void initState() {
    super.initState();
    widget.device.addListener(_onDeviceChanged);
  }

  @override
  void didUpdateWidget(covariant _DeviceCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.device != widget.device) {
      oldWidget.device.removeListener(_onDeviceChanged);
      widget.device.addListener(_onDeviceChanged);
    }
  }

  @override
  void dispose() {
    widget.device.removeListener(_onDeviceChanged);
    super.dispose();
  }

  void _onDeviceChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  @override
  Widget build(BuildContext context) {
    final device = widget.device;
    final tint = AppColors.deviceTint[device.type] ??
        const [Color(0xFFF0F0F0), AppColors.text4];
    final bgTint = tint[0];
    final fgTint = tint[1];
    final on = device.isOn;

    return GestureDetector(
      onTapDown: (_) => setState(() => _press = 1),
      onTapCancel: () => setState(() => _press = 0),
      onTap: () {
        setState(() => _press = 0);
        HapticFeedback.selectionClick();
        widget.onTap();
      },
      child: AnimatedScale(
        scale: 1 - _press * 0.03,
        duration: const Duration(milliseconds: 90),
        child: _FrostedPanel(
          sigma: AppMetrics.cardBlur,
          radius: AppMetrics.cardRadius,
          blur: false,
          tint: Color.lerp(
                AppColors.glassCardOff,
                bgTint.withOpacity(0.72),
                on ? 0.85 : 0.2,
              ) ??
              AppColors.glassCard,
          borderColor: Color.lerp(
                AppColors.glassStroke,
                fgTint.withOpacity(0.26),
                on ? 0.6 : 0.15,
              ) ??
              AppColors.glassStroke,
          shadowColor: AppColors.cardShadowStrong,
          padding: const EdgeInsets.fromLTRB(18, 14, 14, 14),
          // Overlay gradient removed for perf — each gradient here
          // caused a Skia shader bind per card per frame, multiplied
          // by 6+ visible cards on Home = 30-60 extra draw-commands
          // per frame and a proportional raster-thread CPU hit.
          // The card tint already provides enough visual separation.
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _DeviceGlyph(
                    type: device.type,
                    color: on ? fgTint : AppColors.text4,
                  ),
                  const Spacer(),
                  GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () {
                      device.toggle();
                      HapticFeedback.selectionClick();
                    },
                    child: _MiniToggle(value: on, tint: fgTint),
                  ),
                ],
              ),
              const Spacer(),
              Text(
                device.name,
                style: TextStyle(
                  fontSize: 17,
                  fontWeight: FontWeight.w600,
                  color: on ? AppColors.text1 : AppColors.text3,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                device.statusText(),
                style: TextStyle(
                  fontSize: 14,
                  color: on ? fgTint : AppColors.text4,
                  fontWeight: FontWeight.w500,
                ),
              ),
              if (device.hasRange) ...[
                const SizedBox(height: 10),
                ClipRRect(
                  borderRadius: BorderRadius.circular(2),
                  child: LinearProgressIndicator(
                    value: on ? device.normalized : 0,
                    minHeight: 3,
                    backgroundColor: AppColors.separator.withOpacity(0.9),
                    valueColor: AlwaysStoppedAnimation<Color>(fgTint),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _DeviceDetailDialog extends StatelessWidget {
  const _DeviceDetailDialog({
    required this.device,
    required this.roomName,
    required this.repo,
    required this.onOpenAdvanced,
  });

  final Device device;
  final String roomName;
  final HomeRepository repo;
  /// Called when the user taps '打开遥控器' (tv) or '高级面板' (ac).
  /// Receives the device so `_SmartHomePageState` can route to the
  /// right full-screen dialog.
  final ValueChanged<Device> onOpenAdvanced;

  @override
  Widget build(BuildContext context) {
    final tint = AppColors.deviceTint[device.type] ??
        const [Color(0xFFF0F0F0), AppColors.text4];
    final surfaceTint = tint[0];
    final accent = tint[1];

    return AnimatedBuilder(
      animation: device,
      builder: (context, _) {
        return Padding(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(
              maxWidth: AppMetrics.dialogWidth,
            ),
            child: _FrostedPanel(
              sigma: AppMetrics.dialogBlur,
              radius: AppMetrics.dialogRadius,
              blur: false,
              clip: true,
              continuous: true,
              tint: Color.lerp(
                    AppColors.glassCard,
                    surfaceTint.withOpacity(0.84),
                    device.isOn ? 0.78 : 0.26,
                  ) ??
                  AppColors.glassCard,
              borderColor: Color.lerp(
                    AppColors.sidebarBorder,
                    accent.withOpacity(0.28),
                    device.isOn ? 0.72 : 0.18,
                  ) ??
                  AppColors.sidebarBorder,
              shadowColor: AppColors.cardShadowStrong,
              padding: const EdgeInsets.fromLTRB(28, 24, 28, 26),
              overlay: DecoratedBox(
                decoration: ShapeDecoration(
                  shape: ContinuousRectangleBorder(
                    borderRadius: BorderRadius.circular(AppMetrics.dialogRadius),
                  ),
                  gradient: LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [
                      Colors.white.withOpacity(0.32),
                      Colors.white.withOpacity(0.06),
                    ],
                  ),
                ),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _DetailHeaderIcon(type: device.type, accent: accent),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              device.name,
                              style: const TextStyle(
                                fontSize: 28,
                                fontWeight: FontWeight.w800,
                                color: AppColors.text1,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              '$roomName · ${_deviceTypeLabel(device.type)}',
                              style: const TextStyle(
                                fontSize: 14,
                                color: AppColors.text3,
                              ),
                            ),
                          ],
                        ),
                      ),
                      _DialogCloseButton(
                        onPressed: () => Navigator.of(context).pop(),
                      ),
                    ],
                  ),
                  const SizedBox(height: 20),
                  // Smart lock is a special case: on/off/slider concepts
                  // don't apply. It gets a single giant lock/unlock
                  // button instead of the generic power row + slider.
                  if (device.type == 'lock') ...[
                    _LockBigButton(device: device),
                    const SizedBox(height: 18),
                  ] else ...[
                    Row(
                      children: [
                        _DialogMetricChip(
                          label: '开关',
                          value: device.isOn ? '开启' : '关闭',
                          accent: accent,
                          active: device.isOn,
                        ),
                        const SizedBox(width: 12),
                        if (device.hasRange)
                          _DialogMetricChip(
                            label: device.valueLabel,
                            value: device.valueText(),
                            accent: accent,
                            active: true,
                          ),
                      ],
                    ),
                    const SizedBox(height: 22),
                    _DialogPowerRow(
                      device: device,
                      accent: accent,
                    ),
                    const SizedBox(height: 18),
                    if (device.hasRange)
                      _DeviceValueSlider(
                        device: device,
                        accent: accent,
                      )
                    else
                      _DialogMetricChip(
                        label: '开关',
                        value: device.isOn ? '开启' : '关闭',
                        accent: accent,
                        active: device.isOn,
                      ),
                    const SizedBox(height: 18),
                  ],
                  _DeviceActionRow(
                    device: device,
                    repo: repo,
                    accent: accent,
                    onOpenAdvanced: onOpenAdvanced,
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  static String _deviceTypeLabel(String type) {
    switch (type) {
      case 'light':
        return '灯';
      case 'ac':
        return '空调';
      case 'tv':
        return '电视';
      case 'curtain':
        return '窗帘';
      case 'robot':
        return '扫地机';
      case 'humi':
        return '加湿器';
      case 'fan':
        return '油烟机';
      case 'water':
        return '净水器';
      case 'speaker':
        return '音箱';
      default:
        return '设备';
    }
  }
}

class _DetailHeaderIcon extends StatelessWidget {
  const _DetailHeaderIcon({
    required this.type,
    required this.accent,
  });

  final String type;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return _DialogGlassBlock(
      radius: 24,
      padding: EdgeInsets.zero,
      background: Colors.white.withOpacity(0.24),
      borderColor: Colors.white.withOpacity(0.38),
      child: SizedBox(
        width: 72,
        height: 72,
        child: Center(
          child: _DeviceGlyph(
            type: type,
            color: accent,
            size: 34,
            background: Colors.transparent,
          ),
        ),
      ),
    );
  }
}

class _DialogCloseButton extends StatelessWidget {
  const _DialogCloseButton({required this.onPressed});

  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return _DialogGlassBlock(
      radius: 18,
      padding: EdgeInsets.zero,
      background: Colors.white.withOpacity(0.18),
      borderColor: Colors.white.withOpacity(0.24),
      child: SizedBox(
        width: 42,
        height: 42,
        child: IconButton(
          onPressed: onPressed,
          icon: const Icon(Icons.close_rounded, size: 20),
          color: AppColors.text3,
          splashRadius: 18,
        ),
      ),
    );
  }
}

class _DialogGlassBlock extends StatelessWidget {
  const _DialogGlassBlock({
    required this.child,
    required this.radius,
    required this.padding,
    required this.background,
    required this.borderColor,
  });

  final Widget child;
  final double radius;
  final EdgeInsetsGeometry padding;
  final Color background;
  final Color borderColor;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: ShapeDecoration(
        color: background,
        shape: ContinuousRectangleBorder(
          borderRadius: BorderRadius.circular(radius),
          side: BorderSide(color: borderColor),
        ),
      ),
      child: Padding(
        padding: padding,
        child: child,
      ),
    );
  }
}

class _DialogMetricChip extends StatelessWidget {
  const _DialogMetricChip({
    required this.label,
    required this.value,
    required this.accent,
    required this.active,
  });

  final String label;
  final String value;
  final Color accent;
  final bool active;

  @override
  Widget build(BuildContext context) {
    return _DialogGlassBlock(
      radius: AppMetrics.dialogChipRadius,
      padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 11),
      background: active
          ? Color.alphaBlend(accent.withOpacity(0.14), Colors.white.withOpacity(0.34))
          : Colors.white.withOpacity(0.2),
      borderColor: active ? accent.withOpacity(0.18) : Colors.white.withOpacity(0.24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: const TextStyle(
              fontSize: 12,
              color: AppColors.text3,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            value,
            style: TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w700,
              color: active ? AppColors.text1 : AppColors.text2,
            ),
          ),
        ],
      ),
    );
  }
}

class _DialogPowerRow extends StatelessWidget {
  const _DialogPowerRow({
    required this.device,
    required this.accent,
  });

  final Device device;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return _DialogGlassBlock(
      radius: AppMetrics.dialogSectionRadius,
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 15),
      background: Colors.white.withOpacity(0.18),
      borderColor: Colors.white.withOpacity(0.28),
      child: Row(
        children: [
          const Expanded(
            child: Text(
              '开关',
              style: TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.w600,
                color: AppColors.text2,
              ),
            ),
          ),
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {
              device.toggle();
              HapticFeedback.selectionClick();
            },
            child: _MiniToggle(value: device.isOn, tint: accent),
          ),
        ],
      ),
    );
  }
}

class _DeviceValueSlider extends StatelessWidget {
  const _DeviceValueSlider({
    required this.device,
    required this.accent,
  });

  final Device device;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return _DialogGlassBlock(
      radius: AppMetrics.dialogSectionRadius,
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
      background: Colors.white.withOpacity(0.18),
      borderColor: Colors.white.withOpacity(0.28),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            device.valueLabel,
            style: const TextStyle(
              fontSize: 14,
              fontWeight: FontWeight.w600,
              color: AppColors.text2,
            ),
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              Text(
                device.valueText(),
                style: TextStyle(
                  fontSize: 28,
                  fontWeight: FontWeight.w800,
                  color: accent,
                ),
              ),
              const Spacer(),
              Text(
                '${device.min.round()}${device.unit}',
                style: const TextStyle(
                  fontSize: 12,
                  color: AppColors.text4,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${device.max.round()}${device.unit}',
                style: const TextStyle(
                  fontSize: 12,
                  color: AppColors.text4,
                ),
              ),
            ],
          ),
          SliderTheme(
            data: SliderTheme.of(context).copyWith(
              trackHeight: 5,
              activeTrackColor: accent,
              inactiveTrackColor: AppColors.separator.withOpacity(0.7),
              thumbColor: Colors.white,
              overlayColor: accent.withOpacity(0.16),
              thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 11),
            ),
            child: Slider(
              value: device.value,
              min: device.min,
              max: device.max,
              onChanged: (value) => device.setValue(value, turnOnIfNeeded: true),
              onChangeEnd: (_) => HapticFeedback.selectionClick(),
            ),
          ),
        ],
      ),
    );
  }
}

class _DeviceGlyph extends StatelessWidget {
  const _DeviceGlyph({
    required this.type,
    required this.color,
    this.size = 24,
    this.background,
  });

  final String type;
  final Color color;
  final double size;
  final Color? background;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 42,
      height: 42,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        color: background ?? Colors.white.withOpacity(0.28),
        border: Border.all(color: Colors.white.withOpacity(0.26)),
      ),
      alignment: Alignment.center,
      child: Icon(
        _iconFor(type),
        size: size,
        color: color,
      ),
    );
  }

  IconData _iconFor(String type) {
    switch (type) {
      case 'light':
        return Icons.lightbulb_outline;
      case 'ac':
        return Icons.ac_unit;
      case 'tv':
        return Icons.tv;
      case 'curtain':
        return Icons.blinds;
      case 'robot':
        return Icons.smart_toy_outlined;
      case 'humi':
        return Icons.water_drop_outlined;
      case 'fan':
        return Icons.air;
      case 'water':
        return Icons.opacity;
      case 'speaker':
        return Icons.speaker;
      default:
        return Icons.device_unknown;
    }
  }
}

class _FrostedPanel extends StatelessWidget {
  const _FrostedPanel({
    required this.child,
    required this.sigma,
    required this.radius,
    required this.tint,
    required this.borderColor,
    this.blur = true,
    this.clip = false,
    this.continuous = false,
    this.padding = EdgeInsets.zero,
    this.overlay,
    this.shadowColor = AppColors.cardShadow,
  });

  final Widget child;
  final double sigma;
  final double radius;
  final Color tint;
  final Color borderColor;
  final bool blur;
  final bool clip;
  final bool continuous;
  final EdgeInsetsGeometry padding;
  final Widget? overlay;
  final Color shadowColor;

  @override
  Widget build(BuildContext context) {
    final shape = continuous
        ? ContinuousRectangleBorder(
            borderRadius: BorderRadius.circular(radius),
            side: BorderSide(color: borderColor),
          )
        : RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(radius),
            side: BorderSide(color: borderColor),
          );
    // Fast path: when overlay is null AND blur + clip are both off
    // (the common case for device cards on the home page), collapse
    // Stack(Positioned(DecoratedBox) + Padding) into a single
    // Container. Saves 4 RenderObjects per card × 8 visible cards
    // = 32 fewer objects to traverse/composite each frame.
    Widget body;
    if (overlay == null && !blur && !clip) {
      body = Container(
        decoration: ShapeDecoration(color: tint, shape: shape),
        padding: padding,
        child: child,
      );
    } else {
      final content = Stack(
        children: [
          Positioned.fill(
            child: DecoratedBox(
              decoration: ShapeDecoration(color: tint, shape: shape),
            ),
          ),
          if (overlay != null)
            Positioned.fill(
              child: IgnorePointer(child: overlay!),
            ),
          Padding(padding: padding, child: child),
        ],
      );
      if (clip) {
        body = ClipPath(
          clipper: ShapeBorderClipper(shape: shape),
          child: blur
              ? BackdropFilter(
                  filter: ui.ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                  child: content,
                )
              : content,
        );
      } else if (blur) {
        body = BackdropFilter(
          filter: ui.ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
          child: content,
        );
      } else {
        body = content;
      }
    }
    return ShadowedBox(
      blurRadius: 20,
      cornerRadius: radius,
      color: shadowColor.withOpacity(0.28),
      offset: const Offset(0, 8),
      child: body,
    );
  }
}

class _MiniToggle extends StatelessWidget {
  const _MiniToggle({required this.value, required this.tint});

  final bool value;
  final Color tint;

  @override
  Widget build(BuildContext context) {
    return AnimatedContainer(
      duration: const Duration(milliseconds: 220),
      width: 46,
      height: 24,
      padding: const EdgeInsets.all(2),
      decoration: BoxDecoration(
        color: value ? tint : AppColors.pillOff.withOpacity(0.86),
        borderRadius: BorderRadius.circular(14),
      ),
      child: AnimatedAlign(
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOut,
        alignment: value ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
          width: 20,
          height: 20,
          decoration: const BoxDecoration(
            color: Colors.white,
            shape: BoxShape.circle,
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _HomePage — the first tab. Contains the original sidebar + room view
// layout. Lifted out of _SmartHomePageState so the IndexedStack can
// swap to other pages without unmounting the home content.
// ---------------------------------------------------------------------------

class _HomePage extends StatelessWidget {
  const _HomePage({
    required this.repo,
    required this.rooms,
    required this.scenes,
    required this.currentRoom,
    required this.activeScene,
    required this.onRoomTap,
    required this.onSceneTap,
    required this.onSceneLongPress,
    required this.onActivityTap,
    required this.onDeviceTap,
    required this.onMusicCommand,
  });

  final HomeRepository repo;
  final List<Room> rooms;
  final List<Scene> scenes;
  final int currentRoom;
  final int activeScene;
  final ValueChanged<int> onRoomTap;
  final ValueChanged<int> onSceneTap;
  final ValueChanged<int> onSceneLongPress;
  final VoidCallback onActivityTap;
  final ValueChanged<Device> onDeviceTap;
  final ValueChanged<String> onMusicCommand;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        RepaintBoundary(
          child: _Sidebar(
            repo: repo,
            rooms: rooms,
            scenes: scenes,
            currentRoom: currentRoom,
            activeScene: activeScene,
            connected: repo.isConnected,
            weather: repo.weather,
            nowPlaying: repo.nowPlaying,
            family: repo.family,
            onRoomTap: onRoomTap,
            onSceneTap: onSceneTap,
            onSceneLongPress: onSceneLongPress,
            onActivityTap: onActivityTap,
            onMusicCommand: onMusicCommand,
            onFamilyTap: (id) => repo.toggleFamilyPresence(id),
          ),
        ),
        Expanded(
          child: _RoomView(
            room: rooms[currentRoom],
            telemetry: repo.telemetryFor(rooms[currentRoom].id),
            repo: repo,
            onDeviceTap: onDeviceTap,
          ),
        ),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// Bottom navigation bar. Five tabs: 首页 / 能耗 / 自动化 / 安防 / 设置.
// Floats above the content with a frosted look.
// ---------------------------------------------------------------------------

class _BottomNavBar extends StatelessWidget {
  const _BottomNavBar({required this.currentIndex, required this.onTap});
  final int currentIndex;
  final ValueChanged<int> onTap;

  static const _items = <({IconData icon, String label})>[
    (icon: Icons.home_outlined, label: '首页'),
    (icon: Icons.bolt_outlined, label: '能耗'),
    (icon: Icons.smart_toy_outlined, label: '自动化'),
    (icon: Icons.shield_outlined, label: '安防'),
    (icon: Icons.settings_outlined, label: '设置'),
  ];

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(80, 0, 80, 16),
      child: Container(
        height: 64,
        decoration: BoxDecoration(
          color: AppColors.glassCard,
          borderRadius: BorderRadius.circular(32),
          border: Border.all(color: AppColors.sidebarBorder, width: 1),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceAround,
          children: List.generate(_items.length, (i) {
            final it = _items[i];
            final selected = i == currentIndex;
            return Material(
              color: Colors.transparent,
              child: InkWell(
                borderRadius: BorderRadius.circular(24),
                onTap: () => onTap(i),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 8),
                  decoration: BoxDecoration(
                    color: selected
                        ? AppColors.accent.withOpacity(0.14)
                        : Colors.transparent,
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        it.icon,
                        size: 22,
                        color: selected ? AppColors.accent : AppColors.text3,
                      ),
                      AnimatedSize(
                        duration: const Duration(milliseconds: 180),
                        child: selected
                            ? Padding(
                                padding: const EdgeInsets.only(left: 8),
                                child: Text(
                                  it.label,
                                  style: const TextStyle(
                                    fontSize: 14,
                                    fontWeight: FontWeight.w600,
                                    color: AppColors.accent,
                                  ),
                                ),
                              )
                            : const SizedBox.shrink(),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _EnergyPage — per-room power + today's kWh + a total card.
// ---------------------------------------------------------------------------

class _EnergyPage extends StatelessWidget {
  const _EnergyPage({required this.repo});
  final HomeRepository repo;

  @override
  Widget build(BuildContext context) {
    final rooms = repo.rooms;
    final readings = rooms
        .map((r) => (room: r, t: repo.telemetryFor(r.id)))
        .toList();
    final totalW = readings.fold<double>(0, (a, b) => a + b.t.powerW);
    final maxW = readings
        .fold<double>(1.0, (a, b) => b.t.powerW > a ? b.t.powerW : a);
    final cost = repo.cost;

    // Aggregate 24h power curve across all rooms: at each time slot,
    // sum the per-room values. Slot alignment is guaranteed by the
    // backend because every room shares the same wall-clock index.
    final allHistory = rooms
        .map((r) => repo.historyFor(r.id))
        .whereType<RoomHistory>()
        .toList();
    final totalCurve = _aggregateCurves(allHistory.map((h) => h.powerW).toList());

    // Top-5 devices by on-time today
    final usageRows = <(Device, DeviceUsageInfo)>[];
    for (final room in rooms) {
      for (final dev in room.devices) {
        final u = repo.usageFor(dev.id);
        if (u != null && u.onSecondsToday > 0) {
          usageRows.add((dev, u));
        }
      }
    }
    usageRows.sort((a, b) => b.$2.onSecondsToday.compareTo(a.$2.onSecondsToday));
    final topUsage = usageRows.take(5).toList();

    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 28, 40, 10),
      child: SingleChildScrollView(
        physics: const BouncingScrollPhysics(),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              '能耗概览',
              style: TextStyle(
                fontSize: 34,
                fontWeight: FontWeight.w800,
                color: AppColors.text1,
              ),
            ),
            const SizedBox(height: 4),
            const Text(
              '实时功耗 · 24 小时趋势 · 电费与碳排',
              style: TextStyle(fontSize: 14, color: AppColors.text3),
            ),
            const SizedBox(height: 18),
            // Hero metric row — 3 cards
            Row(
              children: [
                Expanded(
                  child: _BigMetricCard(
                    icon: Icons.bolt_outlined,
                    label: '全屋实时功耗',
                    value: '${totalW.toStringAsFixed(0)} W',
                    accent: AppColors.purple,
                    subtitle: '${rooms.length} 个房间 · 实时',
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: _BigMetricCard(
                    icon: Icons.payments_outlined,
                    label: '今日电费',
                    value: cost == null
                        ? '—'
                        : '¥${cost.todayYuan.toStringAsFixed(2)}',
                    accent: AppColors.warm,
                    subtitle: cost == null
                        ? ''
                        : '${cost.todayKwh.toStringAsFixed(2)} kWh · '
                            '¥${cost.rateYuanPerKwh.toStringAsFixed(2)}/kWh',
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: _BigMetricCard(
                    icon: Icons.eco_outlined,
                    label: '碳排放估算',
                    value: cost == null
                        ? '—'
                        : '${cost.co2Kg.toStringAsFixed(2)} kg',
                    accent: AppColors.green,
                    subtitle: '按电网系数 0.5366 kg/kWh',
                  ),
                ),
              ],
            ),
            const SizedBox(height: 18),
            // 24h power trend chart — wrapped in RB so the live
            // time-series repaint inside the chart stays local and
            // doesn't invalidate the hero card row above it.
            RepaintBoundary(
              child: _ChartCard(
                title: '24 小时功耗趋势',
                subtitle: '10 分钟采样 · 全屋合计',
                height: 180,
                child: _TimeSeriesChart(
                  points: totalCurve,
                  lineColor: AppColors.purple,
                  fillGradient: const [
                    Color(0x55AF52DE),
                    Color(0x00AF52DE),
                  ],
                  yAxisFormatter: (v) => '${v.toStringAsFixed(0)}W',
                  showPointDot: true,
                ),
              ),
            ),
            const SizedBox(height: 14),
            // Per-room breakdown
            const Padding(
              padding: EdgeInsets.only(left: 4, bottom: 10),
              child: Text(
                '各房间功耗',
                style: TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                  color: AppColors.text2,
                ),
              ),
            ),
            for (final r in readings) ...[
              RepaintBoundary(
                child: _EnergyRow(
                  roomName: r.room.name,
                  powerW: r.t.powerW,
                  dailyKwh: r.t.dailyKwh,
                  ratio: (r.t.powerW / (maxW == 0 ? 1 : maxW)).clamp(0.02, 1.0),
                  costYuan: cost == null
                      ? null
                      : r.t.dailyKwh * cost.rateYuanPerKwh,
                ),
              ),
              const SizedBox(height: 10),
            ],
            // Top device usage
            if (topUsage.isNotEmpty) ...[
              const SizedBox(height: 8),
              const Padding(
                padding: EdgeInsets.only(left: 4, bottom: 10),
                child: Text(
                  '今日使用时长 TOP 5',
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w700,
                    color: AppColors.text2,
                  ),
                ),
              ),
              for (final (dev, usage) in topUsage) ...[
                RepaintBoundary(
                  child: _DeviceUsageRow(device: dev, usage: usage),
                ),
                const SizedBox(height: 8),
              ],
            ],
            const SizedBox(height: 20),
          ],
        ),
      ),
    );
  }

  /// Sum parallel time-series lists slot by slot. Assumes each list
  /// is sorted ascending by t and that slots align across rooms
  /// (which the backend guarantees — every room shares the same
  /// 10-min wall-clock index).
  static List<TimePoint> _aggregateCurves(List<List<TimePoint>> curves) {
    if (curves.isEmpty) return const [];
    final byT = <double, double>{};
    for (final curve in curves) {
      for (final p in curve) {
        byT[p.t] = (byT[p.t] ?? 0) + p.v;
      }
    }
    final keys = byT.keys.toList()..sort();
    return [for (final k in keys) TimePoint(k, byT[k]!)];
  }
}

class _BigMetricCard extends StatelessWidget {
  const _BigMetricCard({
    required this.icon,
    required this.label,
    required this.value,
    required this.accent,
    required this.subtitle,
  });
  final IconData icon;
  final String label;
  final String value;
  final Color accent;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    return RepaintBoundary(
      child: ShadowedBox(
        blurRadius: 20,
        cornerRadius: 26,
        color: const Color(0x4D000000),
        offset: const Offset(0, 6),
        child: Container(
          height: 140,
          padding: const EdgeInsets.all(22),
          decoration: BoxDecoration(
            color: AppColors.glassCard,
            borderRadius: BorderRadius.circular(26),
            border: Border.all(color: AppColors.sidebarBorder, width: 1),
          ),
          child: Row(
          children: [
            Container(
              width: 60,
              height: 60,
              decoration: BoxDecoration(
                color: accent.withOpacity(0.18),
                borderRadius: BorderRadius.circular(18),
              ),
              child: Icon(icon, size: 32, color: accent),
            ),
            const SizedBox(width: 18),
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: const TextStyle(
                      fontSize: 13,
                      color: AppColors.text3,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    value,
                    style: const TextStyle(
                      fontSize: 32,
                      fontWeight: FontWeight.w800,
                      color: AppColors.text1,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    subtitle,
                    style: const TextStyle(
                      fontSize: 12,
                      color: AppColors.text4,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
      ),
    );
  }
}

class _EnergyRow extends StatelessWidget {
  const _EnergyRow({
    required this.roomName,
    required this.powerW,
    required this.dailyKwh,
    required this.ratio,
    this.costYuan,
  });
  final String roomName;
  final double powerW;
  final double dailyKwh;
  final double ratio;
  final double? costYuan;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  roomName,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                    color: AppColors.text1,
                  ),
                ),
              ),
              Text(
                '${powerW.toStringAsFixed(0)} W · '
                '${dailyKwh.toStringAsFixed(2)} kWh'
                '${costYuan == null ? '' : ' · ¥${costYuan!.toStringAsFixed(2)}'}',
                style: const TextStyle(
                  fontSize: 13,
                  color: AppColors.text3,
                  fontFeatures: [ui.FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: ratio,
              minHeight: 7,
              backgroundColor: AppColors.separator,
              valueColor: AlwaysStoppedAnimation<Color>(AppColors.purple),
            ),
          ),
        ],
      ),
    );
  }
}

class _DeviceUsageRow extends StatelessWidget {
  const _DeviceUsageRow({required this.device, required this.usage});
  final Device device;
  final DeviceUsageInfo usage;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: AppColors.teal.withOpacity(0.15),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(
              _NotificationBanner._iconFor(
                _FavoriteTile._iconFor(device.type),
              ),
              size: 18,
              color: AppColors.teal,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              device.name,
              style: const TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: AppColors.text1,
              ),
            ),
          ),
          Text(
            usage.label,
            style: const TextStyle(
              fontSize: 14,
              fontWeight: FontWeight.w700,
              color: AppColors.accent,
              fontFeatures: [ui.FontFeature.tabularFigures()],
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _ChartCard — titled wrapper around any chart widget. Keeps the
// Energy/Lockscreen/Home chart styling consistent.
// ---------------------------------------------------------------------------

class _ChartCard extends StatelessWidget {
  const _ChartCard({
    required this.title,
    required this.subtitle,
    required this.child,
    required this.height,
  });
  final String title;
  final String subtitle;
  final Widget child;
  final double height;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 14),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                title,
                style: const TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                  color: AppColors.text1,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  subtitle,
                  style: const TextStyle(
                    fontSize: 11,
                    color: AppColors.text4,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          SizedBox(height: height, child: child),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _TimeSeriesChart — lightweight CustomPaint line chart for a 24h
// sampled series. No external charting dep. Features:
//
//   * smooth cubic bezier line between consecutive points
//   * gradient fill under the line
//   * auto-scaled y-axis with 3 horizontal gridlines + labels
//   * empty-state placeholder when the series has fewer than 2 points
// ---------------------------------------------------------------------------

class _TimeSeriesChart extends StatelessWidget {
  const _TimeSeriesChart({
    required this.points,
    required this.lineColor,
    required this.fillGradient,
    required this.yAxisFormatter,
    this.showPointDot = false,
  });
  final List<TimePoint> points;
  final Color lineColor;
  final List<Color> fillGradient;
  final String Function(double) yAxisFormatter;
  final bool showPointDot;

  @override
  Widget build(BuildContext context) {
    if (points.length < 2) {
      return const Center(
        child: Text(
          '采样中… 请等待数据积累',
          style: TextStyle(fontSize: 12, color: AppColors.text4),
        ),
      );
    }
    return CustomPaint(
      painter: _TimeSeriesPainter(
        points: points,
        lineColor: lineColor,
        fillGradient: fillGradient,
        yAxisFormatter: yAxisFormatter,
        showPointDot: showPointDot,
      ),
      child: const SizedBox.expand(),
    );
  }
}

class _TimeSeriesPainter extends CustomPainter {
  _TimeSeriesPainter({
    required this.points,
    required this.lineColor,
    required this.fillGradient,
    required this.yAxisFormatter,
    required this.showPointDot,
  });
  final List<TimePoint> points;
  final Color lineColor;
  final List<Color> fillGradient;
  final String Function(double) yAxisFormatter;
  final bool showPointDot;

  @override
  void paint(Canvas canvas, Size size) {
    const leftPad = 40.0;
    const rightPad = 8.0;
    const topPad = 6.0;
    const bottomPad = 20.0;
    final chartRect = Rect.fromLTRB(
      leftPad,
      topPad,
      size.width - rightPad,
      size.height - bottomPad,
    );

    // Determine range
    double minV = points.first.v;
    double maxV = points.first.v;
    for (final p in points) {
      if (p.v < minV) minV = p.v;
      if (p.v > maxV) maxV = p.v;
    }
    // Pad the range so lines don't touch the top/bottom.
    final span = (maxV - minV).abs();
    if (span < 1e-3) {
      minV -= 1;
      maxV += 1;
    } else {
      final padV = span * 0.15;
      minV = (minV - padV).clamp(0, double.infinity);
      maxV = maxV + padV;
    }
    final tMin = points.first.t;
    final tMax = points.last.t;
    final tSpan = (tMax - tMin).abs() < 1e-6 ? 1.0 : (tMax - tMin);

    // Horizontal gridlines + labels (3 of them)
    final gridPaint = Paint()
      ..color = AppColors.separator.withOpacity(0.5)
      ..strokeWidth = 1.0
      ..style = PaintingStyle.stroke;
    const labelStyle = TextStyle(fontSize: 10, color: AppColors.text4);
    for (int i = 0; i <= 3; i++) {
      final frac = i / 3;
      final y = chartRect.bottom - chartRect.height * frac;
      canvas.drawLine(
        Offset(chartRect.left, y),
        Offset(chartRect.right, y),
        gridPaint,
      );
      final v = minV + (maxV - minV) * frac;
      final tp = TextPainter(
        text: TextSpan(text: yAxisFormatter(v), style: labelStyle),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(leftPad - tp.width - 6, y - tp.height / 2));
    }

    // Map each data point to a pixel position.
    List<Offset> offsets = [];
    for (final p in points) {
      final x = chartRect.left +
          chartRect.width * ((p.t - tMin) / tSpan);
      final y = chartRect.bottom -
          chartRect.height * ((p.v - minV) / (maxV - minV));
      offsets.add(Offset(x, y));
    }

    // Build a smooth path using cubic bezier between consecutive points.
    final linePath = Path()..moveTo(offsets.first.dx, offsets.first.dy);
    for (int i = 1; i < offsets.length; i++) {
      final p0 = offsets[i - 1];
      final p1 = offsets[i];
      final mid = Offset((p0.dx + p1.dx) / 2, (p0.dy + p1.dy) / 2);
      linePath.quadraticBezierTo(p0.dx, p0.dy, mid.dx, mid.dy);
      if (i == offsets.length - 1) {
        linePath.lineTo(p1.dx, p1.dy);
      }
    }

    // Fill under the curve
    final fillPath = Path.from(linePath)
      ..lineTo(offsets.last.dx, chartRect.bottom)
      ..lineTo(offsets.first.dx, chartRect.bottom)
      ..close();
    final fillPaint = Paint()
      ..shader = LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: fillGradient,
      ).createShader(chartRect);
    canvas.drawPath(fillPath, fillPaint);

    // Stroke the line
    final linePaint = Paint()
      ..color = lineColor
      ..strokeWidth = 2.4
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    canvas.drawPath(linePath, linePaint);

    // Latest-point marker
    if (showPointDot) {
      final dot = Paint()..color = lineColor;
      canvas.drawCircle(offsets.last, 4, dot);
      canvas.drawCircle(
        offsets.last,
        7,
        Paint()..color = lineColor.withOpacity(0.25),
      );
    }

    // X-axis time labels — 4 of them, evenly spaced.
    for (int i = 0; i <= 3; i++) {
      final frac = i / 3;
      final t = tMin + (tMax - tMin) * frac;
      final dt = DateTime.fromMillisecondsSinceEpoch((t * 1000).round());
      final label = '${dt.hour.toString().padLeft(2, '0')}:'
          '${dt.minute.toString().padLeft(2, '0')}';
      final x = chartRect.left + chartRect.width * frac;
      final tp = TextPainter(
        text: TextSpan(text: label, style: labelStyle),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(x - tp.width / 2, chartRect.bottom + 4));
    }
  }

  @override
  bool shouldRepaint(covariant _TimeSeriesPainter old) =>
      old.points != points ||
      old.lineColor != lineColor;
}

// ---------------------------------------------------------------------------
// _AutomationsPage — list of automation rules with per-row toggle.
// ---------------------------------------------------------------------------

class _AutomationsPage extends StatelessWidget {
  const _AutomationsPage({required this.repo});
  final HomeRepository repo;

  IconData _iconFor(String kind) {
    switch (kind) {
      case 'alarm':   return Icons.alarm_outlined;
      case 'motion':  return Icons.directions_run_outlined;
      case 'sunrise': return Icons.wb_twilight_outlined;
      case 'sunset':  return Icons.nightlight_outlined;
      case 'door':    return Icons.sensor_door_outlined;
      case 'temp':    return Icons.thermostat_outlined;
      default:        return Icons.smart_toy_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    final autos = repo.automations;
    final enabledCount = autos.where((a) => a.isEnabled).length;
    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 30, 40, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            '自动化',
            style: TextStyle(
              fontSize: 38,
              fontWeight: FontWeight.w800,
              color: AppColors.text1,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            '$enabledCount / ${autos.length} 条规则已启用',
            style: const TextStyle(fontSize: 15, color: AppColors.text3),
          ),
          const SizedBox(height: 22),
          Expanded(
            child: ListView.separated(
              padding: EdgeInsets.zero,
              itemCount: autos.length,
              separatorBuilder: (_, __) => const SizedBox(height: 12),
              itemBuilder: (_, i) {
                final a = autos[i];
                return _AutomationRow(automation: a, icon: _iconFor(a.icon));
              },
            ),
          ),
        ],
      ),
    );
  }
}

class _AutomationRow extends StatefulWidget {
  const _AutomationRow({required this.automation, required this.icon});
  final Automation automation;
  final IconData icon;

  @override
  State<_AutomationRow> createState() => _AutomationRowState();
}

class _AutomationRowState extends State<_AutomationRow> {
  @override
  void initState() {
    super.initState();
    widget.automation.addListener(_tick);
  }

  @override
  void dispose() {
    widget.automation.removeListener(_tick);
    super.dispose();
  }

  void _tick() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.automation;
    final on = a.isEnabled;
    return Container(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Container(
            width: 52,
            height: 52,
            decoration: BoxDecoration(
              color: on
                  ? AppColors.accent.withOpacity(0.18)
                  : AppColors.pillOff,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Icon(
              widget.icon,
              size: 26,
              color: on ? AppColors.accent : AppColors.text4,
            ),
          ),
          const SizedBox(width: 18),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  a.name,
                  style: TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    color: on ? AppColors.text1 : AppColors.text3,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  a.description,
                  style: const TextStyle(
                    fontSize: 13,
                    color: AppColors.text3,
                    height: 1.35,
                  ),
                ),
                const SizedBox(height: 8),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppColors.pillOff,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    '触发: ${a.trigger}',
                    style: const TextStyle(
                      fontSize: 12,
                      color: AppColors.text2,
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 18),
          Switch.adaptive(
            value: on,
            onChanged: (_) => a.toggle(),
            activeColor: AppColors.accent,
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _SecurityPage — placeholder security / camera panel.
// ---------------------------------------------------------------------------

class _SecurityPage extends StatelessWidget {
  const _SecurityPage({required this.repo, required this.onDeviceTap});
  final HomeRepository repo;
  final ValueChanged<Device> onDeviceTap;

  static const _modes = <({String id, String label, IconData icon, Color color})>[
    (id: 'disarm', label: '撤防', icon: Icons.lock_open_outlined,   color: Color(0xFF8E8E93)),
    (id: 'home',   label: '在家', icon: Icons.home_outlined,        color: Color(0xFF34C759)),
    (id: 'away',   label: '离家', icon: Icons.directions_walk,      color: Color(0xFFFF9500)),
    (id: 'sleep',  label: '睡眠', icon: Icons.nightlight_outlined,  color: Color(0xFFAF52DE)),
  ];

  @override
  Widget build(BuildContext context) {
    final mode = repo.securityMode;
    final motion = repo.recentMotion;
    // Find the smart lock device if seed.py added one.
    Device? lockDevice;
    for (final r in repo.rooms) {
      for (final d in r.devices) {
        if (d.type == 'lock') {
          lockDevice = d;
          break;
        }
      }
      if (lockDevice != null) break;
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 28, 40, 10),
      child: SingleChildScrollView(
        physics: const BouncingScrollPhysics(),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                const Text(
                  '安防中心',
                  style: TextStyle(
                    fontSize: 34,
                    fontWeight: FontWeight.w800,
                    color: AppColors.text1,
                  ),
                ),
                const SizedBox(width: 14),
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Text(
                    _modeDescriptionFor(mode),
                    style: const TextStyle(
                      fontSize: 14,
                      color: AppColors.text3,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 18),
            // Big mode selector — 4 huge pill cards. Each mode tile
            // is RB-wrapped so tapping one and watching its active
            // animation doesn't invalidate the neighbors.
            Row(
              children: [
                for (int i = 0; i < _modes.length; i++) ...[
                  Expanded(
                    child: RepaintBoundary(
                      child: _SecurityModeTile(
                        label: _modes[i].label,
                        icon: _modes[i].icon,
                        color: _modes[i].color,
                        active: mode == _modes[i].id,
                        onTap: () => repo.setSecurityMode(_modes[i].id),
                      ),
                    ),
                  ),
                  if (i < _modes.length - 1) const SizedBox(width: 12),
                ],
              ],
            ),
            const SizedBox(height: 20),
            // Lock + motion feed row
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // Smart lock card (if seeded)
                if (lockDevice != null)
                  Expanded(
                    flex: 2,
                    child: RepaintBoundary(
                      child: _SmartLockCard(
                        device: lockDevice,
                        onTap: () => onDeviceTap(lockDevice!),
                      ),
                    ),
                  ),
                if (lockDevice != null) const SizedBox(width: 14),
                // Motion event live feed — frequently updates when
                // new motion events arrive, so isolating its raster
                // region stops the lock card next to it from
                // re-rastering on every motion append.
                Expanded(
                  flex: 3,
                  child: RepaintBoundary(
                    child: _MotionFeedCard(events: motion),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 20),
            // Cameras grid
            const Padding(
              padding: EdgeInsets.only(left: 4, bottom: 10),
              child: Text(
                '摄像头',
                style: TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                  color: AppColors.text2,
                ),
              ),
            ),
            GridView.count(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              crossAxisCount: 3,
              mainAxisSpacing: 14,
              crossAxisSpacing: 14,
              childAspectRatio: 1.55,
              padding: EdgeInsets.zero,
              children: const [
                // 客厅 is the real CAM1 on the board — served via
                // `cam-mjpeg.service` (see /opt/cam-stream on the
                // qsm368). Override with:
                //   flutter run --dart-define=CAM_URL=http://host:8090/stream
                _CameraTile(
                  name: '客厅',
                  online: true,
                  mjpegUrl: _camUrl,
                ),
                _CameraTile(name: '门口', online: true),
                _CameraTile(name: '后院', online: false),
                _CameraTile(name: '车库', online: true),
                _CameraTile(name: '侧门', online: true),
                _CameraTile(name: '阳台', online: false),
              ],
            ),
            const SizedBox(height: 20),
          ],
        ),
      ),
    );
  }

  static String _modeDescriptionFor(String mode) {
    switch (mode) {
      case 'disarm':
        return '当前已撤防，所有传感器仅记录不报警';
      case 'home':
        return '在家模式 · 门窗触发即录像，内部移动忽略';
      case 'away':
        return '离家模式 · 任何移动都会触发报警';
      case 'sleep':
        return '睡眠模式 · 外围警戒，夜间起夜不触发';
      default:
        return mode;
    }
  }
}

class _SecurityModeTile extends StatelessWidget {
  const _SecurityModeTile({
    required this.label,
    required this.icon,
    required this.color,
    required this.active,
    required this.onTap,
  });
  final String label;
  final IconData icon;
  final Color color;
  final bool active;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: onTap,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOutCubic,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 18),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(20),
            color: active
                ? color.withOpacity(0.18)
                : AppColors.glassCard,
            border: Border.all(
              color: active
                  ? color.withOpacity(0.55)
                  : AppColors.sidebarBorder,
              width: active ? 2 : 1,
            ),
            boxShadow: active
                ? null
                : null,
          ),
          child: Column(
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: color.withOpacity(active ? 0.28 : 0.15),
                ),
                child: Icon(
                  icon,
                  size: 22,
                  color: active ? color : AppColors.text3,
                ),
              ),
              const SizedBox(height: 10),
              Text(
                label,
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                  color: active ? color : AppColors.text2,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SmartLockCard extends StatelessWidget {
  const _SmartLockCard({required this.device, required this.onTap});
  final Device device;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: device,
      builder: (context, _) {
        // `lock` device: value=0 locked, value=1 unlocked
        final locked = device.value < 0.5;
        final accent =
            locked ? const Color(0xFF34C759) : const Color(0xFFFF3B30);
        return Material(
          color: Colors.transparent,
          child: InkWell(
            borderRadius: BorderRadius.circular(22),
            onTap: onTap,
            child: Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: AppColors.glassCard,
                borderRadius: BorderRadius.circular(22),
                border: Border.all(color: AppColors.sidebarBorder, width: 1),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    '入户门锁',
                    style: TextStyle(
                      fontSize: 13,
                      color: AppColors.text3,
                    ),
                  ),
                  const SizedBox(height: 14),
                  Row(
                    children: [
                      Container(
                        width: 64,
                        height: 64,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: accent.withOpacity(0.18),
                        ),
                        child: Icon(
                          locked ? Icons.lock_outline : Icons.lock_open_outlined,
                          size: 30,
                          color: accent,
                        ),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              locked ? '已上锁' : '已解锁',
                              style: const TextStyle(
                                fontSize: 22,
                                fontWeight: FontWeight.w800,
                                color: AppColors.text1,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              locked ? '轻触解锁' : '轻触重新上锁',
                              style: const TextStyle(
                                fontSize: 12,
                                color: AppColors.text4,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

class _MotionFeedCard extends StatelessWidget {
  const _MotionFeedCard({required this.events});
  final List<MotionEventInfo> events;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(18, 16, 18, 14),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(
                Icons.motion_photos_on_outlined,
                size: 18,
                color: AppColors.warm,
              ),
              const SizedBox(width: 8),
              const Text(
                '近期事件',
                style: TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                  color: AppColors.text1,
                ),
              ),
              const Spacer(),
              Text(
                '${events.length}',
                style: const TextStyle(
                  fontSize: 12,
                  color: AppColors.text3,
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (events.isEmpty)
            const SizedBox(
              height: 82,
              child: Center(
                child: Text(
                  '暂无检测到的移动事件',
                  style: TextStyle(fontSize: 12, color: AppColors.text4),
                ),
              ),
            )
          else
            SizedBox(
              height: 82,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                itemCount: events.take(8).length,
                separatorBuilder: (_, __) => const SizedBox(width: 10),
                itemBuilder: (context, i) => _MotionEventChip(event: events[i]),
              ),
            ),
        ],
      ),
    );
  }
}

class _MotionEventChip extends StatelessWidget {
  const _MotionEventChip({required this.event});
  final MotionEventInfo event;

  @override
  Widget build(BuildContext context) {
    final isDoorbell = event.kind == 'doorbell';
    final color = isDoorbell
        ? const Color(0xFF5B8DEF)
        : const Color(0xFFFF9500);
    final icon = isDoorbell ? Icons.doorbell_outlined : Icons.directions_run;
    final now = DateTime.now();
    final diff = now.difference(event.timestamp);
    String rel;
    if (diff.inSeconds < 30) {
      rel = '刚刚';
    } else if (diff.inMinutes < 1) {
      rel = '${diff.inSeconds}s';
    } else if (diff.inHours < 1) {
      rel = '${diff.inMinutes}分钟前';
    } else {
      rel = '${diff.inHours}小时前';
    }
    return Container(
      width: 150,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: color.withOpacity(0.12),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: color.withOpacity(0.35), width: 1),
      ),
      child: Row(
        children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color.withOpacity(0.22),
            ),
            child: Icon(icon, size: 16, color: color),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  isDoorbell ? '门铃' : event.zone,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: AppColors.text1,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  rel,
                  style: const TextStyle(
                    fontSize: 10,
                    color: AppColors.text3,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CameraTile extends StatelessWidget {
  const _CameraTile({
    required this.name,
    required this.online,
    this.mjpegUrl,
  });
  final String name;
  final bool online;
  /// Optional live stream URL. When set, the tile displays the live
  /// feed via `_MjpegView` and tapping opens a full-screen dialog.
  /// When null, the tile shows a placeholder icon (offline cameras).
  final String? mjpegUrl;

  @override
  Widget build(BuildContext context) {
    final hasLive = mjpegUrl != null && online;
    final content = ClipRRect(
      borderRadius: BorderRadius.circular(18),
      child: Container(
        decoration: BoxDecoration(
          color: online ? const Color(0xFF1F2330) : AppColors.pillOff,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: AppColors.sidebarBorder, width: 1),
        ),
        child: Stack(
          fit: StackFit.expand,
          children: [
            // Live feed or placeholder icon
            if (hasLive)
              _MjpegView(url: mjpegUrl!)
            else
              Center(
                child: Icon(
                  online
                      ? Icons.videocam_outlined
                      : Icons.videocam_off_outlined,
                  size: 42,
                  color: online
                      ? Colors.white.withOpacity(0.75)
                      : AppColors.text4,
                ),
              ),
            // Dark gradient at the bottom so the label + LIVE badge
            // stay readable against any frame content.
            if (hasLive)
              Positioned(
                left: 0,
                right: 0,
                bottom: 0,
                height: 56,
                child: IgnorePointer(
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [
                          Colors.transparent,
                          Colors.black.withOpacity(0.55),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            Positioned(
              left: 12,
              top: 12,
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: (online ? AppColors.green : AppColors.text4)
                      .withOpacity(0.22),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Row(
                  children: [
                    Container(
                      width: 6,
                      height: 6,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: online ? AppColors.green : AppColors.text4,
                      ),
                    ),
                    const SizedBox(width: 4),
                    Text(
                      online ? 'LIVE' : '离线',
                      style: TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                        color: online ? Colors.white : AppColors.text4,
                      ),
                    ),
                  ],
                ),
              ),
            ),
            Positioned(
              left: 12,
              bottom: 10,
              child: Text(
                name,
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w600,
                  color: online ? Colors.white : AppColors.text3,
                ),
              ),
            ),
            // Full-screen hint icon — only when live.
            if (hasLive)
              Positioned(
                right: 10,
                bottom: 10,
                child: Container(
                  padding: const EdgeInsets.all(6),
                  decoration: BoxDecoration(
                    color: Colors.black.withOpacity(0.35),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: const Icon(
                    Icons.open_in_full,
                    size: 14,
                    color: Colors.white,
                  ),
                ),
              ),
          ],
        ),
      ),
    );
    if (!hasLive) return content;
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: () => _showFullScreenCamera(context, name, mjpegUrl!),
        child: content,
      ),
    );
  }

  static Future<void> _showFullScreenCamera(
    BuildContext context, String name, String url,
  ) async {
    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'cam-zoom',
      barrierColor: Colors.black.withOpacity(0.92),
      transitionDuration: const Duration(milliseconds: 220),
      pageBuilder: (_, __, ___) => Material(
        type: MaterialType.transparency,
        child: SafeArea(
          child: _FullScreenCameraDialog(name: name, url: url),
        ),
      ),
      transitionBuilder: (_, animation, __, child) {
        final curved = CurvedAnimation(
          parent: animation,
          curve: Curves.easeOutCubic,
          reverseCurve: Curves.easeInCubic,
        );
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.92, end: 1).animate(curved),
            child: child,
          ),
        );
      },
    );
  }
}

// ---------------------------------------------------------------------------
// _MjpegView — pure-Dart MJPEG-over-HTTP client.
//
// Opens a streaming GET to `url` and parses the multipart/x-mixed-replace
// body by scanning for JPEG SOI/EOI markers (0xFFD8 / 0xFFD9). Each
// complete frame is pushed to local state which re-renders via
// Image.memory, so the widget effectively plays back the server's
// MJPEG stream without any external video plugin.
//
// Auto-reconnects on error with a 2-second backoff. Disposes cleanly
// by cancelling the stream subscription and closing the http client.
// ---------------------------------------------------------------------------

class _MjpegView extends StatefulWidget {
  const _MjpegView({
    required this.url,
    this.fit = BoxFit.cover,
  });
  final String url;
  final BoxFit fit;

  @override
  State<_MjpegView> createState() => _MjpegViewState();
}

class _MjpegViewState extends State<_MjpegView> {
  // Decoded frame — ui.Image lives in Skia land and can be drawn
  // via RawImage with zero per-frame CPU cost. Decoding happens
  // off the main isolate via ui.instantiateImageCodec.
  ui.Image? _image;
  // Decode is single-flighted: if a frame arrives while we're
  // still decoding the previous one, we drop it. This caps
  // worst-case decode load at 1/frame-paint-interval and
  // guarantees the UI never falls behind.
  bool _decoding = false;
  String? _error;
  http.Client? _client;
  StreamSubscription<List<int>>? _sub;
  // Rolling byte accumulator for the HTTP stream. BytesBuilder
  // is O(n) per append (not O(n²)) and lets us emit a single
  // Uint8List per full frame without any intermediate copies.
  BytesBuilder _buffer = BytesBuilder(copy: false);
  bool _disposed = false;
  bool _active = true;  // false when TickerMode says this subtree is muted
  Timer? _reconnectTimer;

  @override
  void initState() {
    super.initState();
    // Kick off the HTTP stream immediately if the widget starts in
    // active mode (the common case). didChangeDependencies handles
    // subsequent TickerMode changes (tab switch / dialog lifecycle).
    if (_active) _connect();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // TickerMode gates the entire subtree's animations; we piggy-
    // back on it to gate the MJPEG HTTP connection. When the
    // Security tab is not the current IndexedStack child,
    // TickerMode.of returns false and we tear down the stream.
    // When it flips back to true we reconnect. Full-screen
    // dialogs also flip this for the tile underneath (the dialog
    // is in a different Overlay so its ticker stays active).
    final wasActive = _active;
    _active = TickerMode.of(context);
    if (_active && !wasActive) {
      _connect();
    } else if (!_active && wasActive) {
      _disconnect('ticker muted');
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _disconnect('dispose');
    _image?.dispose();
    super.dispose();
  }

  void _disconnect(String reason) {
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    _sub?.cancel();
    _sub = null;
    _client?.close();
    _client = null;
    _buffer = BytesBuilder(copy: false);
  }

  Future<void> _connect() async {
    if (_disposed || !_active) return;
    _client?.close();
    _client = http.Client();
    try {
      final req = http.Request('GET', Uri.parse(widget.url));
      req.headers['Accept'] = 'multipart/x-mixed-replace';
      final resp = await _client!.send(req);
      if (resp.statusCode != 200) {
        throw Exception('stream returned ${resp.statusCode}');
      }
      if (mounted && _error != null) {
        setState(() => _error = null);
      }
      _sub = resp.stream.listen(
        _onBytes,
        onDone: _onStreamClosed,
        onError: _onError,
        cancelOnError: true,
      );
    } catch (e) {
      _onError(e);
    }
  }

  void _onBytes(List<int> chunk) {
    _buffer.add(chunk);
    // Materialize the current accumulator once and scan for JPEG
    // markers. `Uint8List.sublistView` gives us a zero-copy window
    // into the underlying buffer, so extracting a frame does NOT
    // allocate. After each successful parse we either keep scanning
    // further in the same Uint8List or stash the tail back into a
    // fresh BytesBuilder.
    var bytes = _buffer.toBytes();
    int cursor = 0;
    while (true) {
      final soi = _findMarker(bytes, cursor, 0xFF, 0xD8);
      if (soi < 0) {
        // No SOI found at all — keep only the last byte in case a
        // lone 0xFF is sitting at the end.
        _resetBufferTail(bytes, bytes.length - 1);
        return;
      }
      final eoi = _findMarker(bytes, soi + 2, 0xFF, 0xD9);
      if (eoi < 0) {
        // Need more data. Save from SOI onwards (discard noise
        // before it).
        _resetBufferTail(bytes, soi);
        return;
      }
      // Frame bytes are [soi .. eoi+2). Zero-copy view.
      final frame = Uint8List.sublistView(bytes, soi, eoi + 2);
      if (!_decoding) {
        _decoding = true;
        _decodeFrame(frame);
      }
      // Skip past this frame and keep scanning for more. There
      // are usually 1-2 full frames per chunk.
      cursor = eoi + 2;
      if (cursor >= bytes.length) {
        _buffer = BytesBuilder(copy: false);
        return;
      }
    }
  }

  /// Reset the accumulator to just `bytes[keepFrom..]` — a cheap
  /// tail-preserving reset that avoids the O(n²) trap from the
  /// old List<int> + removeRange scheme.
  void _resetBufferTail(Uint8List bytes, int keepFrom) {
    keepFrom = keepFrom.clamp(0, bytes.length);
    final tail = Uint8List.sublistView(bytes, keepFrom);
    _buffer = BytesBuilder(copy: false);
    _buffer.add(tail);
  }

  static int _findMarker(Uint8List data, int from, int a, int b) {
    for (int i = from; i < data.length - 1; i++) {
      if (data[i] == a && data[i + 1] == b) return i;
    }
    return -1;
  }

  Future<void> _decodeFrame(Uint8List bytes) async {
    // Copy the bytes off the underlying buffer since BytesBuilder
    // may reuse the storage for the next chunk. This is a single
    // O(n) memcpy, much cheaper than the old scheme.
    final frameCopy = Uint8List.fromList(bytes);
    try {
      // instantiateImageCodec runs the actual JPEG decode on the
      // Flutter engine's IO thread, NOT the dart main isolate.
      // So the UI thread only pays the cost of awaiting + one
      // setState per successful decode.
      final codec = await ui.instantiateImageCodec(frameCopy);
      final info = await codec.getNextFrame();
      codec.dispose();
      if (_disposed) {
        info.image.dispose();
        return;
      }
      final old = _image;
      if (mounted) {
        setState(() => _image = info.image);
      } else {
        info.image.dispose();
      }
      old?.dispose();
    } catch (e) {
      debugPrint('[mjpeg] decode error: $e');
    } finally {
      _decoding = false;
    }
  }

  void _onStreamClosed() {
    if (_disposed) return;
    _scheduleReconnect('stream closed');
  }

  void _onError(Object e) {
    if (_disposed) return;
    _scheduleReconnect(e.toString());
  }

  void _scheduleReconnect(String reason) {
    if (!mounted || _disposed) return;
    debugPrint('[mjpeg] reconnect in 2s: $reason');
    setState(() => _error = reason);
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 2), _connect);
  }

  @override
  Widget build(BuildContext context) {
    if (_image != null) {
      // Single widget, RawImage handles fit internally and pushes
      // the decoded ui.Image to Skia without extra layout passes.
      // Wrapping in RepaintBoundary isolates the per-frame raster
      // region to the camera tile — updates don't invalidate the
      // surrounding cards.
      return RepaintBoundary(
        child: RawImage(
          image: _image,
          fit: widget.fit,
          filterQuality: FilterQuality.low,
        ),
      );
    }
    return Stack(
      alignment: Alignment.center,
      children: [
        const SizedBox.expand(),
        Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 32,
              height: 32,
              child: CircularProgressIndicator(
                strokeWidth: 2.5,
                valueColor: AlwaysStoppedAnimation(Colors.white54),
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: 10),
              const Text(
                '正在连接摄像头…',
                style: TextStyle(fontSize: 12, color: Colors.white70),
              ),
            ],
          ],
        ),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// _FullScreenCameraDialog — tap-to-zoom modal showing a single camera
// at maximum viewport size. Reuses `_MjpegView` internally.
// ---------------------------------------------------------------------------

class _FullScreenCameraDialog extends StatelessWidget {
  const _FullScreenCameraDialog({required this.name, required this.url});
  final String name;
  final String url;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(32),
      child: Center(
        child: AspectRatio(
          aspectRatio: 4 / 3,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(22),
            child: Stack(
              fit: StackFit.expand,
              children: [
                _MjpegView(url: url, fit: BoxFit.contain),
                // Dark gradient header
                Positioned(
                  top: 0,
                  left: 0,
                  right: 0,
                  child: IgnorePointer(
                    child: Container(
                      height: 72,
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                          colors: [
                            Colors.black.withOpacity(0.55),
                            Colors.transparent,
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                Positioned(
                  left: 20,
                  top: 16,
                  child: Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xFF34C759).withOpacity(0.22),
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Row(
                          children: [
                            Container(
                              width: 7,
                              height: 7,
                              decoration: const BoxDecoration(
                                color: Color(0xFF34C759),
                                shape: BoxShape.circle,
                              ),
                            ),
                            const SizedBox(width: 6),
                            const Text(
                              'LIVE',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w800,
                                color: Colors.white,
                                letterSpacing: 1.0,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 12),
                      Text(
                        name,
                        style: const TextStyle(
                          fontSize: 20,
                          fontWeight: FontWeight.w800,
                          color: Colors.white,
                        ),
                      ),
                    ],
                  ),
                ),
                Positioned(
                  right: 16,
                  top: 12,
                  child: Material(
                    color: Colors.transparent,
                    shape: const CircleBorder(),
                    child: InkWell(
                      customBorder: const CircleBorder(),
                      onTap: () => Navigator.of(context).pop(),
                      child: Container(
                        padding: const EdgeInsets.all(8),
                        decoration: BoxDecoration(
                          color: Colors.black.withOpacity(0.45),
                          shape: BoxShape.circle,
                        ),
                        child: const Icon(
                          Icons.close,
                          color: Colors.white,
                          size: 20,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _SettingsPage — screen saver timeout, backend info, about.
// ---------------------------------------------------------------------------

class _SettingsPage extends StatelessWidget {
  const _SettingsPage({
    required this.repo,
    required this.screenSaverSeconds,
    required this.onChangeScreenSaver,
  });

  final HomeRepository repo;
  final int screenSaverSeconds;
  final ValueChanged<int> onChangeScreenSaver;

  static const _presets = [0, 30, 60, 120, 300];

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 30, 40, 10),
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          const Text(
            '设置',
            style: TextStyle(
              fontSize: 38,
              fontWeight: FontWeight.w800,
              color: AppColors.text1,
            ),
          ),
          const SizedBox(height: 4),
          const Text(
            '面板行为 · 连接信息 · 关于',
            style: TextStyle(fontSize: 15, color: AppColors.text3),
          ),
          const SizedBox(height: 22),
          _SettingsSection(
            title: '屏幕保护',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '无触摸后进入屏保的时长。选择"常亮"则不进入屏保。',
                  style: TextStyle(fontSize: 13, color: AppColors.text3),
                ),
                const SizedBox(height: 14),
                Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  children: _presets.map((sec) {
                    final selected = sec == screenSaverSeconds;
                    return ChoiceChip(
                      label: Text(_labelFor(sec)),
                      selected: selected,
                      onSelected: (_) => onChangeScreenSaver(sec),
                      selectedColor: AppColors.accent.withOpacity(0.22),
                      backgroundColor: AppColors.pillOff,
                      labelStyle: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: selected ? AppColors.accent : AppColors.text2,
                      ),
                      side: BorderSide(
                        color: selected
                            ? AppColors.accent
                            : AppColors.sidebarBorder,
                      ),
                    );
                  }).toList(),
                ),
              ],
            ),
          ),
          const SizedBox(height: 18),
          _SettingsSection(
            title: '待办事项',
            child: _TodoList(repo: repo),
          ),
          const SizedBox(height: 18),
          _SettingsSection(
            title: '后端连接',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _KvRow(
                  'WebSocket',
                  repo.isConnected ? '已连接' : '重连中',
                  dot: repo.isConnected ? AppColors.green : AppColors.warm,
                ),
                _KvRow('当前 revision', '${repo.revision}'),
                _KvRow('房间数', '${repo.rooms.length}'),
                _KvRow('场景数', '${repo.scenes.length}'),
                _KvRow('自动化规则', '${repo.automations.length}'),
                if (repo.lastError != null)
                  _KvRow(
                    '最后错误',
                    repo.lastError!,
                    dot: AppColors.warm,
                  ),
              ],
            ),
          ),
          const SizedBox(height: 18),
          _SettingsSection(
            title: '关于',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: const [
                _KvRow('版本', 'v0.3 phase-A / B-ready'),
                _KvRow('显示分辨率', '1280×800 landscape (rotated 90°)'),
                _KvRow('渲染器', 'flutter-pi on Mali G52 via GBM'),
                _KvRow('仓库', 'github.com/stongry/smart_home_ui'),
              ],
            ),
          ),
        ],
      ),
    );
  }

  String _labelFor(int sec) {
    if (sec == 0) return '常亮';
    if (sec < 60) return '$sec 秒';
    return '${sec ~/ 60} 分钟';
  }
}

class _SettingsSection extends StatelessWidget {
  const _SettingsSection({required this.title, required this.child});
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return RepaintBoundary(
      child: Container(
        padding: const EdgeInsets.fromLTRB(22, 20, 22, 22),
        decoration: BoxDecoration(
          color: AppColors.glassCard,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: AppColors.sidebarBorder, width: 1),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: const TextStyle(
                fontSize: 17,
                fontWeight: FontWeight.w700,
                color: AppColors.text1,
              ),
            ),
            const SizedBox(height: 12),
            child,
          ],
        ),
      ),
    );
  }
}

class _KvRow extends StatelessWidget {
  const _KvRow(this.label, this.value, {this.dot});
  final String label;
  final String value;
  final Color? dot;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          SizedBox(
            width: 120,
            child: Text(
              label,
              style: const TextStyle(fontSize: 14, color: AppColors.text3),
            ),
          ),
          if (dot != null)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: Container(
                width: 8,
                height: 8,
                decoration: BoxDecoration(shape: BoxShape.circle, color: dot),
              ),
            ),
          Expanded(
            child: Text(
              value,
              style: const TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: AppColors.text1,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _ScreenSaver — premium always-on-display style lock screen.
//
// Design notes (taking cues from iOS, MIUI, HarmonyOS and Nest Hub ambient):
//   * Time-of-day aware gradient that shifts through dawn / day / sunset /
//     night color palettes — the wallpaper never stays static.
//   * Breathing radial glow painted behind everything, driven by an
//     AnimationController looping 6 s.
//   * Big split clock with a blinking colon (AM/PM flag).
//   * Glass weather hero card with the city's condition icon,
//     temperature, feels-like, and a 3-day forecast strip underneath.
//   * Four compact "hero stat" pills: avg indoor temp, instantaneous
//     power, active devices, outdoor AQI.
//   * Now-playing floating card at the bottom — only when music is
//     actually playing.
//   * Star field overlay at night for extra mood.
//   * "上滑唤醒" hint with a subtle chevron bounce.
// ---------------------------------------------------------------------------

class _ScreenSaver extends StatefulWidget {
  const _ScreenSaver({
    required this.weather,
    required this.rooms,
    required this.roomTelemetryOf,
    required this.nowPlaying,
    required this.repo,
  });

  final Weather? weather;
  final List<Room> rooms;
  final RoomTelemetry Function(String roomId) roomTelemetryOf;
  final NowPlaying? nowPlaying;
  final HomeRepository repo;

  @override
  State<_ScreenSaver> createState() => _ScreenSaverState();
}

class _ScreenSaverState extends State<_ScreenSaver>
    with TickerProviderStateMixin {
  Timer? _clockTimer;
  late final AnimationController _breathCtrl;
  late final AnimationController _colonCtrl;
  late final AnimationController _hintCtrl;
  // Siri-orb pulse: runs a one-shot animation whenever a scene is
  // activated, then rests at idle.
  late final AnimationController _orbPulseCtrl;
  StreamSubscription<String>? _sceneSub;

  @override
  void initState() {
    super.initState();
    // Minute tick — cheaper than listening to every second.
    _clockTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (mounted) setState(() {});
    });
    _breathCtrl = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 6),
    )..repeat(reverse: true);
    _colonCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..repeat(reverse: true);
    _hintCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
    )..repeat(reverse: true);
    _orbPulseCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
      value: 1.0,  // start at resting end so orb is visible
    );
    _sceneSub = widget.repo.sceneActivatedStream.listen((_) {
      if (!mounted) return;
      _orbPulseCtrl.forward(from: 0.0);
    });
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _breathCtrl.dispose();
    _colonCtrl.dispose();
    _hintCtrl.dispose();
    _orbPulseCtrl.dispose();
    _sceneSub?.cancel();
    super.dispose();
  }

  String _two(int n) => n.toString().padLeft(2, '0');
  static const _weekdayCn = ['一', '二', '三', '四', '五', '六', '日'];

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final hour = now.hour;
    final palette = _ScreenSaverPalette.forHour(hour);
    final w = widget.weather;
    final np = widget.nowPlaying;

    // Indoor stats aggregate — shown as hero pills.
    double tempSum = 0;
    int tempCount = 0;
    double powerSum = 0;
    int activeDevices = 0;
    double pmSum = 0;
    for (final r in widget.rooms) {
      final t = widget.roomTelemetryOf(r.id);
      tempSum += t.temperature;
      powerSum += t.powerW;
      pmSum += t.pm25;
      tempCount += 1;
      for (final d in r.devices) {
        if (d.isOn) activeDevices += 1;
      }
    }
    final avgTemp = tempCount == 0 ? 0.0 : tempSum / tempCount;
    final avgPm = tempCount == 0 ? 0.0 : pmSum / tempCount;

    return Stack(
      fit: StackFit.expand,
      children: [
        // 1. Animated background (gradient + breathing glow + optional stars)
        AnimatedBuilder(
          animation: _breathCtrl,
          builder: (context, _) => CustomPaint(
            painter: _ScreenSaverBackgroundPainter(
              palette: palette,
              breath: _breathCtrl.value,
              stars: palette.showStars,
            ),
            child: const SizedBox.expand(),
          ),
        ),
        // 1b. Siri-style pulsing orb in the top-right corner
        Positioned(
          top: 40,
          right: 48,
          child: _SiriOrb(
            pulseCtrl: _orbPulseCtrl,
            breathCtrl: _breathCtrl,
            palette: palette,
          ),
        ),
        // 2. Foreground content
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(56, 42, 56, 36),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _ScreenSaverHeaderRow(
                  date: now,
                  weekdayLabel: '星期${_weekdayCn[now.weekday - 1]}',
                  greeting: _greeting(hour),
                ),
                const SizedBox(height: 10),
                _BriefingCard(
                  weather: w,
                  avgTemp: avgTemp,
                  hour: hour,
                  rooms: widget.rooms,
                ),
                const SizedBox(height: 14),
                // Big split clock with blinking colon
                AnimatedBuilder(
                  animation: _colonCtrl,
                  builder: (context, _) => _ScreenSaverBigClock(
                    hour: _two(now.hour),
                    minute: _two(now.minute),
                    colonOpacity: 0.35 + _colonCtrl.value * 0.65,
                  ),
                ),
                const SizedBox(height: 18),
                // Hero stats row — four glassy pills
                Row(
                  children: [
                    _HeroStatPill(
                      icon: Icons.thermostat,
                      label: '室内均温',
                      value: '${avgTemp.toStringAsFixed(1)}°',
                      tint: palette.accentWarm,
                    ),
                    const SizedBox(width: 12),
                    _HeroStatPill(
                      icon: Icons.bolt,
                      label: '实时功耗',
                      value: '${powerSum.toStringAsFixed(0)} W',
                      tint: palette.accentCool,
                    ),
                    const SizedBox(width: 12),
                    _HeroStatPill(
                      icon: Icons.devices_other_outlined,
                      label: '在线设备',
                      value: '$activeDevices',
                      tint: palette.accentCool,
                    ),
                    const SizedBox(width: 12),
                    _HeroStatPill(
                      icon: Icons.blur_on,
                      label: '室内 PM2.5',
                      value: avgPm.toStringAsFixed(0),
                      tint: palette.accentWarm,
                    ),
                  ],
                ),
                const Spacer(),
                // Weather hero card (big) + forecast strip
                if (w != null)
                  _WeatherHeroCard(
                    weather: w,
                    palette: palette,
                  ),
                const SizedBox(height: 18),
                // Now playing floating card (only when something is playing)
                if (np != null && np.playing)
                  _NowPlayingOverlay(nowPlaying: np),
                if (np != null && np.playing) const SizedBox(height: 14),
                // Wake hint — animated chevron
                Center(
                  child: AnimatedBuilder(
                    animation: _hintCtrl,
                    builder: (context, _) {
                      final t = _hintCtrl.value;
                      return Opacity(
                        opacity: 0.35 + t * 0.35,
                        child: Transform.translate(
                          offset: Offset(0, -4 * t),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: const [
                              Icon(
                                Icons.keyboard_arrow_up_rounded,
                                color: Colors.white,
                                size: 28,
                              ),
                              SizedBox(height: 2),
                              Text(
                                '上滑唤醒',
                                style: TextStyle(
                                  fontSize: 13,
                                  color: Colors.white,
                                  letterSpacing: 1.2,
                                  fontWeight: FontWeight.w500,
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  static String _greeting(int hour) {
    if (hour < 5) return '凌晨';
    if (hour < 11) return '早上好';
    if (hour < 13) return '中午好';
    if (hour < 18) return '下午好';
    if (hour < 22) return '晚上好';
    return '夜深了';
  }
}

// ---- Palette driven by time-of-day ----------------------------------------

class _ScreenSaverPalette {
  const _ScreenSaverPalette({
    required this.bgTop,
    required this.bgMid,
    required this.bgBot,
    required this.glowPrimary,
    required this.glowSecondary,
    required this.accentWarm,
    required this.accentCool,
    required this.showStars,
  });

  final Color bgTop;
  final Color bgMid;
  final Color bgBot;
  final Color glowPrimary;
  final Color glowSecondary;
  final Color accentWarm;
  final Color accentCool;
  final bool showStars;

  static _ScreenSaverPalette forHour(int hour) {
    // Dawn 5-8: indigo fading to rose/gold
    if (hour >= 5 && hour < 8) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF1A1B3A),
        bgMid: Color(0xFF3D2A4F),
        bgBot: Color(0xFFB86A5C),
        glowPrimary: Color(0xFFFFB088),
        glowSecondary: Color(0xFF8A5AA8),
        accentWarm: Color(0xFFFFCBAA),
        accentCool: Color(0xFFC4B4FF),
        showStars: false,
      );
    }
    // Morning 8-11: sky blue → soft cyan
    if (hour >= 8 && hour < 11) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF3E7FBF),
        bgMid: Color(0xFF5FA9D9),
        bgBot: Color(0xFFB6E5F0),
        glowPrimary: Color(0xFFFFF2CC),
        glowSecondary: Color(0xFF7DD3FC),
        accentWarm: Color(0xFFFFD58A),
        accentCool: Color(0xFFBFE6F9),
        showStars: false,
      );
    }
    // Midday 11-14: cerulean → azure
    if (hour >= 11 && hour < 14) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF1E63A8),
        bgMid: Color(0xFF2A8FC8),
        bgBot: Color(0xFF7CC5E7),
        glowPrimary: Color(0xFFFFF9E1),
        glowSecondary: Color(0xFF6AC7EF),
        accentWarm: Color(0xFFFFE08A),
        accentCool: Color(0xFFB9E7FA),
        showStars: false,
      );
    }
    // Afternoon 14-17: gold → peach
    if (hour >= 14 && hour < 17) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF2E5287),
        bgMid: Color(0xFF6B7FB8),
        bgBot: Color(0xFFE0A07E),
        glowPrimary: Color(0xFFFFCE8A),
        glowSecondary: Color(0xFFAA9CE3),
        accentWarm: Color(0xFFFFD099),
        accentCool: Color(0xFFC4D5FF),
        showStars: false,
      );
    }
    // Sunset 17-20: orange → magenta → indigo
    if (hour >= 17 && hour < 20) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF201435),
        bgMid: Color(0xFF703060),
        bgBot: Color(0xFFE26A4A),
        glowPrimary: Color(0xFFFF9A4E),
        glowSecondary: Color(0xFF9A3B7A),
        accentWarm: Color(0xFFFFB98A),
        accentCool: Color(0xFFD09BE3),
        showStars: false,
      );
    }
    // Evening 20-22: indigo → deep purple
    if (hour >= 20 && hour < 22) {
      return const _ScreenSaverPalette(
        bgTop: Color(0xFF0B0D2A),
        bgMid: Color(0xFF1E1747),
        bgBot: Color(0xFF3D1F5A),
        glowPrimary: Color(0xFF8A6BFF),
        glowSecondary: Color(0xFF4A2C7A),
        accentWarm: Color(0xFFFFB85C),
        accentCool: Color(0xFFBFA3FF),
        showStars: true,
      );
    }
    // Night 22-5
    return const _ScreenSaverPalette(
      bgTop: Color(0xFF030510),
      bgMid: Color(0xFF0A0F24),
      bgBot: Color(0xFF141A36),
      glowPrimary: Color(0xFF5B67CC),
      glowSecondary: Color(0xFF1E2855),
      accentWarm: Color(0xFFFFC27A),
      accentCool: Color(0xFFA0B0FF),
      showStars: true,
    );
  }
}

/// Cached star record — x/y are fractions of canvas size, so one
/// list works for any screen resolution. `phase` seeds a twinkle
/// offset so stars don't all pulse together.
class _StarRec {
  const _StarRec(this.xFrac, this.yFrac, this.radius, this.phase);
  final double xFrac;
  final double yFrac;
  final double radius;
  final double phase;
}

/// Lazy class-level cache. The 90-star LCG used to run on every
/// paint() call (60 fps during active screen saver). Now it runs
/// exactly once per process.
List<_StarRec>? _starsCache;

List<_StarRec> _buildStars() {
  int seed = 1337;
  int next() {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed;
  }

  final out = <_StarRec>[];
  for (int i = 0; i < 90; i++) {
    out.add(_StarRec(
      (next() % 10000) / 10000.0,
      (next() % 10000) / 10000.0 * 0.85,
      0.6 + (next() % 18) / 10.0,
      (next() % 100) / 100.0,
    ));
  }
  return out;
}

class _ScreenSaverBackgroundPainter extends CustomPainter {
  _ScreenSaverBackgroundPainter({
    required this.palette,
    required this.breath,
    required this.stars,
  });
  final _ScreenSaverPalette palette;
  final double breath;  // 0..1
  final bool stars;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    // Base vertical gradient
    final bg = Paint()
      ..shader = LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [palette.bgTop, palette.bgMid, palette.bgBot],
        stops: const [0.0, 0.55, 1.0],
      ).createShader(rect);
    canvas.drawRect(rect, bg);

    // Breathing primary glow — upper-left
    final glowR1 = (size.shortestSide * (0.55 + breath * 0.1));
    final glow1 = Paint()
      ..shader = ui.Gradient.radial(
        Offset(size.width * 0.22, size.height * 0.28),
        glowR1,
        [
          palette.glowPrimary.withOpacity(0.55 + breath * 0.15),
          palette.glowPrimary.withOpacity(0.0),
        ],
        const [0.0, 1.0],
      );
    canvas.drawCircle(
      Offset(size.width * 0.22, size.height * 0.28),
      glowR1,
      glow1,
    );

    // Secondary glow — lower-right
    final glowR2 = (size.shortestSide * (0.48 + (1 - breath) * 0.08));
    final glow2 = Paint()
      ..shader = ui.Gradient.radial(
        Offset(size.width * 0.82, size.height * 0.78),
        glowR2,
        [
          palette.glowSecondary.withOpacity(0.6 - breath * 0.1),
          palette.glowSecondary.withOpacity(0.0),
        ],
        const [0.0, 1.0],
      );
    canvas.drawCircle(
      Offset(size.width * 0.82, size.height * 0.78),
      glowR2,
      glow2,
    );

    // Star field at night — deterministic positions cached once
    // per process. Each frame just multiplies the fractional
    // coords by the current canvas size and sets an opacity from
    // phase + breath, so per-frame cost is ~90 drawCircles with
    // no allocations.
    if (stars) {
      final starPaint = Paint();
      final starList = _starsCache ??= _buildStars();
      for (int i = 0; i < starList.length; i++) {
        final s = starList[i];
        final twinkle = (s.phase + breath) % 1.0;
        starPaint.color =
            Colors.white.withOpacity(0.25 + twinkle * 0.55);
        canvas.drawCircle(
          Offset(s.xFrac * size.width, s.yFrac * size.height),
          s.radius,
          starPaint,
        );
      }
    }
  }

  @override
  bool shouldRepaint(covariant _ScreenSaverBackgroundPainter old) =>
      old.breath != breath ||
      old.stars != stars ||
      old.palette.bgTop != palette.bgTop;
}

// ---- Foreground widgets ---------------------------------------------------

class _BriefingCard extends StatelessWidget {
  const _BriefingCard({
    required this.weather,
    required this.avgTemp,
    required this.hour,
    required this.rooms,
  });
  final Weather? weather;
  final double avgTemp;
  final int hour;
  final List<Room> rooms;

  @override
  Widget build(BuildContext context) {
    final highlights = <String>[];
    if (weather != null) {
      highlights.add(
        '${weather!.condition} ${weather!.temperature.toStringAsFixed(0)}°C',
      );
      // Rain-chance hint from the forecast
      for (final day in weather!.forecast) {
        if (day.label == '今天' && day.pop >= 50) {
          highlights.add('今日有雨 ${day.pop}%');
          break;
        }
      }
      highlights.add('室内 ${avgTemp.toStringAsFixed(0)}°C');
      highlights.add(_aqLabel(weather!.aqi));
    }
    final period = _periodLabel(hour);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
      decoration: BoxDecoration(
        color: Colors.white.withOpacity(0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color: Colors.white.withOpacity(0.14),
          width: 1,
        ),
      ),
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: Colors.white.withOpacity(0.14),
            ),
            child: const Icon(
              Icons.auto_awesome_outlined,
              size: 18,
              color: Colors.white,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  '$period · 今日简报',
                  style: TextStyle(
                    fontSize: 11,
                    color: Colors.white.withOpacity(0.6),
                    letterSpacing: 0.5,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  highlights.isEmpty
                      ? '正在加载今日信息…'
                      : highlights.join('  ·  '),
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    color: Colors.white,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  static String _periodLabel(int hour) {
    if (hour < 5) return '凌晨';
    if (hour < 9) return '清晨';
    if (hour < 12) return '上午';
    if (hour < 14) return '正午';
    if (hour < 18) return '下午';
    if (hour < 22) return '傍晚';
    return '深夜';
  }

  static String _aqLabel(int aqi) {
    if (aqi <= 50) return '空气优';
    if (aqi <= 100) return '空气良';
    if (aqi <= 150) return '轻度污染';
    if (aqi <= 200) return '中度污染';
    return '重度污染';
  }
}

class _SiriOrb extends StatelessWidget {
  const _SiriOrb({
    required this.pulseCtrl,
    required this.breathCtrl,
    required this.palette,
  });
  final AnimationController pulseCtrl;
  final AnimationController breathCtrl;
  final _ScreenSaverPalette palette;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: Listenable.merge([pulseCtrl, breathCtrl]),
      builder: (context, _) {
        // Resting state: gentle breath-synced scale (0.95..1.05).
        // Active state: when a scene fires, a one-shot pulse ramps
        // the halo radius up fast then settles.
        final breath = 0.95 + breathCtrl.value * 0.1;
        final pulse = Curves.easeOutCubic.transform(
          1.0 - pulseCtrl.value,
        );
        // pulse = 0 when at rest, 1 right after a scene fires.
        final haloRadius = 36 + pulse * 36;
        final haloOpacity = 0.25 + pulse * 0.45;
        return SizedBox(
          width: 120,
          height: 120,
          child: Stack(
            alignment: Alignment.center,
            children: [
              // Outer halo — grows on pulse
              Container(
                width: haloRadius * 2,
                height: haloRadius * 2,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: RadialGradient(
                    colors: [
                      palette.glowPrimary.withOpacity(haloOpacity),
                      palette.glowPrimary.withOpacity(0),
                    ],
                  ),
                ),
              ),
              // Inner orb — breath-scaled, with gradient shine
              Transform.scale(
                scale: breath,
                child: Container(
                  width: 54,
                  height: 54,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [
                        Colors.white.withOpacity(0.85),
                        palette.glowPrimary.withOpacity(0.55),
                      ],
                    ),
                  ),
                ),
              ),
              // Mic glyph
              Icon(
                Icons.mic_none,
                size: 22,
                color: Colors.white.withOpacity(0.8),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _ScreenSaverHeaderRow extends StatelessWidget {
  const _ScreenSaverHeaderRow({
    required this.date,
    required this.weekdayLabel,
    required this.greeting,
  });
  final DateTime date;
  final String weekdayLabel;
  final String greeting;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        // Greeting badge — glass pill
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            color: Colors.white.withOpacity(0.12),
            borderRadius: BorderRadius.circular(30),
            border: Border.all(
              color: Colors.white.withOpacity(0.22),
              width: 1,
            ),
          ),
          child: Row(
            children: [
              const Icon(Icons.home_outlined, color: Colors.white, size: 16),
              const SizedBox(width: 6),
              Text(
                greeting,
                style: const TextStyle(
                  fontSize: 13,
                  color: Colors.white,
                  fontWeight: FontWeight.w600,
                  letterSpacing: 0.5,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(width: 14),
        Text(
          '${date.month}月${date.day}日 · $weekdayLabel',
          style: TextStyle(
            fontSize: 16,
            color: Colors.white.withOpacity(0.85),
            fontWeight: FontWeight.w500,
          ),
        ),
      ],
    );
  }
}

class _ScreenSaverBigClock extends StatelessWidget {
  const _ScreenSaverBigClock({
    required this.hour,
    required this.minute,
    required this.colonOpacity,
  });
  final String hour;
  final String minute;
  final double colonOpacity;

  @override
  Widget build(BuildContext context) {
    const style = TextStyle(
      fontSize: 196,
      height: 0.92,
      fontWeight: FontWeight.w100,
      color: Colors.white,
      letterSpacing: -6,
      fontFeatures: [ui.FontFeature.tabularFigures()],
    );
    return Row(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Text(hour, style: style),
        // Animated colon — a fat pair of dots in a column
        Padding(
          padding: const EdgeInsets.only(bottom: 42, left: 4, right: 4),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Opacity(
                opacity: colonOpacity,
                child: Container(
                  width: 14,
                  height: 14,
                  decoration: const BoxDecoration(
                    color: Colors.white,
                    shape: BoxShape.circle,
                  ),
                ),
              ),
              const SizedBox(height: 24),
              Opacity(
                opacity: colonOpacity,
                child: Container(
                  width: 14,
                  height: 14,
                  decoration: const BoxDecoration(
                    color: Colors.white,
                    shape: BoxShape.circle,
                  ),
                ),
              ),
            ],
          ),
        ),
        Text(minute, style: style),
      ],
    );
  }
}

class _HeroStatPill extends StatelessWidget {
  const _HeroStatPill({
    required this.icon,
    required this.label,
    required this.value,
    required this.tint,
  });
  final IconData icon;
  final String label;
  final String value;
  final Color tint;

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        decoration: BoxDecoration(
          color: Colors.white.withOpacity(0.10),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(
            color: Colors.white.withOpacity(0.18),
            width: 1,
          ),
        ),
        child: Row(
          children: [
            Container(
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                color: tint.withOpacity(0.22),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Icon(icon, size: 18, color: tint),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: TextStyle(
                      fontSize: 11,
                      color: Colors.white.withOpacity(0.65),
                      letterSpacing: 0.3,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    value,
                    style: const TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.w700,
                      color: Colors.white,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _WeatherHeroCard extends StatelessWidget {
  const _WeatherHeroCard({
    required this.weather,
    required this.palette,
  });
  final Weather weather;
  final _ScreenSaverPalette palette;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(22, 18, 22, 18),
      decoration: BoxDecoration(
        color: Colors.white.withOpacity(0.10),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(
          color: Colors.white.withOpacity(0.18),
          width: 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              // Big condition icon
              Container(
                width: 68,
                height: 68,
                decoration: BoxDecoration(
                  color: palette.accentWarm.withOpacity(0.2),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Icon(
                  _ForecastPill._iconFor(weather.condition),
                  size: 36,
                  color: Colors.white,
                ),
              ),
              const SizedBox(width: 16),
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    weather.condition,
                    style: TextStyle(
                      fontSize: 15,
                      color: Colors.white.withOpacity(0.7),
                      fontWeight: FontWeight.w500,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    '${weather.temperature.toStringAsFixed(0)}°',
                    style: const TextStyle(
                      fontSize: 46,
                      fontWeight: FontWeight.w300,
                      color: Colors.white,
                      height: 1,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                ],
              ),
              const Spacer(),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  _MetaLine(
                    icon: Icons.water_drop_outlined,
                    text: '湿度 ${weather.humidity.toStringAsFixed(0)}%',
                  ),
                  const SizedBox(height: 6),
                  _MetaLine(
                    icon: Icons.air,
                    text: 'AQI ${weather.aqi} ${weather.aqiLabel}',
                  ),
                ],
              ),
            ],
          ),
          if (weather.forecast.isNotEmpty) ...[
            const SizedBox(height: 14),
            Container(
              height: 1,
              color: Colors.white.withOpacity(0.14),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                for (final day in weather.forecast)
                  Expanded(
                    child: _HeroForecastItem(day: day),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class _MetaLine extends StatelessWidget {
  const _MetaLine({required this.icon, required this.text});
  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 14, color: Colors.white.withOpacity(0.7)),
        const SizedBox(width: 6),
        Text(
          text,
          style: TextStyle(
            fontSize: 13,
            color: Colors.white.withOpacity(0.85),
            fontWeight: FontWeight.w500,
          ),
        ),
      ],
    );
  }
}

class _HeroForecastItem extends StatelessWidget {
  const _HeroForecastItem({required this.day});
  final WeatherDay day;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(
          day.label,
          style: TextStyle(
            fontSize: 12,
            color: Colors.white.withOpacity(0.6),
          ),
        ),
        const SizedBox(height: 6),
        Icon(
          _ForecastPill._iconFor(day.condition),
          size: 20,
          color: Colors.white,
        ),
        const SizedBox(height: 6),
        Text(
          '${day.high.toStringAsFixed(0)}° / ${day.low.toStringAsFixed(0)}°',
          style: const TextStyle(
            fontSize: 13,
            color: Colors.white,
            fontWeight: FontWeight.w600,
            fontFeatures: [ui.FontFeature.tabularFigures()],
          ),
        ),
        if (day.pop > 0) ...[
          const SizedBox(height: 2),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                Icons.water_drop_outlined,
                size: 10,
                color: Colors.lightBlueAccent.withOpacity(0.8),
              ),
              const SizedBox(width: 2),
              Text(
                '${day.pop}%',
                style: TextStyle(
                  fontSize: 10,
                  color: Colors.white.withOpacity(0.6),
                ),
              ),
            ],
          ),
        ],
      ],
    );
  }
}

class _NowPlayingOverlay extends StatelessWidget {
  const _NowPlayingOverlay({required this.nowPlaying});
  final NowPlaying nowPlaying;

  @override
  Widget build(BuildContext context) {
    final coverColor = Color(nowPlaying.coverColor);
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: Colors.white.withOpacity(0.10),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: Colors.white.withOpacity(0.18),
          width: 1,
        ),
      ),
      child: Row(
        children: [
          Container(
            width: 46,
            height: 46,
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [
                  coverColor,
                  Color.alphaBlend(
                    Colors.white.withOpacity(0.25),
                    coverColor,
                  ),
                ],
              ),
              borderRadius: BorderRadius.circular(12),
            ),
            child: const Icon(
              Icons.music_note,
              color: Colors.white,
              size: 22,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  nowPlaying.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  nowPlaying.artist,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    color: Colors.white.withOpacity(0.65),
                  ),
                ),
              ],
            ),
          ),
          Container(
            width: 38,
            height: 38,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: Colors.white.withOpacity(0.15),
            ),
            child: const Icon(
              Icons.graphic_eq,
              size: 18,
              color: Colors.white,
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Live sensor strip shown above the device grid in _RoomView. Displays
// room temperature, humidity, instantaneous power draw, and today's
// cumulative kWh. Values update via WebSocket push; the widget uses
// AnimatedSwitcher on the numbers so changes have a small fade.
// ---------------------------------------------------------------------------

class _SensorStrip extends StatelessWidget {
  const _SensorStrip({required this.telemetry});
  final RoomTelemetry telemetry;

  @override
  Widget build(BuildContext context) {
    // Reduced from 8 cards (2 rows) to 4 cards (1 row) to cut
    // ~32 RenderObjects from the Home page's hot path. The dropped
    // metrics (PM2.5 / CO2 / VOC / kWh) are still visible on the
    // Energy page and in the AQ advice bar above this strip.
    return Row(
      children: [
        Expanded(
          child: _SensorCard(
            icon: Icons.thermostat,
            label: '室温',
            value: '${telemetry.temperature.toStringAsFixed(1)}°C',
            accent: AppColors.warm,
          ),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: _SensorCard(
            icon: Icons.water_drop_outlined,
            label: '湿度',
            value: '${telemetry.humidity.toStringAsFixed(0)}%',
            accent: AppColors.teal,
          ),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: _SensorCard(
            icon: Icons.bolt_outlined,
            label: '功耗',
            value: '${telemetry.powerW.toStringAsFixed(0)} W',
            accent: AppColors.purple,
          ),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: _SensorCard(
            icon: Icons.eco_outlined,
            label: '舒适度',
            value: '${telemetry.comfortScore}',
            accent: _aqColor(telemetry.airQualityScore),
          ),
        ),
      ],
    );
  }

  /// Map AQ score 0..500 onto a traffic-light color.
  static Color _aqColor(int score) {
    if (score <= 50) return AppColors.green;
    if (score <= 100) return AppColors.teal;
    if (score <= 150) return AppColors.warm;
    if (score <= 200) return const Color(0xFFFF8C00);
    return const Color(0xFFFF3B30);
  }
}

class _SensorCard extends StatelessWidget {
  const _SensorCard({
    required this.icon,
    required this.label,
    required this.value,
    required this.accent,
  });

  final IconData icon;
  final String label;
  final String value;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    // Shadow is painted via 9-patch texture behind this card —
    // see shadow_cache.dart. Soft shadow is the ORIGINAL design
    // (blur=16) restored after we had to zero it out earlier for
    // perf. The texture is pre-rendered once at app init.
    return RepaintBoundary(
      child: ShadowedBox(
        blurRadius: 16,
        cornerRadius: 18,
        color: const Color(0x40000000),
        offset: const Offset(0, 4),
        child: Container(
          height: 84,
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
          decoration: BoxDecoration(
            color: AppColors.glassCard,
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: AppColors.sidebarBorder, width: 1),
          ),
          child: Row(
          children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                color: accent.withOpacity(0.15),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Icon(icon, size: 22, color: accent),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: const TextStyle(
                      fontSize: 12,
                      color: AppColors.text3,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    value,
                    style: const TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w700,
                      color: AppColors.text1,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Weather line at the bottom of the sidebar — replaces the hardcoded
// "26°C · 58% · AQI 优" with live data from the backend's weather simulator.
// ---------------------------------------------------------------------------

class _WeatherLine extends StatelessWidget {
  const _WeatherLine({required this.weather});
  final Weather? weather;

  @override
  Widget build(BuildContext context) {
    if (weather == null) {
      return const Text(
        '等待天气数据…',
        style: TextStyle(fontSize: 13, color: AppColors.text4),
      );
    }
    final w = weather!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          '${w.condition} · ${w.temperature.toStringAsFixed(0)}°C'
          ' · ${w.humidity.toStringAsFixed(0)}%'
          ' · AQI ${w.aqi} ${w.aqiLabel}',
          style: const TextStyle(fontSize: 12, color: AppColors.text4),
        ),
        if (w.forecast.isNotEmpty) ...[
          const SizedBox(height: 6),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              for (final day in w.forecast) _ForecastPill(day: day),
            ],
          ),
        ],
      ],
    );
  }
}

class _ForecastPill extends StatelessWidget {
  const _ForecastPill({required this.day});
  final WeatherDay day;

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 2),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 6),
          decoration: BoxDecoration(
            color: AppColors.pillOff.withOpacity(0.5),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                day.label,
                style: const TextStyle(fontSize: 10, color: AppColors.text4),
              ),
              const SizedBox(height: 2),
              Icon(
                _iconFor(day.condition),
                size: 14,
                color: _colorFor(day.condition),
              ),
              const SizedBox(height: 2),
              Text(
                '${day.high.toStringAsFixed(0)}°',
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: AppColors.text1,
                  fontFeatures: [ui.FontFeature.tabularFigures()],
                ),
              ),
              Text(
                '${day.low.toStringAsFixed(0)}°',
                style: const TextStyle(
                  fontSize: 10,
                  color: AppColors.text4,
                  fontFeatures: [ui.FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  static IconData _iconFor(String condition) {
    switch (condition) {
      case '晴':
        return Icons.wb_sunny_outlined;
      case '多云':
        return Icons.filter_drama_outlined;
      case '阴':
        return Icons.cloud_outlined;
      case '小雨':
      case '雨':
        return Icons.umbrella_outlined;
      case '雪':
        return Icons.ac_unit;
      default:
        return Icons.wb_cloudy_outlined;
    }
  }

  static Color _colorFor(String condition) {
    switch (condition) {
      case '晴':
        return AppColors.warm;
      case '多云':
      case '阴':
        return AppColors.text3;
      case '小雨':
      case '雨':
      case '雪':
        return AppColors.teal;
      default:
        return AppColors.text3;
    }
  }
}

// ---------------------------------------------------------------------------
// Loading overlay shown while the HomeRepository fetches the initial
// snapshot from the backend (or while it's reconnecting after an error).
// ---------------------------------------------------------------------------

class _LoadingOverlay extends StatelessWidget {
  const _LoadingOverlay({this.error});
  final String? error;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const SizedBox(
            width: 56,
            height: 56,
            child: CircularProgressIndicator(
              strokeWidth: 4,
              valueColor: AlwaysStoppedAnimation(AppColors.accent),
            ),
          ),
          const SizedBox(height: 20),
          const Text(
            '正在连接智能家居',
            style: TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w600,
              color: AppColors.text2,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            error == null
                ? '正在从 Pi 拉取设备状态…'
                : '连接失败，正在重试\n$error',
            textAlign: TextAlign.center,
            style: const TextStyle(
              fontSize: 13,
              color: AppColors.text4,
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _AqAdviceBar — small contextual hint shown above the sensor strip
// when any indoor air-quality metric exceeds a comfort threshold.
// Hidden entirely when the room is 优.
// ---------------------------------------------------------------------------

class _AqAdviceBar extends StatelessWidget {
  const _AqAdviceBar({required this.telemetry});
  final RoomTelemetry telemetry;

  @override
  Widget build(BuildContext context) {
    final advice = _adviceFor(telemetry);
    if (advice == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          color: advice.color.withOpacity(0.12),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: advice.color.withOpacity(0.35), width: 1),
        ),
        child: Row(
          children: [
            Icon(advice.icon, size: 18, color: advice.color),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                advice.message,
                style: TextStyle(
                  fontSize: 13,
                  color: advice.color,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  static _AqAdvice? _adviceFor(RoomTelemetry t) {
    // Priority: CO2 > PM2.5 > VOC. Only the single highest-severity
    // advice is shown to avoid nagging.
    if (t.co2 >= 1200) {
      return _AqAdvice(
        icon: Icons.air,
        color: const Color(0xFFFF3B30),
        message: 'CO₂ ${t.co2.toStringAsFixed(0)} ppm 偏高，建议立刻开窗通风',
      );
    }
    if (t.co2 >= 1000) {
      return _AqAdvice(
        icon: Icons.air_outlined,
        color: const Color(0xFFFF8C00),
        message: 'CO₂ ${t.co2.toStringAsFixed(0)} ppm 略高，注意通风',
      );
    }
    if (t.pm25 >= 55) {
      return _AqAdvice(
        icon: Icons.blur_on,
        color: const Color(0xFFFF3B30),
        message: 'PM2.5 ${t.pm25.toStringAsFixed(0)} μg/m³，建议开启空气净化器',
      );
    }
    if (t.pm25 >= 35) {
      return _AqAdvice(
        icon: Icons.blur_on,
        color: const Color(0xFFFF8C00),
        message: 'PM2.5 ${t.pm25.toStringAsFixed(0)} μg/m³ 轻度污染',
      );
    }
    if (t.voc >= 200) {
      return _AqAdvice(
        icon: Icons.science_outlined,
        color: const Color(0xFFFF8C00),
        message: 'TVOC ${t.voc.toStringAsFixed(0)} 指数偏高，建议通风',
      );
    }
    return null;
  }
}

class _AqAdvice {
  const _AqAdvice({
    required this.icon,
    required this.color,
    required this.message,
  });
  final IconData icon;
  final Color color;
  final String message;
}

// ---------------------------------------------------------------------------
// _NotificationBanner — top-of-screen pop-down that flashes the latest
// activity event for ~4 s. Tapping dismisses immediately.
// ---------------------------------------------------------------------------

class _NotificationBanner extends StatelessWidget {
  const _NotificationBanner({required this.entry, required this.onTap});
  final ActivityEntry? entry;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return AnimatedSlide(
      offset: entry == null ? const Offset(0, -1.4) : Offset.zero,
      duration: const Duration(milliseconds: 320),
      curve: Curves.easeOutCubic,
      child: AnimatedOpacity(
        opacity: entry == null ? 0 : 1,
        duration: const Duration(milliseconds: 260),
        child: Padding(
          padding: const EdgeInsets.only(top: 16, left: 24, right: 60),
          child: Material(
            color: Colors.transparent,
            child: InkWell(
              borderRadius: BorderRadius.circular(18),
              onTap: onTap,
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 14,
                ),
                decoration: BoxDecoration(
                  color: AppColors.glassCard,
                  borderRadius: BorderRadius.circular(18),
                  border: Border.all(color: AppColors.sidebarBorder, width: 1),
                ),
                child: Row(
                  children: [
                    Container(
                      width: 38,
                      height: 38,
                      decoration: BoxDecoration(
                        color: _categoryColor(entry?.category).withOpacity(0.18),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Icon(
                        _iconFor(entry?.icon),
                        size: 20,
                        color: _categoryColor(entry?.category),
                      ),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            entry?.title ?? '',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: 15,
                              fontWeight: FontWeight.w700,
                              color: AppColors.text1,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            entry?.subtitle ?? '',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: 12,
                              color: AppColors.text3,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  static Color _categoryColor(String? category) {
    switch (category) {
      case 'scene':
        return AppColors.accent;
      case 'automation':
        return AppColors.purple;
      case 'device':
        return AppColors.warm;
      case 'system':
      default:
        return AppColors.teal;
    }
  }

  static IconData _iconFor(String? icon) {
    switch (icon) {
      case 'light':
        return Icons.lightbulb_outline;
      case 'ac':
        return Icons.ac_unit;
      case 'tv':
        return Icons.tv_outlined;
      case 'curtain':
        return Icons.blinds_outlined;
      case 'robot':
        return Icons.cleaning_services_outlined;
      case 'humi':
        return Icons.water_drop_outlined;
      case 'fan':
        return Icons.toys_outlined;
      case 'water':
        return Icons.water_outlined;
      case 'speaker':
        return Icons.speaker_outlined;
      case 'scene':
        return Icons.auto_awesome_outlined;
      case 'auto':
        return Icons.smart_toy_outlined;
      case 'music':
        return Icons.music_note_outlined;
      case 'info':
      case 'power':
      default:
        return Icons.bolt_outlined;
    }
  }
}

// ---------------------------------------------------------------------------
// _MusicMiniWidget — sidebar now-playing card with play/pause/next.
// Listens for MusicUpdateEvent via the repository.
// ---------------------------------------------------------------------------

class _MusicMiniWidget extends StatelessWidget {
  const _MusicMiniWidget({
    required this.nowPlaying,
    required this.onCommand,
  });
  final NowPlaying nowPlaying;
  final ValueChanged<String> onCommand;

  @override
  Widget build(BuildContext context) {
    final coverColor = Color(nowPlaying.coverColor);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      child: Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: AppColors.pillOff.withOpacity(0.7),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: AppColors.sidebarBorder, width: 1),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                // Album art placeholder — a rounded square tinted with
                // the track's assigned cover color, plus a music note
                // so it reads as "album art" at a glance.
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [
                        coverColor,
                        Color.alphaBlend(
                          Colors.white.withOpacity(0.25),
                          coverColor,
                        ),
                      ],
                    ),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: const Icon(
                    Icons.music_note,
                    color: Colors.white,
                    size: 20,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        nowPlaying.title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w700,
                          color: AppColors.text1,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        nowPlaying.artist,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          fontSize: 11,
                          color: AppColors.text3,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            // Progress bar — LinearProgressIndicator doesn't give us
            // rounded caps, so we build our own two-layer Container.
            Stack(
              children: [
                Container(
                  height: 4,
                  decoration: BoxDecoration(
                    color: AppColors.separator,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
                FractionallySizedBox(
                  widthFactor: nowPlaying.progress,
                  child: Container(
                    height: 4,
                    decoration: BoxDecoration(
                      color: coverColor,
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Row(
              children: [
                Text(
                  nowPlaying.positionLabel,
                  style: const TextStyle(
                    fontSize: 10,
                    color: AppColors.text4,
                    fontFeatures: [ui.FontFeature.tabularFigures()],
                  ),
                ),
                const Spacer(),
                Text(
                  nowPlaying.durationLabel,
                  style: const TextStyle(
                    fontSize: 10,
                    color: AppColors.text4,
                    fontFeatures: [ui.FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                _MusicButton(
                  icon: Icons.skip_previous,
                  onTap: () => onCommand('prev'),
                ),
                _MusicButton(
                  icon: nowPlaying.playing ? Icons.pause : Icons.play_arrow,
                  primary: true,
                  onTap: () => onCommand('toggle'),
                ),
                _MusicButton(
                  icon: Icons.skip_next,
                  onTap: () => onCommand('next'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _MusicButton extends StatelessWidget {
  const _MusicButton({
    required this.icon,
    required this.onTap,
    this.primary = false,
  });
  final IconData icon;
  final VoidCallback onTap;
  final bool primary;

  @override
  Widget build(BuildContext context) {
    final size = primary ? 34.0 : 28.0;
    return Material(
      color: Colors.transparent,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: Container(
          width: size,
          height: size,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: primary
                ? AppColors.accent.withOpacity(0.22)
                : Colors.transparent,
          ),
          child: Icon(
            icon,
            size: primary ? 20 : 18,
            color: primary ? AppColors.accent : AppColors.text2,
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _FavoritesRow — horizontal row of pinned-device shortcuts shown at
// the top of Home. Taps toggle the device; long-press jumps to its
// containing room and opens the detail dialog.
// ---------------------------------------------------------------------------

class _FavoritesRow extends StatelessWidget {
  const _FavoritesRow({required this.repo, required this.onLongPress});
  final HomeRepository repo;
  final ValueChanged<Device> onLongPress;

  @override
  Widget build(BuildContext context) {
    final favs = repo.favorites;
    return SizedBox(
      height: 72,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: favs.length,
        separatorBuilder: (_, __) => const SizedBox(width: 12),
        itemBuilder: (context, i) {
          final fav = favs[i];
          final dev = repo.findDevice(fav.deviceId);
          if (dev == null) return const SizedBox.shrink();
          return AnimatedBuilder(
            animation: dev,
            builder: (context, _) => _FavoriteTile(
              label: fav.label,
              device: dev,
              onTap: () => dev.toggle(),
              onLongPress: () => onLongPress(dev),
            ),
          );
        },
      ),
    );
  }
}

class _FavoriteTile extends StatelessWidget {
  const _FavoriteTile({
    required this.label,
    required this.device,
    required this.onTap,
    this.onLongPress,
  });
  final String label;
  final Device device;
  final VoidCallback onTap;
  final VoidCallback? onLongPress;

  @override
  Widget build(BuildContext context) {
    final active = device.isOn;
    final accent = active ? AppColors.accent : AppColors.text4;
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        onLongPress: onLongPress,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          width: 154,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            color: active
                ? AppColors.accent.withOpacity(0.12)
                : AppColors.glassCard,
            border: Border.all(
              color: active
                  ? AppColors.accent.withOpacity(0.32)
                  : AppColors.sidebarBorder,
              width: 1,
            ),
            boxShadow: active
                ? null
                : null,
          ),
          child: Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: accent.withOpacity(0.15),
                ),
                child: Icon(
                  _NotificationBanner._iconFor(_iconFor(device.type)),
                  color: accent,
                  size: 18,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      label,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: AppColors.text1,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      device.statusText(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 11,
                        color: active ? AppColors.accent : AppColors.text4,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  // Same string ids used by the backend's `_DEVICE_ICON` map so the
  // favorite tile icon matches the activity-banner icon.
  static String _iconFor(String deviceType) {
    switch (deviceType) {
      case 'light':
      case 'ac':
      case 'tv':
      case 'curtain':
      case 'robot':
      case 'humi':
      case 'fan':
      case 'water':
      case 'speaker':
        return deviceType;
      default:
        return 'power';
    }
  }
}

// ---------------------------------------------------------------------------
// _SceneDetailDialog — shown on long-press of a scene tile. Lists the
// devices this scene will touch and what it'll set them to. Read-only
// in Phase C; Phase D would make it editable.
// ---------------------------------------------------------------------------

class _SceneDetailDialog extends StatelessWidget {
  const _SceneDetailDialog({required this.scene, required this.repo});
  final Scene scene;
  final HomeRepository repo;

  @override
  Widget build(BuildContext context) {
    // Phase C hard-codes the scene action map client-side so the UI
    // can render without extra backend calls. This mirrors
    // seed.scene_actions() on the Python side — keep these in sync
    // when new scenes are added.
    final actions = _sceneActions[scene.id] ?? const <String, Map<String, Object>>{};
    return Container(
      width: 520,
      constraints: const BoxConstraints(maxHeight: 640),
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 48,
                height: 48,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: Color(scene.color).withOpacity(0.22),
                ),
                child: Icon(
                  Icons.auto_awesome_outlined,
                  color: Color(scene.color),
                  size: 24,
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      scene.name,
                      style: const TextStyle(
                        fontSize: 22,
                        fontWeight: FontWeight.w800,
                        color: AppColors.text1,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '${actions.length} 个设备会被触发',
                      style: const TextStyle(
                        fontSize: 13,
                        color: AppColors.text3,
                      ),
                    ),
                  ],
                ),
              ),
              _DialogCloseButton(onPressed: () => Navigator.of(context).maybePop()),
            ],
          ),
          const SizedBox(height: 16),
          const Divider(height: 1, color: AppColors.separator),
          const SizedBox(height: 8),
          Flexible(
            child: actions.isEmpty
                ? const Padding(
                    padding: EdgeInsets.all(24),
                    child: Text(
                      '此场景尚未配置任何动作',
                      style: TextStyle(color: AppColors.text3),
                    ),
                  )
                : ListView(
                    shrinkWrap: true,
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    children: actions.entries.map((e) {
                      final dev = repo.findDevice(e.key);
                      final action = e.value;
                      return _SceneActionRow(
                        deviceName: dev?.name ?? e.key,
                        roomName: _roomNameFor(repo, e.key),
                        action: action,
                      );
                    }).toList(),
                  ),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              style: ElevatedButton.styleFrom(
                backgroundColor: Color(scene.color),
                padding: const EdgeInsets.symmetric(vertical: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
              onPressed: () {
                repo.activateScene(scene.id);
                Navigator.of(context).maybePop();
              },
              child: const Text(
                '立即执行此场景',
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                  color: Colors.white,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  static String _roomNameFor(HomeRepository repo, String deviceId) {
    for (final r in repo.rooms) {
      for (final d in r.devices) {
        if (d.id == deviceId) return r.name;
      }
    }
    return '';
  }
}

// Mirror of seed.scene_actions() on the backend. Keep in sync when
// scenes change.
const Map<String, Map<String, Map<String, Object>>> _sceneActions = {
  'home': {
    'living.main_light': {'on': true, 'value': 90},
    'living.ambient': {'on': true, 'value': 60},
    'living.ac': {'on': true, 'value': 24},
    'living.curtain': {'on': true, 'value': 100},
    'living.tv': {'on': false},
    'bedroom.bedside': {'on': false},
  },
  'away': {
    'living.main_light': {'on': false},
    'living.ambient': {'on': false},
    'living.ac': {'on': false},
    'living.tv': {'on': false},
    'living.curtain': {'on': false, 'value': 0},
    'bedroom.ceiling': {'on': false},
    'bedroom.bedside': {'on': false},
    'bedroom.ac': {'on': false},
    'kitchen.pendant': {'on': false},
    'study.desklamp': {'on': false},
    'study.ac': {'on': false},
  },
  'sleep': {
    'living.main_light': {'on': false},
    'living.ambient': {'on': false},
    'living.tv': {'on': false},
    'bedroom.ceiling': {'on': false},
    'bedroom.bedside': {'on': true, 'value': 15},
    'bedroom.ac': {'on': true, 'value': 26},
    'bedroom.humidifier': {'on': true, 'value': 60},
  },
  'theater': {
    'living.main_light': {'on': true, 'value': 20},
    'living.ambient': {'on': true, 'value': 40},
    'living.tv': {'on': true, 'value': 65},
    'living.curtain': {'on': true, 'value': 0},
  },
};

class _SceneActionRow extends StatelessWidget {
  const _SceneActionRow({
    required this.deviceName,
    required this.roomName,
    required this.action,
  });
  final String deviceName;
  final String roomName;
  final Map<String, Object> action;

  @override
  Widget build(BuildContext context) {
    final on = action['on'] as bool?;
    final value = action['value'];
    final parts = <String>[];
    if (on == true) parts.add('开启');
    if (on == false) parts.add('关闭');
    if (value != null) parts.add('设为 $value');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: const BoxDecoration(
              color: AppColors.accent,
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${roomName.isNotEmpty ? '$roomName · ' : ''}$deviceName',
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    color: AppColors.text1,
                  ),
                ),
                Text(
                  parts.isEmpty ? '保持不变' : parts.join(' · '),
                  style: const TextStyle(fontSize: 12, color: AppColors.text3),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _ActivityTimelineDialog — full list of recent activity events, newest
// first. Rebuilds whenever the repo notifies (new events arrive).
// ---------------------------------------------------------------------------

class _ActivityTimelineDialog extends StatefulWidget {
  const _ActivityTimelineDialog({required this.repo});
  final HomeRepository repo;

  @override
  State<_ActivityTimelineDialog> createState() =>
      _ActivityTimelineDialogState();
}

class _ActivityTimelineDialogState extends State<_ActivityTimelineDialog> {
  // Client-side filter. 'all' shows everything; other values must
  // match ActivityEntry.category exactly.
  String _filter = 'all';

  @override
  void initState() {
    super.initState();
    widget.repo.addListener(_onChanged);
  }

  @override
  void dispose() {
    widget.repo.removeListener(_onChanged);
    super.dispose();
  }

  void _onChanged() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final allActivity = widget.repo.activity;
    final activity = _filter == 'all'
        ? allActivity
        : allActivity.where((e) => e.category == _filter).toList();
    final now = DateTime.now();
    return Container(
      width: 520,
      constraints: const BoxConstraints(maxHeight: 720),
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              const Icon(Icons.history, color: AppColors.accent, size: 24),
              const SizedBox(width: 12),
              const Text(
                '活动记录',
                style: TextStyle(
                  fontSize: 22,
                  fontWeight: FontWeight.w800,
                  color: AppColors.text1,
                ),
              ),
              const Spacer(),
              _DialogCloseButton(onPressed: () => Navigator.of(context).maybePop()),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            _filter == 'all'
                ? '共 ${allActivity.length} 条事件 · 实时更新'
                : '${activity.length} / ${allActivity.length} 条事件',
            style: const TextStyle(fontSize: 13, color: AppColors.text3),
          ),
          const SizedBox(height: 14),
          // Filter chips — tap to narrow the list to a single category.
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final f in const [
                  ('all', '全部'),
                  ('device', '设备'),
                  ('scene', '场景'),
                  ('automation', '自动化'),
                  ('system', '系统'),
                ])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: _FilterChip(
                      label: f.$2,
                      selected: _filter == f.$1,
                      onTap: () => setState(() => _filter = f.$1),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          const Divider(height: 1, color: AppColors.separator),
          const SizedBox(height: 8),
          Flexible(
            child: activity.isEmpty
                ? const Padding(
                    padding: EdgeInsets.all(40),
                    child: Center(
                      child: Text(
                        '暂无活动记录',
                        style: TextStyle(color: AppColors.text3),
                      ),
                    ),
                  )
                : ListView.builder(
                    shrinkWrap: true,
                    itemCount: activity.length,
                    itemBuilder: (context, i) {
                      final e = activity[i];
                      return _ActivityRow(entry: e, now: now);
                    },
                  ),
          ),
        ],
      ),
    );
  }
}

class _FilterChip extends StatelessWidget {
  const _FilterChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(16),
            color: selected
                ? AppColors.accent.withOpacity(0.16)
                : AppColors.pillOff.withOpacity(0.5),
            border: Border.all(
              color: selected
                  ? AppColors.accent.withOpacity(0.42)
                  : AppColors.sidebarBorder,
              width: 1,
            ),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              color: selected ? AppColors.accent : AppColors.text3,
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _TodoList — stateful widget embedded in the Settings page. Shows
// the current todos, lets the user toggle done, add new ones, and
// swipe to delete.
// ---------------------------------------------------------------------------

class _TodoList extends StatefulWidget {
  const _TodoList({required this.repo});
  final HomeRepository repo;

  @override
  State<_TodoList> createState() => _TodoListState();
}

class _TodoListState extends State<_TodoList> {
  final _controller = TextEditingController();

  @override
  void initState() {
    super.initState();
    widget.repo.addListener(_onRepoChanged);
  }

  @override
  void dispose() {
    widget.repo.removeListener(_onRepoChanged);
    _controller.dispose();
    super.dispose();
  }

  void _onRepoChanged() {
    if (mounted) setState(() {});
  }

  void _submit() {
    final text = _controller.text.trim();
    if (text.isEmpty) return;
    widget.repo.addTodo(text);
    _controller.clear();
  }

  @override
  Widget build(BuildContext context) {
    final todos = widget.repo.todos;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Input row
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: _controller,
                style: const TextStyle(
                  fontSize: 14,
                  color: AppColors.text1,
                ),
                decoration: InputDecoration(
                  hintText: '添加新任务…',
                  hintStyle: const TextStyle(
                    fontSize: 14,
                    color: AppColors.text4,
                  ),
                  isDense: true,
                  contentPadding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 12,
                  ),
                  filled: true,
                  fillColor: AppColors.pillOff,
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(12),
                    borderSide: BorderSide.none,
                  ),
                ),
                onSubmitted: (_) => _submit(),
              ),
            ),
            const SizedBox(width: 10),
            Material(
              color: AppColors.accent,
              borderRadius: BorderRadius.circular(12),
              child: InkWell(
                borderRadius: BorderRadius.circular(12),
                onTap: _submit,
                child: const Padding(
                  padding: EdgeInsets.all(12),
                  child: Icon(Icons.add, color: Colors.white, size: 20),
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        // Items
        if (todos.isEmpty)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Text(
              '还没有待办事项',
              style: TextStyle(fontSize: 13, color: AppColors.text4),
            ),
          )
        else
          for (final todo in todos)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                children: [
                  Material(
                    color: Colors.transparent,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(8),
                      onTap: () => widget.repo.toggleTodoDone(todo.id, !todo.done),
                      child: Padding(
                        padding: const EdgeInsets.all(4),
                        child: Container(
                          width: 20,
                          height: 20,
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(6),
                            color: todo.done
                                ? AppColors.accent
                                : Colors.transparent,
                            border: Border.all(
                              color: todo.done
                                  ? AppColors.accent
                                  : AppColors.sidebarBorder,
                              width: 2,
                            ),
                          ),
                          child: todo.done
                              ? const Icon(
                                  Icons.check,
                                  size: 14,
                                  color: Colors.white,
                                )
                              : null,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      todo.text,
                      style: TextStyle(
                        fontSize: 14,
                        color: todo.done ? AppColors.text4 : AppColors.text1,
                        decoration: todo.done
                            ? TextDecoration.lineThrough
                            : null,
                      ),
                    ),
                  ),
                  IconButton(
                    icon: const Icon(
                      Icons.close,
                      size: 16,
                      color: AppColors.text4,
                    ),
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(
                      minWidth: 30, minHeight: 30,
                    ),
                    onPressed: () => widget.repo.deleteTodo(todo.id),
                  ),
                ],
              ),
            ),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// _Ec200uPanel — compact sensor + GPS data from the EC200U module
// via the Pi5 upload_server (:5000/data/latest). Polls every 2s.
// ---------------------------------------------------------------------------

class _Ec200uPanel extends StatelessWidget {
  const _Ec200uPanel({required this.repo});
  final HomeRepository repo;

  @override
  Widget build(BuildContext context) {
    final has = repo.hasSensorData;
    final lat = repo.sensorLat;
    final lon = repo.sensorLon;
    final temp = repo.sensorTemp;
    final humi = repo.sensorHumi;
    final alt = repo.sensorAlt;
    final spd = repo.sensorSpeed;
    final sats = repo.sensorSats;
    final ax = repo.sensorAx;
    final ay = repo.sensorAy;
    final az = repo.sensorAz;
    final ldr = repo.sensorLdr;
    final asr = repo.asrText;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: has
                      ? const Color(0xFF34C759).withOpacity(0.18)
                      : AppColors.text4.withOpacity(0.15),
                ),
                child: Icon(
                  Icons.satellite_alt,
                  size: 18,
                  color: has ? const Color(0xFF34C759) : AppColors.text4,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'EC200U 采集终端',
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w700,
                        color: AppColors.text1,
                      ),
                    ),
                    Text(
                      has ? '数据接收中' : '等待数据...',
                      style: TextStyle(
                        fontSize: 11,
                        color: has ? AppColors.text3 : AppColors.text4,
                      ),
                    ),
                  ],
                ),
              ),
              if (asr != null && asr.isNotEmpty)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 3,
                  ),
                  decoration: BoxDecoration(
                    color: AppColors.warm.withOpacity(0.18),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.mic, size: 12, color: AppColors.warm),
                      const SizedBox(width: 4),
                      Text(
                        asr.length > 12 ? '${asr.substring(0, 12)}...' : asr,
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w600,
                          color: AppColors.warm,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
          if (has) ...[
            const SizedBox(height: 12),
            // GPS row
            if (lat != null && lon != null)
              _SensorRow(
                icon: Icons.location_on,
                color: const Color(0xFF34C759),
                label: '${lat.toStringAsFixed(5)}N, ${lon.toStringAsFixed(5)}E',
                trailing: sats != null ? '${sats}星' : null,
              ),
            if (alt != null || spd != null)
              _SensorRow(
                icon: Icons.terrain,
                color: AppColors.teal,
                label: '${alt?.toStringAsFixed(0) ?? "-"}m'
                    '  ${spd?.toStringAsFixed(1) ?? "-"} km/h',
              ),
            // Environment
            if (temp != null || humi != null)
              _SensorRow(
                icon: Icons.thermostat,
                color: AppColors.warm,
                label: '${temp?.toStringAsFixed(1) ?? "-"}°C'
                    '  ${humi?.toStringAsFixed(0) ?? "-"}%',
                trailing: 'LDR:$ldr',
              ),
            // Accelerometer
            _SensorRow(
              icon: Icons.vibration,
              color: const Color(0xFF5B8DEF),
              label: 'X${ax.toStringAsFixed(1)}'
                  ' Y${ay.toStringAsFixed(1)}'
                  ' Z${az.toStringAsFixed(1)}',
            ),
          ],
        ],
      ),
    );
  }
}

class _SensorRow extends StatelessWidget {
  const _SensorRow({
    required this.icon,
    required this.color,
    required this.label,
    this.trailing,
  });
  final IconData icon;
  final Color color;
  final String label;
  final String? trailing;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Icon(icon, size: 14, color: color),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              label,
              style: const TextStyle(
                fontSize: 12,
                color: AppColors.text1,
                fontFeatures: [ui.FontFeature.tabularFigures()],
              ),
            ),
          ),
          if (trailing != null)
            Text(
              trailing!,
              style: const TextStyle(
                fontSize: 10,
                color: AppColors.text4,
              ),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _BleDetailDialog — full BLE device panel with message history,
// connection status, and command input field.
// ---------------------------------------------------------------------------

class _BleDetailDialog extends StatefulWidget {
  const _BleDetailDialog({required this.repo});
  final HomeRepository repo;

  @override
  State<_BleDetailDialog> createState() => _BleDetailDialogState();
}

class _BleDetailDialogState extends State<_BleDetailDialog> {
  final _cmdController = TextEditingController();

  @override
  void initState() {
    super.initState();
    widget.repo.addListener(_onChanged);
  }

  @override
  void dispose() {
    widget.repo.removeListener(_onChanged);
    _cmdController.dispose();
    super.dispose();
  }

  void _onChanged() {
    if (mounted) setState(() {});
  }

  void _sendCommand() {
    final cmd = _cmdController.text.trim();
    if (cmd.isEmpty) return;
    widget.repo.sendBleCommand(cmd);
    _cmdController.clear();
  }

  @override
  Widget build(BuildContext context) {
    final connected = widget.repo.bleConnected;
    final messages = widget.repo.bleMessages;
    final accent = connected
        ? const Color(0xFF5B8DEF)
        : AppColors.text4;

    return Container(
      width: 520,
      constraints: const BoxConstraints(maxHeight: 640),
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.5),
            blurRadius: 10,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Header
          Row(
            children: [
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: accent.withOpacity(0.18),
                ),
                child: Icon(Icons.bluetooth, color: accent, size: 24),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'FCM360-SH',
                      style: TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.w800,
                        color: AppColors.text1,
                      ),
                    ),
                    Row(
                      children: [
                        Container(
                          width: 8,
                          height: 8,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: connected
                                ? AppColors.green
                                : AppColors.text4,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          connected ? 'BLE 已连接' : '离线 · 自动重连中',
                          style: TextStyle(
                            fontSize: 12,
                            color: connected
                                ? AppColors.text3
                                : AppColors.warm,
                          ),
                        ),
                        const Spacer(),
                        Text(
                          'RX:${widget.repo.bleRxCount}  TX:${widget.repo.bleTxCount}',
                          style: const TextStyle(
                            fontSize: 11,
                            color: AppColors.text4,
                            fontFeatures: [ui.FontFeature.tabularFigures()],
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              _DialogCloseButton(
                onPressed: () => Navigator.of(context).pop(),
              ),
            ],
          ),
          const SizedBox(height: 16),
          const Divider(height: 1, color: AppColors.separator),
          const SizedBox(height: 8),
          // Message history
          const Text(
            '消息记录',
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.w700,
              color: AppColors.text2,
            ),
          ),
          const SizedBox(height: 8),
          Flexible(
            child: messages.isEmpty
                ? const SizedBox(
                    height: 80,
                    child: Center(
                      child: Text(
                        '暂无消息',
                        style: TextStyle(
                          fontSize: 12, color: AppColors.text4),
                      ),
                    ),
                  )
                : ListView.builder(
                    shrinkWrap: true,
                    reverse: true,
                    itemCount: messages.length,
                    itemBuilder: (context, i) {
                      final msg = messages[messages.length - 1 - i];
                      final data = msg['data']?.toString() ?? '';
                      final ts = msg['ts'];
                      String timeLabel = '';
                      if (ts is num) {
                        final dt = DateTime.fromMillisecondsSinceEpoch(
                          (ts * 1000).round(),
                        );
                        timeLabel =
                            '${dt.hour.toString().padLeft(2, '0')}:'
                            '${dt.minute.toString().padLeft(2, '0')}:'
                            '${dt.second.toString().padLeft(2, '0')}';
                      }
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 3),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Icon(
                              Icons.arrow_downward,
                              size: 14,
                              color: accent.withOpacity(0.6),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                data,
                                style: const TextStyle(
                                  fontSize: 12,
                                  fontFamily: 'monospace',
                                  color: AppColors.text1,
                                ),
                              ),
                            ),
                            Text(
                              timeLabel,
                              style: const TextStyle(
                                fontSize: 10,
                                color: AppColors.text4,
                                fontFeatures: [
                                  ui.FontFeature.tabularFigures()
                                ],
                              ),
                            ),
                          ],
                        ),
                      );
                    },
                  ),
          ),
          const SizedBox(height: 12),
          const Divider(height: 1, color: AppColors.separator),
          const SizedBox(height: 12),
          // Command input
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _cmdController,
                  enabled: connected,
                  style: const TextStyle(
                    fontSize: 13,
                    color: AppColors.text1,
                    fontFamily: 'monospace',
                  ),
                  decoration: InputDecoration(
                    hintText: connected
                        ? '输入命令发送到 FCM360...'
                        : 'BLE 未连接',
                    hintStyle: const TextStyle(
                      fontSize: 13,
                      color: AppColors.text4,
                    ),
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 12,
                    ),
                    filled: true,
                    fillColor: AppColors.pillOff,
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none,
                    ),
                  ),
                  onSubmitted: (_) => _sendCommand(),
                ),
              ),
              const SizedBox(width: 10),
              Material(
                color: connected
                    ? const Color(0xFF5B8DEF)
                    : AppColors.text4,
                borderRadius: BorderRadius.circular(12),
                child: InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: connected ? _sendCommand : null,
                  child: const Padding(
                    padding: EdgeInsets.all(12),
                    child: Icon(
                      Icons.send,
                      color: Colors.white,
                      size: 20,
                    ),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          // Quick command buttons
          if (connected)
            Row(
              children: [
                _BleQuickBtn(
                  label: 'PING',
                  onTap: () => widget.repo.sendBleCommand(
                    '{"action":"ping"}',
                  ),
                ),
                const SizedBox(width: 8),
                _BleQuickBtn(
                  label: 'STATUS',
                  onTap: () => widget.repo.sendBleCommand(
                    '{"action":"get_status"}',
                  ),
                ),
                const SizedBox(width: 8),
                _BleQuickBtn(
                  label: 'HELLO',
                  onTap: () => widget.repo.sendBleCommand('hello'),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

class _BleQuickBtn extends StatelessWidget {
  const _BleQuickBtn({required this.label, required this.onTap});
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(10),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(10),
            color: const Color(0xFF5B8DEF).withOpacity(0.12),
            border: Border.all(
              color: const Color(0xFF5B8DEF).withOpacity(0.35),
              width: 1,
            ),
          ),
          child: Text(
            label,
            style: const TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w800,
              color: Color(0xFF5B8DEF),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _BleStatusTile — compact BLE device status in the sidebar. Shows
// connection state, last received data, and a ping button.
// ---------------------------------------------------------------------------

void _showBleDetail(BuildContext context, HomeRepository repo) {
  showGeneralDialog<void>(
    context: context,
    barrierDismissible: true,
    barrierLabel: 'ble-detail',
    barrierColor: AppColors.overlayDark.withOpacity(0.36),
    transitionDuration: const Duration(milliseconds: 200),
    pageBuilder: (_, __, ___) => Material(
      type: MaterialType.transparency,
      child: SafeArea(
        child: Center(child: _BleDetailDialog(repo: repo)),
      ),
    ),
    transitionBuilder: (_, anim, __, child) {
      final curved = CurvedAnimation(
        parent: anim,
        curve: Curves.easeOutCubic,
        reverseCurve: Curves.easeInCubic,
      );
      return FadeTransition(
        opacity: curved,
        child: ScaleTransition(
          scale: Tween<double>(begin: 0.94, end: 1).animate(curved),
          child: child,
        ),
      );
    },
  );
}

class _BleStatusTile extends StatelessWidget {
  const _BleStatusTile({required this.repo});
  final HomeRepository repo;

  @override
  Widget build(BuildContext context) {
    final connected = repo.bleConnected;
    final accent = connected
        ? const Color(0xFF5B8DEF)
        : AppColors.text4;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      child: Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: AppColors.pillOff.withOpacity(0.7),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(
            color: connected
                ? accent.withOpacity(0.35)
                : AppColors.sidebarBorder,
            width: 1,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              children: [
                Container(
                  width: 8,
                  height: 8,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: connected ? AppColors.green : AppColors.text4,
                  ),
                ),
                const SizedBox(width: 6),
                Text(
                  'FCM360',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: connected ? AppColors.text1 : AppColors.text4,
                  ),
                ),
                const Spacer(),
                Text(
                  connected ? 'BLE' : '离线',
                  style: TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w600,
                    color: accent,
                  ),
                ),
              ],
            ),
            if (connected && repo.bleLastData != null) ...[
              const SizedBox(height: 6),
              Text(
                repo.bleLastData!,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 11,
                  color: AppColors.text3,
                  fontFeatures: [ui.FontFeature.tabularFigures()],
                ),
              ),
            ],
            if (connected) ...[
              const SizedBox(height: 6),
              Row(
                children: [
                  Text(
                    'RX:${repo.bleRxCount}',
                    style: const TextStyle(
                      fontSize: 10,
                      color: AppColors.text4,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    'TX:${repo.bleTxCount}',
                    style: const TextStyle(
                      fontSize: 10,
                      color: AppColors.text4,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
                  ),
                  const Spacer(),
                  Material(
                    color: Colors.transparent,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(8),
                      onTap: () => repo.sendBleCommand('{"action":"ping"}'),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 3,
                        ),
                        child: Text(
                          'PING',
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.w800,
                            color: accent,
                          ),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _FamilyStrip — compact horizontal strip of family member avatars
// shown at the bottom of the sidebar, above the music widget. Tap
// a member to toggle their presence (mock for demo purposes — a
// real deploy would wire this to geofencing).
// ---------------------------------------------------------------------------

class _FamilyStrip extends StatelessWidget {
  const _FamilyStrip({required this.members, required this.onTap});
  final List<FamilyMemberInfo> members;
  final ValueChanged<String> onTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          const Padding(
            padding: EdgeInsets.only(left: 2, bottom: 6),
            child: Text(
              '家人',
              style: TextStyle(
                fontSize: 11,
                color: AppColors.text4,
                letterSpacing: 0.5,
              ),
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceEvenly,
            children: [
              for (final m in members)
                Expanded(
                  child: _FamilyAvatar(member: m, onTap: () => onTap(m.id)),
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _FamilyAvatar extends StatelessWidget {
  const _FamilyAvatar({required this.member, required this.onTap});
  final FamilyMemberInfo member;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final color = Color(member.avatarColor);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 2),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: onTap,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Stack(
                clipBehavior: Clip.none,
                alignment: Alignment.center,
                children: [
                  Container(
                    width: 34,
                    height: 34,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [
                          color,
                          Color.alphaBlend(
                            Colors.white.withOpacity(0.3),
                            color,
                          ),
                        ],
                      ),
                      border: Border.all(
                        color: member.present
                            ? AppColors.green
                            : AppColors.text4.withOpacity(0.3),
                        width: 2,
                      ),
                      boxShadow: member.present
                          ? null
                          : null,
                    ),
                    child: Center(
                      child: Text(
                        member.name.characters.first,
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 13,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
                  if (!member.present)
                    Positioned(
                      right: -2,
                      bottom: -2,
                      child: Container(
                        width: 12,
                        height: 12,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: AppColors.text4,
                          border: Border.all(
                            color: AppColors.sidebarBg,
                            width: 2,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 3),
              Text(
                member.name,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontSize: 10,
                  fontWeight: FontWeight.w600,
                  color: member.present ? AppColors.text2 : AppColors.text4,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _LockBigButton — single tap toggles the lock's `value` between 0
// (locked) and 1 (unlocked). Used by _DeviceDetailDialog when the
// device type is 'lock'; replaces the slider + power-row combo.
// ---------------------------------------------------------------------------

class _LockBigButton extends StatelessWidget {
  const _LockBigButton({required this.device});
  final Device device;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: device,
      builder: (context, _) {
        final locked = device.value < 0.5;
        final accent = locked
            ? const Color(0xFF34C759)
            : const Color(0xFFFF3B30);
        return Container(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(22),
            gradient: LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: [
                accent.withOpacity(0.18),
                accent.withOpacity(0.04),
              ],
            ),
            border: Border.all(
              color: accent.withOpacity(0.35),
              width: 1.5,
            ),
          ),
          child: Row(
            children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 260),
                curve: Curves.easeOutCubic,
                width: 72,
                height: 72,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: accent.withOpacity(0.22),
                ),
                child: Icon(
                  locked ? Icons.lock_outline : Icons.lock_open_outlined,
                  size: 36,
                  color: accent,
                ),
              ),
              const SizedBox(width: 18),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      locked ? '已上锁' : '已解锁',
                      style: const TextStyle(
                        fontSize: 24,
                        fontWeight: FontWeight.w800,
                        color: AppColors.text1,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      locked
                          ? '门已锁定,室内外安全'
                          : '警告:门未锁定',
                      style: TextStyle(
                        fontSize: 12,
                        color: accent.withOpacity(0.9),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              SizedBox(
                width: 110,
                child: ElevatedButton(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: accent,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(14),
                    ),
                    elevation: 0,
                  ),
                  onPressed: () =>
                      device.setValue(locked ? 1 : 0, turnOnIfNeeded: true),
                  child: Text(
                    locked ? '解锁' : '上锁',
                    style: const TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

// ---------------------------------------------------------------------------
// _DeviceActionRow — shown at the bottom of the device detail dialog.
// Three action buttons: 今日使用, 倒计时, 高级面板 (only for tv/ac).
// ---------------------------------------------------------------------------

class _DeviceActionRow extends StatelessWidget {
  const _DeviceActionRow({
    required this.device,
    required this.repo,
    required this.accent,
    required this.onOpenAdvanced,
  });
  final Device device;
  final HomeRepository repo;
  final Color accent;
  final ValueChanged<Device> onOpenAdvanced;

  @override
  Widget build(BuildContext context) {
    final usage = repo.usageFor(device.id);
    final timers = repo.timersFor(device.id);
    final hasAdvanced = device.type == 'tv' || device.type == 'ac';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Usage summary strip
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: accent.withOpacity(0.08),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: accent.withOpacity(0.22), width: 1),
          ),
          child: Row(
            children: [
              Icon(Icons.schedule_outlined, size: 16, color: accent),
              const SizedBox(width: 10),
              Text(
                '今日使用',
                style: const TextStyle(
                  fontSize: 12,
                  color: AppColors.text3,
                ),
              ),
              const Spacer(),
              Text(
                usage == null || usage.onSecondsToday < 60
                    ? '—'
                    : usage.label,
                style: TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                  color: accent,
                  fontFeatures: const [ui.FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
        ),
        // Active timer banner (if any)
        if (timers.isNotEmpty) ...[
          const SizedBox(height: 10),
          _ActiveTimerStrip(
            timer: timers.first,
            onCancel: () => repo.cancelTimer(timers.first.id),
          ),
        ],
        const SizedBox(height: 12),
        // Action buttons
        Row(
          children: [
            Expanded(
              child: _DialogActionButton(
                icon: Icons.timer_outlined,
                label: '倒计时',
                accent: accent,
                onTap: () => _showTimerPicker(context),
              ),
            ),
            if (hasAdvanced) ...[
              const SizedBox(width: 10),
              Expanded(
                child: _DialogActionButton(
                  icon: device.type == 'tv'
                      ? Icons.settings_remote
                      : Icons.ac_unit,
                  label: device.type == 'tv' ? '遥控器' : '高级面板',
                  accent: accent,
                  onTap: () => onOpenAdvanced(device),
                ),
              ),
            ],
          ],
        ),
      ],
    );
  }

  void _showTimerPicker(BuildContext context) {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.transparent,
      builder: (ctx) => _TimerPickerSheet(
        device: device,
        accent: accent,
        onPick: (action, duration, label) {
          repo.createTimer(
            deviceId: device.id,
            action: action,
            duration: duration,
            label: label,
          );
          Navigator.of(ctx).pop();
        },
      ),
    );
  }
}

class _ActiveTimerStrip extends StatelessWidget {
  const _ActiveTimerStrip({required this.timer, required this.onCancel});
  final DeviceTimer timer;
  final VoidCallback onCancel;

  @override
  Widget build(BuildContext context) {
    final remaining = timer.remaining(DateTime.now());
    final m = remaining.inMinutes;
    final s = remaining.inSeconds % 60;
    final label = remaining.inHours > 0
        ? '${remaining.inHours}时${m % 60}分'
        : '${m}分${s.toString().padLeft(2, '0')}秒';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: AppColors.accent.withOpacity(0.12),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(
          color: AppColors.accent.withOpacity(0.32),
          width: 1,
        ),
      ),
      child: Row(
        children: [
          const Icon(
            Icons.hourglass_bottom_outlined,
            size: 16,
            color: AppColors.accent,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              '$label 后自动${timer.action == "off" ? "关闭" : "开启"}',
              style: const TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w600,
                color: AppColors.text1,
              ),
            ),
          ),
          TextButton(
            onPressed: onCancel,
            style: TextButton.styleFrom(
              padding:
                  const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
              minimumSize: Size.zero,
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            ),
            child: const Text(
              '取消',
              style: TextStyle(
                fontSize: 12,
                color: AppColors.text3,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _DialogActionButton extends StatelessWidget {
  const _DialogActionButton({
    required this.icon,
    required this.label,
    required this.accent,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 14),
          decoration: BoxDecoration(
            color: accent.withOpacity(0.12),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: accent.withOpacity(0.32), width: 1),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 18, color: accent),
              const SizedBox(width: 8),
              Text(
                label,
                style: TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                  color: accent,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _TimerPickerSheet — bottom sheet with preset durations and a toggle
// for "auto-off" vs "auto-on".
// ---------------------------------------------------------------------------

class _TimerPickerSheet extends StatefulWidget {
  const _TimerPickerSheet({
    required this.device,
    required this.accent,
    required this.onPick,
  });
  final Device device;
  final Color accent;
  final void Function(String action, Duration duration, String label) onPick;

  @override
  State<_TimerPickerSheet> createState() => _TimerPickerSheetState();
}

class _TimerPickerSheetState extends State<_TimerPickerSheet> {
  String _action = 'off';
  int _minutes = 30;
  static const _presetMinutes = [5, 10, 15, 30, 60, 120];

  @override
  void initState() {
    super.initState();
    _action = widget.device.isOn ? 'off' : 'on';
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.all(20),
      padding: const EdgeInsets.fromLTRB(22, 20, 22, 22),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '为 ${widget.device.name} 设置倒计时',
            style: const TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w700,
              color: AppColors.text1,
            ),
          ),
          const SizedBox(height: 14),
          // Action toggle
          Row(
            children: [
              Expanded(
                child: _TimerActionToggle(
                  label: '自动关闭',
                  selected: _action == 'off',
                  accent: widget.accent,
                  onTap: () => setState(() => _action = 'off'),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _TimerActionToggle(
                  label: '自动开启',
                  selected: _action == 'on',
                  accent: widget.accent,
                  onTap: () => setState(() => _action = 'on'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          const Text(
            '持续时间',
            style: TextStyle(
              fontSize: 12,
              color: AppColors.text3,
            ),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              for (final m in _presetMinutes)
                _DurationChip(
                  minutes: m,
                  selected: _minutes == m,
                  accent: widget.accent,
                  onTap: () => setState(() => _minutes = m),
                ),
            ],
          ),
          const SizedBox(height: 20),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              style: ElevatedButton.styleFrom(
                backgroundColor: widget.accent,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
                elevation: 0,
              ),
              onPressed: () => widget.onPick(
                _action,
                Duration(minutes: _minutes),
                '$_minutes 分钟',
              ),
              child: Text(
                '$_minutes 分钟后自动${_action == "off" ? "关闭" : "开启"}',
                style: const TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _TimerActionToggle extends StatelessWidget {
  const _TimerActionToggle({
    required this.label,
    required this.selected,
    required this.accent,
    required this.onTap,
  });
  final String label;
  final bool selected;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 12),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            color: selected ? accent.withOpacity(0.18) : AppColors.pillOff,
            border: Border.all(
              color: selected ? accent.withOpacity(0.5) : AppColors.sidebarBorder,
              width: selected ? 2 : 1,
            ),
          ),
          child: Center(
            child: Text(
              label,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w700,
                color: selected ? accent : AppColors.text3,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _DurationChip extends StatelessWidget {
  const _DurationChip({
    required this.minutes,
    required this.selected,
    required this.accent,
    required this.onTap,
  });
  final int minutes;
  final bool selected;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final label = minutes < 60 ? '$minutes 分钟' : '${minutes ~/ 60} 小时';
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            color: selected ? accent.withOpacity(0.18) : AppColors.pillOff,
            border: Border.all(
              color: selected
                  ? accent.withOpacity(0.5)
                  : AppColors.sidebarBorder,
              width: selected ? 2 : 1,
            ),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.w600,
              color: selected ? accent : AppColors.text2,
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _TvRemoteDialog — full-screen TV remote: power, volume, channel,
// 5-way D-pad, menu, back, home, 4 app shortcuts, number pad.
// Purely client-side visual; actions just flip the TV device's
// on/value via standard setOn/setValue.
// ---------------------------------------------------------------------------

class _TvRemoteDialog extends StatelessWidget {
  const _TvRemoteDialog({required this.device});
  final Device device;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: device,
      builder: (context, _) {
        return Container(
          width: 520,
          padding: const EdgeInsets.all(28),
          decoration: BoxDecoration(
            color: AppColors.glassCard,
            borderRadius: BorderRadius.circular(28),
            border: Border.all(color: AppColors.sidebarBorder, width: 1),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Header
              Row(
                children: [
                  Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: AppColors.accent.withOpacity(0.18),
                    ),
                    child: const Icon(
                      Icons.tv_outlined,
                      color: AppColors.accent,
                    ),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          device.name,
                          style: const TextStyle(
                            fontSize: 22,
                            fontWeight: FontWeight.w800,
                            color: AppColors.text1,
                          ),
                        ),
                        Text(
                          device.isOn
                              ? '已开启 · 音量 ${device.value.toInt()}%'
                              : '已关闭',
                          style: const TextStyle(
                            fontSize: 12,
                            color: AppColors.text3,
                          ),
                        ),
                      ],
                    ),
                  ),
                  _DialogCloseButton(
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
              const SizedBox(height: 22),
              // Power row
              Row(
                children: [
                  Expanded(
                    child: _RemoteBigButton(
                      icon: Icons.power_settings_new,
                      label: device.isOn ? '关机' : '开机',
                      color: device.isOn ? const Color(0xFFFF3B30) : AppColors.accent,
                      onTap: () => device.setOn(!device.isOn),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: _RemoteBigButton(
                      icon: Icons.home_outlined,
                      label: '主页',
                      color: AppColors.text3,
                      onTap: () {},
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: _RemoteBigButton(
                      icon: Icons.arrow_back,
                      label: '返回',
                      color: AppColors.text3,
                      onTap: () {},
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 18),
              // D-pad
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _RemoteDpad(
                    onDirection: (_) {},
                    onCenter: () {},
                  ),
                  const SizedBox(width: 20),
                  // Volume + channel stacks
                  Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      _RemoteStackButton(
                        topIcon: Icons.volume_up,
                        bottomIcon: Icons.volume_down,
                        label: '音量',
                        onUp: () => device.setValue(
                          (device.value + 5).clamp(device.min, device.max),
                          turnOnIfNeeded: true,
                        ),
                        onDown: () => device.setValue(
                          (device.value - 5).clamp(device.min, device.max),
                        ),
                      ),
                      const SizedBox(height: 12),
                      _RemoteStackButton(
                        topIcon: Icons.keyboard_arrow_up,
                        bottomIcon: Icons.keyboard_arrow_down,
                        label: '频道',
                        onUp: () {},
                        onDown: () {},
                      ),
                    ],
                  ),
                ],
              ),
              const SizedBox(height: 20),
              // Number pad
              GridView.count(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                crossAxisCount: 3,
                mainAxisSpacing: 8,
                crossAxisSpacing: 8,
                childAspectRatio: 2.4,
                children: [
                  for (final n in [1, 2, 3, 4, 5, 6, 7, 8, 9])
                    _RemoteNumberButton(digit: n, onTap: () {}),
                  _RemoteNumberButton(digit: -1, label: '◀', onTap: () {}),
                  _RemoteNumberButton(digit: 0, onTap: () {}),
                  _RemoteNumberButton(digit: -1, label: '▶', onTap: () {}),
                ],
              ),
              const SizedBox(height: 16),
              // App shortcuts
              Row(
                children: [
                  for (final s in const [
                    ('爱奇艺', Color(0xFFFF5C38)),
                    ('腾讯', Color(0xFF00A4FF)),
                    ('Netflix', Color(0xFFE50914)),
                    ('B 站', Color(0xFF00A1D6)),
                  ])
                    Expanded(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 4),
                        child: _RemoteAppShortcut(
                          label: s.$1,
                          color: s.$2,
                          onTap: () {},
                        ),
                      ),
                    ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }
}

class _RemoteBigButton extends StatelessWidget {
  const _RemoteBigButton({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 14),
          decoration: BoxDecoration(
            color: color.withOpacity(0.14),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: color.withOpacity(0.35), width: 1),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 20, color: color),
              const SizedBox(height: 4),
              Text(
                label,
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: color,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _RemoteDpad extends StatelessWidget {
  const _RemoteDpad({required this.onDirection, required this.onCenter});
  final ValueChanged<String> onDirection;
  final VoidCallback onCenter;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 170,
      height: 170,
      child: Stack(
        alignment: Alignment.center,
        children: [
          Container(
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: AppColors.pillOff,
              border: Border.all(color: AppColors.sidebarBorder, width: 1),
            ),
          ),
          Positioned(top: 12, child: _DpadArrow(icon: Icons.keyboard_arrow_up, onTap: () => onDirection('up'))),
          Positioned(bottom: 12, child: _DpadArrow(icon: Icons.keyboard_arrow_down, onTap: () => onDirection('down'))),
          Positioned(left: 12, child: _DpadArrow(icon: Icons.keyboard_arrow_left, onTap: () => onDirection('left'))),
          Positioned(right: 12, child: _DpadArrow(icon: Icons.keyboard_arrow_right, onTap: () => onDirection('right'))),
          Material(
            color: Colors.transparent,
            shape: const CircleBorder(),
            child: InkWell(
              customBorder: const CircleBorder(),
              onTap: onCenter,
              child: Container(
                width: 58,
                height: 58,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: LinearGradient(
                    colors: [
                      AppColors.accent.withOpacity(0.85),
                      AppColors.accent,
                    ],
                  ),
                ),
                child: const Center(
                  child: Text(
                    'OK',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _DpadArrow extends StatelessWidget {
  const _DpadArrow({required this.icon, required this.onTap});
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(6),
          child: Icon(icon, size: 24, color: AppColors.text2),
        ),
      ),
    );
  }
}

class _RemoteStackButton extends StatelessWidget {
  const _RemoteStackButton({
    required this.topIcon,
    required this.bottomIcon,
    required this.label,
    required this.onUp,
    required this.onDown,
  });
  final IconData topIcon;
  final IconData bottomIcon;
  final String label;
  final VoidCallback onUp;
  final VoidCallback onDown;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 78,
      decoration: BoxDecoration(
        color: AppColors.pillOff,
        borderRadius: BorderRadius.circular(40),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Material(
            color: Colors.transparent,
            child: InkWell(
              borderRadius: const BorderRadius.vertical(
                top: Radius.circular(40),
              ),
              onTap: onUp,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Icon(topIcon, color: AppColors.text2, size: 22),
              ),
            ),
          ),
          Container(
            height: 1,
            color: AppColors.sidebarBorder,
          ),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Text(
              label,
              style: const TextStyle(
                fontSize: 11,
                color: AppColors.text4,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
          Container(
            height: 1,
            color: AppColors.sidebarBorder,
          ),
          Material(
            color: Colors.transparent,
            child: InkWell(
              borderRadius: const BorderRadius.vertical(
                bottom: Radius.circular(40),
              ),
              onTap: onDown,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Icon(bottomIcon, color: AppColors.text2, size: 22),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _RemoteNumberButton extends StatelessWidget {
  const _RemoteNumberButton({
    required this.digit,
    required this.onTap,
    this.label,
  });
  final int digit;
  final String? label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(10),
        onTap: onTap,
        child: Container(
          decoration: BoxDecoration(
            color: AppColors.pillOff,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: AppColors.sidebarBorder, width: 1),
          ),
          child: Center(
            child: Text(
              label ?? '$digit',
              style: const TextStyle(
                fontSize: 18,
                fontWeight: FontWeight.w700,
                color: AppColors.text1,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _RemoteAppShortcut extends StatelessWidget {
  const _RemoteAppShortcut({
    required this.label,
    required this.color,
    required this.onTap,
  });
  final String label;
  final Color color;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(10),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            color: color.withOpacity(0.18),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: color.withOpacity(0.4), width: 1),
          ),
          child: Center(
            child: Text(
              label,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: color,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _AcPanelDialog — advanced AC controls: mode (cool/heat/auto/fan/dry),
// fan speed (auto/1/2/3), target temp slider, swing toggle.
// Just stores the selections in local state for the session; hooking
// them up to a real AC would be a per-device MqttDriver payload tweak.
// ---------------------------------------------------------------------------

class _AcPanelDialog extends StatefulWidget {
  const _AcPanelDialog({required this.device});
  final Device device;

  @override
  State<_AcPanelDialog> createState() => _AcPanelDialogState();
}

class _AcPanelDialogState extends State<_AcPanelDialog> {
  String _mode = 'cool';
  int _fanSpeed = 0;  // 0 = auto
  bool _swing = false;

  static const _modes = <({String id, String label, IconData icon, Color color})>[
    (id: 'cool', label: '制冷', icon: Icons.ac_unit,          color: Color(0xFF5B8DEF)),
    (id: 'heat', label: '制热', icon: Icons.local_fire_department_outlined, color: Color(0xFFFF9500)),
    (id: 'auto', label: '自动', icon: Icons.sync,              color: Color(0xFF34C759)),
    (id: 'fan',  label: '送风', icon: Icons.toys_outlined,     color: Color(0xFF5AC8FA)),
    (id: 'dry',  label: '除湿', icon: Icons.water_drop_outlined, color: Color(0xFFAF52DE)),
  ];

  @override
  Widget build(BuildContext context) {
    final device = widget.device;
    return AnimatedBuilder(
      animation: device,
      builder: (context, _) {
        return Container(
          width: 520,
          padding: const EdgeInsets.all(28),
          decoration: BoxDecoration(
            color: AppColors.glassCard,
            borderRadius: BorderRadius.circular(28),
            border: Border.all(color: AppColors.sidebarBorder, width: 1),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    width: 44,
                    height: 44,
                    decoration: const BoxDecoration(
                      shape: BoxShape.circle,
                      color: Color(0xFF5B8DEF),
                    ),
                    child: const Icon(
                      Icons.ac_unit,
                      color: Colors.white,
                      size: 22,
                    ),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          device.name,
                          style: const TextStyle(
                            fontSize: 22,
                            fontWeight: FontWeight.w800,
                            color: AppColors.text1,
                          ),
                        ),
                        Text(
                          device.isOn
                              ? '已开启 · ${device.value.toStringAsFixed(0)}°C'
                              : '已关闭',
                          style: const TextStyle(
                            fontSize: 12,
                            color: AppColors.text3,
                          ),
                        ),
                      ],
                    ),
                  ),
                  _DialogCloseButton(
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
              const SizedBox(height: 22),
              // Giant target temp display + adjust
              Container(
                padding: const EdgeInsets.symmetric(vertical: 20),
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [
                      const Color(0xFF5B8DEF).withOpacity(0.18),
                      const Color(0xFF5B8DEF).withOpacity(0.04),
                    ],
                  ),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: const Color(0xFF5B8DEF).withOpacity(0.3),
                    width: 1,
                  ),
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                  children: [
                    _TempStepButton(
                      icon: Icons.remove,
                      onTap: () => device.setValue(
                        (device.value - 1).clamp(device.min, device.max),
                        turnOnIfNeeded: true,
                      ),
                    ),
                    Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          '${device.value.toStringAsFixed(0)}°',
                          style: const TextStyle(
                            fontSize: 72,
                            fontWeight: FontWeight.w200,
                            height: 1.0,
                            color: AppColors.text1,
                            fontFeatures: [ui.FontFeature.tabularFigures()],
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '目标温度',
                          style: TextStyle(
                            fontSize: 12,
                            color: AppColors.text3.withOpacity(0.9),
                          ),
                        ),
                      ],
                    ),
                    _TempStepButton(
                      icon: Icons.add,
                      onTap: () => device.setValue(
                        (device.value + 1).clamp(device.min, device.max),
                        turnOnIfNeeded: true,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 18),
              const Text(
                '模式',
                style: TextStyle(fontSize: 12, color: AppColors.text3),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  for (int i = 0; i < _modes.length; i++) ...[
                    Expanded(
                      child: _AcModeChip(
                        icon: _modes[i].icon,
                        label: _modes[i].label,
                        color: _modes[i].color,
                        selected: _mode == _modes[i].id,
                        onTap: () => setState(() => _mode = _modes[i].id),
                      ),
                    ),
                    if (i < _modes.length - 1) const SizedBox(width: 8),
                  ],
                ],
              ),
              const SizedBox(height: 18),
              const Text(
                '风速',
                style: TextStyle(fontSize: 12, color: AppColors.text3),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  for (int i = 0; i <= 3; i++) ...[
                    Expanded(
                      child: _AcFanChip(
                        label: i == 0 ? '自动' : '$i 档',
                        selected: _fanSpeed == i,
                        onTap: () => setState(() => _fanSpeed = i),
                      ),
                    ),
                    if (i < 3) const SizedBox(width: 8),
                  ],
                ],
              ),
              const SizedBox(height: 18),
              Row(
                children: [
                  const Icon(Icons.swap_vert, size: 18, color: AppColors.text3),
                  const SizedBox(width: 8),
                  const Text(
                    '扫风',
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: AppColors.text2,
                    ),
                  ),
                  const Spacer(),
                  Switch(
                    value: _swing,
                    activeColor: const Color(0xFF5B8DEF),
                    onChanged: (v) => setState(() => _swing = v),
                  ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }
}

class _TempStepButton extends StatelessWidget {
  const _TempStepButton({required this.icon, required this.onTap});
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: Container(
          width: 56,
          height: 56,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: Colors.white.withOpacity(0.18),
            border: Border.all(
              color: const Color(0xFF5B8DEF).withOpacity(0.45),
              width: 1.5,
            ),
          ),
          child: Icon(icon, size: 28, color: const Color(0xFF5B8DEF)),
        ),
      ),
    );
  }
}

class _AcModeChip extends StatelessWidget {
  const _AcModeChip({
    required this.icon,
    required this.label,
    required this.color,
    required this.selected,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final Color color;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            color: selected ? color.withOpacity(0.18) : AppColors.pillOff,
            border: Border.all(
              color: selected ? color : AppColors.sidebarBorder,
              width: selected ? 2 : 1,
            ),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                icon,
                size: 18,
                color: selected ? color : AppColors.text3,
              ),
              const SizedBox(height: 2),
              Text(
                label,
                style: TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: selected ? color : AppColors.text3,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AcFanChip extends StatelessWidget {
  const _AcFanChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            color: selected
                ? const Color(0xFF5B8DEF).withOpacity(0.18)
                : AppColors.pillOff,
            border: Border.all(
              color: selected
                  ? const Color(0xFF5B8DEF)
                  : AppColors.sidebarBorder,
              width: selected ? 2 : 1,
            ),
          ),
          child: Center(
            child: Text(
              label,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color:
                    selected ? const Color(0xFF5B8DEF) : AppColors.text3,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// _DoorbellOverlay — full-screen blocking modal shown when the backend
// synthesizes a doorbell event. Auto-dismisses after 15 s (set in
// _SmartHomePageState._onMotionEvent) but can be tapped away earlier.
//
// Uses a pulsing halo behind the doorbell icon to convey urgency,
// plus two big action buttons: 接听 (dismiss) and 开门 (unlock).
// ---------------------------------------------------------------------------

class _DoorbellOverlay extends StatefulWidget {
  const _DoorbellOverlay({
    required this.event,
    required this.onDismiss,
    required this.onUnlock,
  });
  final MotionEventInfo event;
  final VoidCallback onDismiss;
  final VoidCallback onUnlock;

  @override
  State<_DoorbellOverlay> createState() => _DoorbellOverlayState();
}

class _DoorbellOverlayState extends State<_DoorbellOverlay>
    with SingleTickerProviderStateMixin {
  late final AnimationController _pulseCtrl;

  @override
  void initState() {
    super.initState();
    _pulseCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1100),
    )..repeat(reverse: true);
  }

  @override
  void dispose() {
    _pulseCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Positioned.fill(
      child: Material(
        color: Colors.black.withOpacity(0.72),
        child: Center(
          child: Container(
            width: 520,
            padding: const EdgeInsets.all(32),
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [Color(0xFF1C2540), Color(0xFF0F1629)],
              ),
              borderRadius: BorderRadius.circular(28),
              border: Border.all(
                color: const Color(0xFF5B8DEF).withOpacity(0.45),
                width: 2,
              ),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                AnimatedBuilder(
                  animation: _pulseCtrl,
                  builder: (context, _) {
                    final t = _pulseCtrl.value;
                    return SizedBox(
                      width: 160,
                      height: 160,
                      child: Stack(
                        alignment: Alignment.center,
                        children: [
                          Container(
                            width: 140 + t * 28,
                            height: 140 + t * 28,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              color: const Color(0xFF5B8DEF)
                                  .withOpacity(0.18 - t * 0.12),
                            ),
                          ),
                          Container(
                            width: 108,
                            height: 108,
                            decoration: const BoxDecoration(
                              shape: BoxShape.circle,
                              color: Color(0xFF5B8DEF),
                            ),
                            child: const Icon(
                              Icons.doorbell_outlined,
                              size: 54,
                              color: Colors.white,
                            ),
                          ),
                        ],
                      ),
                    );
                  },
                ),
                const SizedBox(height: 20),
                const Text(
                  '门铃响起',
                  style: TextStyle(
                    fontSize: 32,
                    fontWeight: FontWeight.w800,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  '有访客在 ${widget.event.zone} 按铃',
                  style: TextStyle(
                    fontSize: 14,
                    color: Colors.white.withOpacity(0.7),
                  ),
                ),
                const SizedBox(height: 28),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(
                      child: ElevatedButton.icon(
                        onPressed: widget.onDismiss,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.white.withOpacity(0.14),
                          foregroundColor: Colors.white,
                          padding:
                              const EdgeInsets.symmetric(vertical: 18),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                          ),
                          elevation: 0,
                        ),
                        icon: const Icon(Icons.phone_in_talk_outlined),
                        label: const Text(
                          '接听',
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: ElevatedButton.icon(
                        onPressed: widget.onUnlock,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: const Color(0xFF34C759),
                          foregroundColor: Colors.white,
                          padding:
                              const EdgeInsets.symmetric(vertical: 18),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                          ),
                          elevation: 0,
                        ),
                        icon: const Icon(Icons.lock_open_outlined),
                        label: const Text(
                          '开门',
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                TextButton(
                  onPressed: widget.onDismiss,
                  child: Text(
                    '忽略 (15 秒后自动关闭)',
                    style: TextStyle(
                      fontSize: 12,
                      color: Colors.white.withOpacity(0.5),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _ActivityRow extends StatelessWidget {
  const _ActivityRow({required this.entry, required this.now});
  final ActivityEntry entry;
  final DateTime now;

  @override
  Widget build(BuildContext context) {
    final color = _NotificationBanner._categoryColor(entry.category);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: color.withOpacity(0.18),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(
              _NotificationBanner._iconFor(entry.icon),
              size: 16,
              color: color,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  entry.title,
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: AppColors.text1,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  entry.subtitle,
                  style: const TextStyle(
                    fontSize: 12,
                    color: AppColors.text3,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Text(
            entry.relativeTime(now),
            style: const TextStyle(
              fontSize: 11,
              color: AppColors.text4,
            ),
          ),
        ],
      ),
    );
  }
}
