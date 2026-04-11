// Device / room / scene data + HomeRepository.
//
// Architecture
// ------------
// `HomeRepository` is the single client-side source of truth. It holds
// the list of `Room`s (each with `Device`s) and a `Scene` list, mirrors
// the backend state into memory, and exposes mutation methods that
// route through `ApiClient`. Live updates from the WebSocket are
// applied back into the local Device objects so the UI reacts via
// ChangeNotifier.
//
// The Device class still exposes a synchronous-feeling API
// (`device.toggle()`, `device.setValue(...)`) so the UI code that was
// written before the backend split keeps working without modification.
// The methods now fire-and-forget HTTP requests; the resulting state
// change comes back via the WebSocket and re-notifies any listeners.

import 'dart:async';
import 'package:flutter/foundation.dart';

import 'api.dart';

/// A controllable device in a room.
class Device extends ChangeNotifier {
  Device({
    required this.id,
    required this.name,
    required this.type,
    required bool on,
    required double value,
    required this.min,
    required this.max,
    required this.unit,
    required this.valueLabel,
    HomeRepository? repository,
  })  : _on = on,
        _value = value,
        _repo = repository;

  final String id;
  final String name;
  final String type; // light | ac | tv | curtain | robot | humi | fan | water | speaker
  final double min;
  final double max;
  final String unit; // '%', '°C', or ''
  final String valueLabel; // '亮度', '温度', ...

  bool _on;
  double _value;
  HomeRepository? _repo;

  bool get isOn => _on;
  double get value => _value;
  bool get hasRange => max > min;

  double get normalized =>
      hasRange ? ((_value - min) / (max - min)).clamp(0.0, 1.0) : 0.0;

  /// Inject the repository after construction (used by HomeRepository
  /// when it builds the Device from a snapshot).
  void attachRepository(HomeRepository repo) {
    _repo = repo;
  }

  /// Apply a snapshot received from the server. Does NOT call the API.
  void applyServerState({required bool on, required double value}) {
    var changed = false;
    if (_on != on) {
      _on = on;
      changed = true;
    }
    if (_value != value) {
      _value = value;
      changed = true;
    }
    if (changed) notifyListeners();
  }

  /// Toggle on/off. Fires an HTTP request; the actual state change
  /// arrives back via WebSocket. Optimistically flips local state so
  /// the UI feels instant on a fast LAN.
  void toggle() {
    setOn(!_on);
  }

  void setOn(bool value) {
    if (_on == value) return;
    // Optimistic local update
    _on = value;
    notifyListeners();
    // Fire-and-forget API call (server will push the truth back)
    _repo?.toggleDevice(id).catchError((Object e) {
      // Revert on error
      _on = !value;
      notifyListeners();
      debugPrint('[device $id] toggle failed: $e');
    });
  }

  void setValue(double v, {bool turnOnIfNeeded = false}) {
    final nextValue = v.clamp(min, max);
    final shouldTurnOn = turnOnIfNeeded && !_on;
    if (nextValue == _value && !shouldTurnOn) return;
    final oldValue = _value;
    final oldOn = _on;
    _value = nextValue;
    if (shouldTurnOn) _on = true;
    notifyListeners();
    _repo
        ?.setDeviceValue(id, nextValue, turnOnIfNeeded: turnOnIfNeeded)
        .catchError((Object e) {
      _value = oldValue;
      _on = oldOn;
      notifyListeners();
      debugPrint('[device $id] setValue failed: $e');
    });
  }

  String valueText([double? rawValue]) {
    final current = rawValue ?? _value;
    if (!hasRange) return isOn ? '开启' : '关闭';
    if (unit.isEmpty) return current.round().toString();
    return '${current.round()}$unit';
  }

  /// Text shown on the card under the device name. Small and glanceable.
  String statusText() {
    if (!_on) return '关闭';
    switch (type) {
      case 'light':
      case 'curtain':
      case 'humi':
        return '${_value.round()}%';
      case 'ac':
        return '${_value.round()}°C';
      case 'tv':
      case 'speaker':
        return _value > 0 ? '${_value.round()}%' : '开启';
      default:
        return '开启';
    }
  }
}

/// A room holds a list of devices.
class Room {
  Room({required this.id, required this.name, required this.devices});
  final String id;
  final String name;
  final List<Device> devices;

