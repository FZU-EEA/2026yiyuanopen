import 'dart:async';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'data.dart';
import 'theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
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

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addTimingsCallback(_handleFrameTimings);
    _repo.addListener(_onRepoChanged);
    _repo.init();
    _activitySub = _repo.activityStream.listen(_onNewActivity);
    _restartIdleTimer();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeTimingsCallback(_handleFrameTimings);
    _idleTimer?.cancel();
    _bannerTimer?.cancel();
    _activitySub?.cancel();
    _repo.removeListener(_onRepoChanged);
    _repo.dispose();
    super.dispose();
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

  void _onRepoChanged() {
    if (!mounted) return;
    // Clamp current room index in case the room list shrank.
    if (_repo.rooms.isNotEmpty && _currentRoom >= _repo.rooms.length) {
      _currentRoom = 0;
    }
    setState(() {});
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
    final rooms = _repo.rooms;
    final scenes = _repo.scenes;
    final ready = _repo.isReady && rooms.isNotEmpty;

    return Scaffold(
      body: Listener(
        behavior: HitTestBehavior.translucent,
        onPointerDown: _onUserInteraction,
        onPointerMove: _onUserInteraction,
        child: Stack(
          fit: StackFit.expand,
          children: [
            const RepaintBoundary(child: _AppBackground()),
            if (!ready)
              _LoadingOverlay(error: _repo.lastError)
            else
              Padding(
                padding: const EdgeInsets.only(bottom: 84),
                child: IndexedStack(
                  index: _currentTab,
                  children: [
                    _HomePage(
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
                    _EnergyPage(repo: _repo),
                    _AutomationsPage(repo: _repo),
                    _SecurityPage(repo: _repo),
                    _SettingsPage(
                      repo: _repo,
                      screenSaverSeconds: _screenSaverTimeoutSeconds,
                      onChangeScreenSaver: _setScreenSaverTimeout,
                    ),
                  ],
                ),
              ),
            if (ready)
              Positioned(
                left: 0,
                right: 0,
                bottom: 0,
                child: _BottomNavBar(
                  currentIndex: _currentTab,
                  onTap: (i) => setState(() => _currentTab = i),
                ),
              ),
            // Notification banner — slides down from top whenever a
            // new activity event arrives. Sits under the screen saver.
            // Left offset skips the fixed sidebar so the banner only
            // covers the content area, never the rooms/scenes column.
            if (ready)
              Positioned(
                top: 0,
                left: AppMetrics.sidebarWidth,
                right: 0,
                child: _NotificationBanner(
                  entry: _banner,
                  onTap: _dismissBanner,
                ),
              ),
            // Screen saver overlay, above everything.
            IgnorePointer(
              ignoring: !_screenSaverActive,
              child: AnimatedOpacity(
                duration: const Duration(milliseconds: 400),
                curve: Curves.easeOut,
                opacity: _screenSaverActive ? 1.0 : 0.0,
                child: _ScreenSaver(
                  weather: _repo.weather,
                  rooms: rooms,
                  roomTelemetryOf: _repo.telemetryFor,
                  nowPlaying: _repo.nowPlaying,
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

  Future<void> _showDeviceDialog(Device device) async {
    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'device-dialog',
      barrierColor: AppColors.overlayDark.withOpacity(0.36),
      transitionDuration: const Duration(milliseconds: 220),
      pageBuilder: (_, __, ___) {
        // showGeneralDialog's pageBuilder builds inside the navigator
        // overlay, which has NO Material ancestor and therefore no
        // DefaultTextStyle from ThemeData. Without this, Text widgets
        // fall back to the engine default font which lacks CJK glyphs
        // and renders Chinese as "?". A transparent Material restores
        // the inherited theme text style.
        return Material(
          type: MaterialType.transparency,
          child: SafeArea(
            child: Center(
              child: _DeviceDetailDialog(
                device: device,
                roomName: _repo.rooms[_currentRoom].name,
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
  });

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
              // Fixed bottom block: music widget, connection indicator,
              // weather line. These have deterministic height so the
              // sidebar never overflows.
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
                    boxShadow: [
                      BoxShadow(
                        color: color.withOpacity(active ? 0.35 : 0.16),
                        blurRadius: 8,
                      ),
                    ],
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
          overlay: Container(
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(AppMetrics.cardRadius),
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: [
                  AppColors.glassHighlight.withOpacity(on ? 0.42 : 0.34),
                  Colors.white.withOpacity(0.05),
                ],
              ),
            ),
          ),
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
  });

  final Device device;
  final String roomName;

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
        shadows: [
          BoxShadow(
            color: Colors.white.withOpacity(0.08),
            blurRadius: 1,
            offset: const Offset(0, 1),
          ),
        ],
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
    final content = Stack(
      children: [
        Positioned.fill(
          child: DecoratedBox(
            decoration: ShapeDecoration(
              color: tint,
              shape: shape,
            ),
          ),
        ),
        if (overlay != null)
          Positioned.fill(
            child: IgnorePointer(child: overlay!),
          ),
        Padding(
          padding: padding,
          child: child,
        ),
      ],
    );

    return DecoratedBox(
      decoration: ShapeDecoration(
        shape: shape,
        shadows: [
          BoxShadow(
            color: shadowColor.withOpacity(0.24),
            blurRadius: 18,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      child: clip
          ? ClipPath(
              clipper: ShapeBorderClipper(shape: shape),
              child: blur
                  ? BackdropFilter(
                      filter: ui.ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                      child: content,
                    )
                  : content,
            )
          : (blur
              ? BackdropFilter(
                  filter: ui.ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                  child: content,
                )
              : content),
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
            boxShadow: [
              BoxShadow(
                color: Color(0x33000000),
                blurRadius: 3,
                offset: Offset(0, 1),
              ),
            ],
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
            rooms: rooms,
            scenes: scenes,
            currentRoom: currentRoom,
            activeScene: activeScene,
            connected: repo.isConnected,
            weather: repo.weather,
            nowPlaying: repo.nowPlaying,
            onRoomTap: onRoomTap,
            onSceneTap: onSceneTap,
            onSceneLongPress: onSceneLongPress,
            onActivityTap: onActivityTap,
            onMusicCommand: onMusicCommand,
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
          boxShadow: [
            BoxShadow(
              color: AppColors.cardShadow.withOpacity(0.35),
              blurRadius: 16,
              offset: const Offset(0, 6),
            ),
          ],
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
    final totalKwh = readings.fold<double>(0, (a, b) => a + b.t.dailyKwh);
    final maxW = readings
        .fold<double>(1.0, (a, b) => b.t.powerW > a ? b.t.powerW : a);

    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 30, 40, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            '能耗概览',
            style: TextStyle(
              fontSize: 38,
              fontWeight: FontWeight.w800,
              color: AppColors.text1,
            ),
          ),
          const SizedBox(height: 4),
          const Text(
            '实时功耗与今日累计用电',
            style: TextStyle(fontSize: 15, color: AppColors.text3),
          ),
          const SizedBox(height: 22),
          // Two big summary cards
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
              const SizedBox(width: 18),
              Expanded(
                child: _BigMetricCard(
                  icon: Icons.stacked_line_chart_outlined,
                  label: '今日累计用电',
                  value: '${totalKwh.toStringAsFixed(2)} kWh',
                  accent: AppColors.green,
                  subtitle: '约 ¥${(totalKwh * 0.6).toStringAsFixed(2)} '
                      '(按 0.6 元/kWh)',
                ),
              ),
            ],
          ),
          const SizedBox(height: 22),
          const Text(
            '各房间功耗',
            style: TextStyle(
              fontSize: 17,
              fontWeight: FontWeight.w700,
              color: AppColors.text2,
            ),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: ListView.separated(
              padding: EdgeInsets.zero,
              itemCount: readings.length,
              separatorBuilder: (_, __) => const SizedBox(height: 12),
              itemBuilder: (_, i) {
                final r = readings[i];
                return _EnergyRow(
                  roomName: r.room.name,
                  powerW: r.t.powerW,
                  dailyKwh: r.t.dailyKwh,
                  ratio: (r.t.powerW / (maxW == 0 ? 1 : maxW))
                      .clamp(0.02, 1.0),
                );
              },
            ),
          ),
        ],
      ),
    );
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
    return Container(
      height: 140,
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(26),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.3),
            blurRadius: 14,
            offset: const Offset(0, 6),
          ),
        ],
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
                AnimatedSwitcher(
                  duration: const Duration(milliseconds: 200),
                  child: Text(
                    value,
                    key: ValueKey(value),
                    style: const TextStyle(
                      fontSize: 32,
                      fontWeight: FontWeight.w800,
                      color: AppColors.text1,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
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
    );
  }
}

class _EnergyRow extends StatelessWidget {
  const _EnergyRow({
    required this.roomName,
    required this.powerW,
    required this.dailyKwh,
    required this.ratio,
  });
  final String roomName;
  final double powerW;
  final double dailyKwh;
  final double ratio;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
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
                    fontSize: 17,
                    fontWeight: FontWeight.w600,
                    color: AppColors.text1,
                  ),
                ),
              ),
              Text(
                '${powerW.toStringAsFixed(0)} W  ·  ${dailyKwh.toStringAsFixed(2)} kWh',
                style: const TextStyle(
                  fontSize: 14,
                  color: AppColors.text3,
                  fontFeatures: [ui.FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: ratio,
              minHeight: 8,
              backgroundColor: AppColors.separator,
              valueColor: AlwaysStoppedAnimation<Color>(AppColors.purple),
            ),
          ),
        ],
      ),
    );
  }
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
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.25),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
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
  const _SecurityPage({required this.repo});
  final HomeRepository repo;

  @override
  Widget build(BuildContext context) {
    // Fake security state derived from device state for a plausible look.
    final allOff = repo.rooms.every(
      (r) => r.devices.every((d) => !d.isOn || d.type == 'curtain'),
    );
    final status = allOff ? '已离家布防' : '在家模式';
    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 30, 40, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            '安防中心',
            style: TextStyle(
              fontSize: 38,
              fontWeight: FontWeight.w800,
              color: AppColors.text1,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            '当前状态: $status',
            style: const TextStyle(fontSize: 15, color: AppColors.text3),
          ),
          const SizedBox(height: 22),
          Row(
            children: [
              Expanded(
                child: _BigMetricCard(
                  icon: Icons.door_front_door_outlined,
                  label: '门窗传感器',
                  value: '4 / 4',
                  accent: AppColors.green,
                  subtitle: '全部关闭',
                ),
              ),
              const SizedBox(width: 18),
              Expanded(
                child: _BigMetricCard(
                  icon: Icons.motion_photos_on_outlined,
                  label: '人体感应',
                  value: '2',
                  accent: AppColors.warm,
                  subtitle: '客厅 · 卧室',
                ),
              ),
            ],
          ),
          const SizedBox(height: 22),
          const Text(
            '摄像头',
            style: TextStyle(
              fontSize: 17,
              fontWeight: FontWeight.w700,
              color: AppColors.text2,
            ),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: GridView.count(
              crossAxisCount: 3,
              mainAxisSpacing: 16,
              crossAxisSpacing: 16,
              childAspectRatio: 1.4,
              padding: EdgeInsets.zero,
              children: const [
                _CameraTile(name: '客厅', online: true),
                _CameraTile(name: '门口', online: true),
                _CameraTile(name: '后院', online: false),
                _CameraTile(name: '车库', online: true),
                _CameraTile(name: '侧门', online: true),
                _CameraTile(name: '阳台', online: false),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CameraTile extends StatelessWidget {
  const _CameraTile({required this.name, required this.online});
  final String name;
  final bool online;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: online ? const Color(0xFF1F2330) : AppColors.pillOff,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
      ),
      child: Stack(
        children: [
          Center(
            child: Icon(
              online ? Icons.videocam_outlined : Icons.videocam_off_outlined,
              size: 42,
              color: online
                  ? Colors.white.withOpacity(0.75)
                  : AppColors.text4,
            ),
          ),
          Positioned(
            left: 12,
            top: 12,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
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
        ],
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
    return Container(
      padding: const EdgeInsets.fromLTRB(22, 20, 22, 22),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.25),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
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
  });

  final Weather? weather;
  final List<Room> rooms;
  final RoomTelemetry Function(String roomId) roomTelemetryOf;
  final NowPlaying? nowPlaying;

  @override
  State<_ScreenSaver> createState() => _ScreenSaverState();
}

class _ScreenSaverState extends State<_ScreenSaver>
    with TickerProviderStateMixin {
  Timer? _clockTimer;
  late final AnimationController _breathCtrl;
  late final AnimationController _colonCtrl;
  late final AnimationController _hintCtrl;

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
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _breathCtrl.dispose();
    _colonCtrl.dispose();
    _hintCtrl.dispose();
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

    // Star field at night — deterministic positions so they don't
    // twinkle chaotically on every frame. Slight breathing opacity
    // makes them feel alive without being distracting.
    if (stars) {
      final starPaint = Paint()..color = Colors.white.withOpacity(0.72);
      // Simple LCG for deterministic positions
      int seed = 1337;
      int next() {
        seed = (seed * 1103515245 + 12345) & 0x7fffffff;
        return seed;
      }

      for (int i = 0; i < 90; i++) {
        final x = (next() % 10000) / 10000 * size.width;
        final y = (next() % 10000) / 10000 * size.height * 0.85;
        final r = 0.6 + (next() % 18) / 10;
        final twinkle = ((next() % 100) / 100 + breath) % 1.0;
        starPaint.color =
            Colors.white.withOpacity(0.25 + twinkle * 0.55);
        canvas.drawCircle(Offset(x, y), r, starPaint);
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
      shadows: [
        Shadow(color: Color(0x40000000), blurRadius: 30, offset: Offset(0, 8)),
      ],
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
              boxShadow: [
                BoxShadow(
                  color: coverColor.withOpacity(0.55),
                  blurRadius: 14,
                  offset: const Offset(0, 4),
                ),
              ],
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
    return Column(
      children: [
        Row(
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
                label: '实时功耗',
                value: '${telemetry.powerW.toStringAsFixed(0)} W',
                accent: AppColors.purple,
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: _SensorCard(
                icon: Icons.stacked_line_chart_outlined,
                label: '今日用电',
                value: '${telemetry.dailyKwh.toStringAsFixed(2)} kWh',
                accent: AppColors.green,
              ),
            ),
          ],
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: _SensorCard(
                icon: Icons.blur_on,
                label: 'PM2.5',
                value: '${telemetry.pm25.toStringAsFixed(0)} μg/m³',
                accent: _aqColor(telemetry.airQualityScore),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: _SensorCard(
                icon: Icons.co2_outlined,
                label: 'CO₂',
                value: '${telemetry.co2.toStringAsFixed(0)} ppm',
                accent: _aqColor(telemetry.airQualityScore),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: _SensorCard(
                icon: Icons.air_outlined,
                label: 'TVOC',
                value: telemetry.voc.toStringAsFixed(0),
                accent: _aqColor(telemetry.airQualityScore),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: _SensorCard(
                icon: Icons.eco_outlined,
                label: '空气质量',
                value: telemetry.airQualityLabel,
                accent: _aqColor(telemetry.airQualityScore),
              ),
            ),
          ],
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
    return Container(
      height: 84,
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
      decoration: BoxDecoration(
        color: AppColors.glassCard,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppColors.sidebarBorder, width: 1),
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.25),
            blurRadius: 8,
            offset: const Offset(0, 4),
          ),
        ],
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
                AnimatedSwitcher(
                  duration: const Duration(milliseconds: 180),
                  transitionBuilder: (child, anim) => FadeTransition(
                    opacity: anim,
                    child: child,
                  ),
                  child: Text(
                    value,
                    key: ValueKey(value),
                    style: const TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w700,
                      color: AppColors.text1,
                      fontFeatures: [ui.FontFeature.tabularFigures()],
                    ),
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
                  boxShadow: [
                    BoxShadow(
                      color: AppColors.cardShadow.withOpacity(0.3),
                      blurRadius: 18,
                      offset: const Offset(0, 6),
                    ),
                  ],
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
                    boxShadow: [
                      BoxShadow(
                        color: coverColor.withOpacity(0.35),
                        blurRadius: 10,
                        offset: const Offset(0, 3),
                      ),
                    ],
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
                ? [
                    BoxShadow(
                      color: AppColors.accent.withOpacity(0.18),
                      blurRadius: 14,
                      offset: const Offset(0, 4),
                    ),
                  ]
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
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.5),
            blurRadius: 30,
            offset: const Offset(0, 10),
          ),
        ],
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
        boxShadow: [
          BoxShadow(
            color: AppColors.cardShadow.withOpacity(0.5),
            blurRadius: 30,
            offset: const Offset(0, 10),
          ),
        ],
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