  int get onCount => devices.where((d) => d.isOn).length;
}

/// A scene button in the sidebar.
class Scene {
  const Scene({required this.id, required this.name, required this.color});
  final String id;
  final String name;
  final int color; // 0xAARRGGBB
}

/// Live sensor readings for a single room.
class RoomTelemetry {
  RoomTelemetry({
    required this.roomId,
    required this.temperature,
    required this.humidity,
    required this.powerW,
    required this.dailyKwh,
    required this.pm25,
    required this.co2,
    required this.voc,
  });
  final String roomId;
  double temperature;
  double humidity;
  double powerW;
  double dailyKwh;
  double pm25;  // µg/m³
  double co2;   // ppm
  double voc;   // TVOC index 0..500

  factory RoomTelemetry.fromWire(RoomTelemetryWire w) => RoomTelemetry(
        roomId: w.roomId,
        temperature: w.temperature,
        humidity: w.humidity,
        powerW: w.powerW,
        dailyKwh: w.dailyKwh,
        pm25: w.pm25,
        co2: w.co2,
        voc: w.voc,
      );

  void applyWire(RoomTelemetryWire w) {
    temperature = w.temperature;
    humidity = w.humidity;
    powerW = w.powerW;
    dailyKwh = w.dailyKwh;
    pm25 = w.pm25;
    co2 = w.co2;
    voc = w.voc;
  }

  /// Human-readable label based on the worst of pm25/co2/voc.
  /// Used by the AQ detail panel in the UI.
  String get airQualityLabel {
    final score = _airQualityScore();
    if (score <= 50) return '优';
    if (score <= 100) return '良';
    if (score <= 150) return '轻度';
    if (score <= 200) return '中度';
    return '重度';
  }

  /// 0..500, higher = worse. Takes the worst of the three sub-indices.
  int _airQualityScore() {
    // pm25: 0-12=优, 12-35=良, 35-55=轻度, 55-150=中度, >150=重度
    int pmScore;
    if (pm25 <= 12) {
      pmScore = (pm25 / 12 * 50).round();
    } else if (pm25 <= 35) {
      pmScore = 50 + ((pm25 - 12) / 23 * 50).round();
    } else if (pm25 <= 55) {
      pmScore = 100 + ((pm25 - 35) / 20 * 50).round();
    } else {
      pmScore = (150 + (pm25 - 55) * 1.5).clamp(0, 500).round();
    }
    // CO2: 400-800=优良, 800-1200=轻度, 1200-1800=中度, >1800=重度
    int coScore;
    if (co2 <= 800) {
      coScore = ((co2 - 400) / 400 * 50).clamp(0, 50).round();
    } else if (co2 <= 1200) {
      coScore = 50 + ((co2 - 800) / 400 * 50).round();
    } else if (co2 <= 1800) {
      coScore = 100 + ((co2 - 1200) / 600 * 50).round();
    } else {
      coScore = (150 + (co2 - 1800) / 10).clamp(0, 500).round();
    }
    // VOC direct mapping (index is already 0..500-ish)
    final vocScore = voc.clamp(0, 500).round();
    return [pmScore, coScore, vocScore].reduce((a, b) => a > b ? a : b);
  }

  int get airQualityScore => _airQualityScore();
}

/// A user-configured automation rule.
class Automation extends ChangeNotifier {
  Automation({
    required this.id,
    required this.name,
    required this.description,
    required this.trigger,
    required this.actionSceneId,
    required bool enabled,
    required this.icon,
    HomeRepository? repository,
  })  : _enabled = enabled,
        _repo = repository;

  final String id;
  final String name;
  final String description;
  final String trigger;
  final String actionSceneId;
  final String icon;
  bool _enabled;
  HomeRepository? _repo;

  bool get isEnabled => _enabled;

  void attachRepository(HomeRepository repo) {
    _repo = repo;
  }

  void applyServerState(bool enabled) {
    if (_enabled == enabled) return;
    _enabled = enabled;
    notifyListeners();
  }

  /// Toggle the enabled flag. Optimistic + revert on error.
  void toggle() {
    setEnabled(!_enabled);
  }

  void setEnabled(bool value) {
    if (_enabled == value) return;
    _enabled = value;
    notifyListeners();
    _repo?.setAutomationEnabled(id, value).catchError((Object e) {
      _enabled = !value;
      notifyListeners();
      debugPrint('[automation $id] setEnabled failed: $e');
    });
  }
}

/// A pinned device on the Home page's quick-access row.
class FavoriteShortcut {
  const FavoriteShortcut({required this.deviceId, required this.label});
  final String deviceId;
  final String label;

  factory FavoriteShortcut.fromWire(FavoriteWire w) =>
      FavoriteShortcut(deviceId: w.deviceId, label: w.label);
}

/// Current-track state for the sidebar music mini-widget.
class NowPlaying {
  NowPlaying({
    required this.title,
    required this.artist,
    required this.album,
    required this.coverColor,
    required this.playing,
    required this.positionS,
    required this.durationS,
  });
  String title;
  String artist;
  String album;
  int coverColor;
  bool playing;
  double positionS;
  double durationS;

  double get progress =>
      durationS <= 0 ? 0 : (positionS / durationS).clamp(0.0, 1.0);

  String get positionLabel => _fmt(positionS);
  String get durationLabel => _fmt(durationS);

  static String _fmt(double s) {
    final m = (s ~/ 60).toString();
    final sec = (s % 60).floor().toString().padLeft(2, '0');
    return '$m:$sec';
  }

  factory NowPlaying.fromWire(NowPlayingWire w) => NowPlaying(
        title: w.title,
        artist: w.artist,
        album: w.album,
        coverColor: w.coverColor,
        playing: w.playing,
        positionS: w.positionS,
        durationS: w.durationS,
      );

  void applyWire(NowPlayingWire w) {
    title = w.title;
    artist = w.artist;
    album = w.album;
    coverColor = w.coverColor;
    playing = w.playing;
    positionS = w.positionS;
    durationS = w.durationS;
  }
}

/// One entry in the activity timeline.
class ActivityEntry {
  const ActivityEntry({
    required this.id,
    required this.timestamp,
    required this.category,
    required this.title,
    required this.subtitle,
    required this.icon,
  });
  final int id;
  final DateTime timestamp;
  final String category;
  final String title;
  final String subtitle;
  final String icon;

  factory ActivityEntry.fromWire(ActivityEventWire w) => ActivityEntry(
        id: w.id,
        timestamp: DateTime.fromMillisecondsSinceEpoch(
          (w.timestamp * 1000).round(),
        ),
        category: w.category,
        title: w.title,
        subtitle: w.subtitle,
        icon: w.icon,
      );

  /// Relative time like '刚刚' / '3 分钟前' / '昨天 14:30'.
  String relativeTime(DateTime now) {
    final diff = now.difference(timestamp);
    if (diff.inSeconds < 30) return '刚刚';
    if (diff.inMinutes < 1) return '${diff.inSeconds} 秒前';
    if (diff.inHours < 1) return '${diff.inMinutes} 分钟前';
    if (diff.inDays < 1) return '${diff.inHours} 小时前';
    if (diff.inDays < 7) return '${diff.inDays} 天前';
    final m = timestamp.month.toString().padLeft(2, '0');
    final d = timestamp.day.toString().padLeft(2, '0');
    return '$m-$d';
  }
}

class WeatherDay {
  const WeatherDay({
    required this.label,
    required this.condition,
    required this.high,
    required this.low,
    required this.pop,
  });
  final String label;
  final String condition;
  final double high;
  final double low;
  final int pop;

  factory WeatherDay.fromWire(WeatherDayWire w) => WeatherDay(
        label: w.label,
        condition: w.condition,
        high: w.high,
        low: w.low,
        pop: w.pop,
      );
}

/// Live outdoor weather shown on the sidebar.
class Weather {
  Weather({
    required this.temperature,
    required this.humidity,
    required this.aqi,
    required this.aqiLabel,
    required this.condition,
    required this.forecast,
  });
  double temperature;
  double humidity;
  int aqi;
  String aqiLabel;
  String condition;
  List<WeatherDay> forecast;

  factory Weather.fromWire(WeatherWire w) => Weather(
        temperature: w.temperature,
        humidity: w.humidity,
        aqi: w.aqi,
        aqiLabel: w.aqiLabel,
        condition: w.condition,
        forecast: w.forecast.map(WeatherDay.fromWire).toList(),
      );

  void applyWire(WeatherWire w) {
    temperature = w.temperature;
    humidity = w.humidity;
    aqi = w.aqi;
    aqiLabel = w.aqiLabel;
    condition = w.condition;
    forecast = w.forecast.map(WeatherDay.fromWire).toList();
  }
}

// ---------------------------------------------------------------------------
// HomeRepository — owns the ApiClient and the local mirror of state.
// ---------------------------------------------------------------------------

class HomeRepository extends ChangeNotifier {
  HomeRepository({ApiClient? api}) : _api = api ?? ApiClient();

  final ApiClient _api;
  StreamSubscription<PushEvent>? _wsSub;

  List<Room> _rooms = const [];
  List<Scene> _scenes = const [];
  List<Automation> _automations = const [];
  final Map<String, Automation> _automationIndex = {};
  final Map<String, RoomTelemetry> _roomTelemetry = {};
  Weather? _weather;
  int _revision = 0;
  bool _ready = false;
  bool _connected = false;
  String? _lastError;
  // Phase C additions
  List<FavoriteShortcut> _favorites = const [];
  NowPlaying? _nowPlaying;
  final List<ActivityEntry> _activity = [];
  // Stream that emits every new activity event in real time, so the
  // notification banner in main.dart can listen without diffing the
  // whole list.
  final StreamController<ActivityEntry> _activityStream =
      StreamController<ActivityEntry>.broadcast();

  List<Room> get rooms => _rooms;
  List<Scene> get scenes => _scenes;
  List<Automation> get automations => _automations;
  int get revision => _revision;
  bool get isReady => _ready;
  bool get isConnected => _connected;
  String? get lastError => _lastError;
  List<FavoriteShortcut> get favorites => _favorites;
  NowPlaying? get nowPlaying => _nowPlaying;
  List<ActivityEntry> get activity => List.unmodifiable(_activity);
  Stream<ActivityEntry> get activityStream => _activityStream.stream;

  /// Live weather. Null until the first snapshot arrives.
  Weather? get weather => _weather;

  /// Look up telemetry for a room by id. Returns a zeroed placeholder
  /// if the room doesn't have telemetry yet so the UI can draw
  /// something instead of conditionally hiding widgets.
  RoomTelemetry telemetryFor(String roomId) =>
      _roomTelemetry[roomId] ??
      RoomTelemetry(
        roomId: roomId,
        temperature: 0,
        humidity: 0,
        powerW: 0,
        dailyKwh: 0,
        pm25: 0,
        co2: 0,
        voc: 0,
      );

  /// Fetch the initial snapshot and start the WebSocket subscription.
  /// Safe to call multiple times.
  Future<void> init() async {
    try {
      final snap = await _api.getState();
      _ingestSnapshot(snap);
      _ready = true;
      _lastError = null;
      notifyListeners();
    } catch (e) {
      _lastError = e.toString();
      notifyListeners();
      debugPrint('[repo] initial getState failed: $e');
      // Retry in 2 seconds
      Future.delayed(const Duration(seconds: 2), init);
      return;
    }

    _wsSub?.cancel();
    _wsSub = _api.pushStream().listen(_onPush);
  }

  void _ingestSnapshot(SnapshotWire snap) {
    _rooms = snap.rooms
        .map((r) => Room(
              id: r.id,
              name: r.name,
              devices: r.devices
                  .map((d) => Device(
                        id: d.id,
                        name: d.name,
                        type: d.type,
                        on: d.on,
                        value: d.value,
                        min: d.min,
                        max: d.max,
                        unit: d.unit,
                        valueLabel: d.valueLabel,
                        repository: this,
                      ))
                  .toList(),
            ))
        .toList();
    _scenes = snap.scenes
        .map((s) => Scene(id: s.id, name: s.name, color: s.color))
        .toList();
    _automations = snap.automations
        .map((a) => Automation(
              id: a.id,
              name: a.name,
              description: a.description,
              trigger: a.trigger,
              actionSceneId: a.actionSceneId,
              enabled: a.enabled,
              icon: a.icon,
              repository: this,
            ))
        .toList();
    _automationIndex.clear();
    for (final a in _automations) {
      _automationIndex[a.id] = a;
    }
    _revision = snap.revision;
    _applyTelemetry(snap.telemetry);
    _favorites = snap.favorites.map(FavoriteShortcut.fromWire).toList();
    if (_nowPlaying == null) {
      _nowPlaying = NowPlaying.fromWire(snap.nowPlaying);
    } else {
      _nowPlaying!.applyWire(snap.nowPlaying);
    }
    _activity
      ..clear()
      ..addAll(snap.recentActivity.map(ActivityEntry.fromWire));
  }

  void _applyTelemetry(TelemetryWire t) {
    // Update existing room telemetry in place so widgets that hold a
    // reference see the new values without needing to re-lookup.
    for (final rt in t.rooms) {
      final existing = _roomTelemetry[rt.roomId];
      if (existing == null) {
        _roomTelemetry[rt.roomId] = RoomTelemetry.fromWire(rt);
      } else {
        existing.applyWire(rt);
      }
    }
    if (_weather == null) {
      _weather = Weather.fromWire(t.weather);
    } else {
      _weather!.applyWire(t.weather);
    }
  }

  Device? findDevice(String id) {
    for (final room in _rooms) {
      for (final dev in room.devices) {
        if (dev.id == id) return dev;
      }
    }
    return null;
  }

  void _onPush(PushEvent event) {
    switch (event) {
      case ConnectionEvent(connected: final c):
        _connected = c;
        notifyListeners();
        break;
      case HelloEvent(snapshot: final snap):
        _ingestSnapshot(snap);
        _ready = true;
        notifyListeners();
        break;
      case DeviceUpdateEvent(:final revision, :final device):
        _revision = revision;
        final local = findDevice(device.id);
        if (local != null) {
          local.applyServerState(on: device.on, value: device.value);
        }
        // Devices already notify themselves; also notify repository
        // listeners so widgets that watch room.onCount refresh.
        notifyListeners();
        break;
      case SceneActivatedEvent(:final revision):
        _revision = revision;
        notifyListeners();
        break;
      case TelemetryUpdateEvent(:final telemetry):
        _applyTelemetry(telemetry);
        notifyListeners();
        break;
      case AutomationUpdateEvent(:final revision, :final automation):
        _revision = revision;
        final local = _automationIndex[automation.id];
        if (local != null) {
          local.applyServerState(automation.enabled);
        }
        notifyListeners();
        break;
      case ActivityAppendEvent(:final event):
        final entry = ActivityEntry.fromWire(event);
        _activity.insert(0, entry);
        // Keep the list bounded so memory stays stable over long runs.
        if (_activity.length > 50) {
          _activity.removeRange(50, _activity.length);
        }
        _activityStream.add(entry);
        notifyListeners();
        break;
      case MusicUpdateEvent(:final nowPlaying):
        if (_nowPlaying == null) {
          _nowPlaying = NowPlaying.fromWire(nowPlaying);
        } else {
          _nowPlaying!.applyWire(nowPlaying);
        }
        notifyListeners();
        break;
    }
  }

  /// Send a music command and fire-and-forget. The server will push
  /// the new state back via MusicUpdateEvent.
  Future<void> musicCommand(String command) async {
    try {
      await _api.musicCommand(command);
    } catch (e) {
      debugPrint('[repo] musicCommand $command failed: $e');
    }
  }

  Future<void> setAutomationEnabled(String id, bool enabled) async {
    await _api.setAutomationEnabled(id, enabled);
  }

  // -------------------------------------------------------------------
  // Mutation API — called from Device or directly from the UI.
  // -------------------------------------------------------------------

  Future<void> toggleDevice(String id) async {
    await _api.toggleDevice(id);
    // The result will arrive via the WebSocket; the optimistic
    // update in Device.setOn keeps the UI snappy in the meantime.
  }

  Future<void> setDeviceValue(
    String id,
    double value, {
    bool turnOnIfNeeded = false,
  }) async {
    await _api.setDeviceValue(id, value, turnOnIfNeeded: turnOnIfNeeded);
  }

  Future<void> activateScene(String id) async {
    await _api.activateScene(id);
  }

  @override
  void dispose() {
    _wsSub?.cancel();
    _activityStream.close();
    _api.close();
    super.dispose();
  }
}
