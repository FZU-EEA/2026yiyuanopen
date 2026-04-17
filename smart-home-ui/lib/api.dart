// REST + WebSocket client for the Pi backend.
//
// Phase A: every UI mutation calls the backend; the backend echoes
// the change back over the WebSocket so any other client connected
// to the same backend sees it too.
//
// Configuration: set apiBaseUrl / wsUrl via the constants below or via
// --dart-define=API_BASE=http://other-host:8765
//
// The HTTP client is `package:http` (small, sync-ish, no extra setup
// needed). The WebSocket uses package:web_socket_channel.

import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

/// Backend base URL. Override at build time:
///   flutter run --dart-define=API_BASE=http://192.168.6.187:8765
const String apiBaseUrl = String.fromEnvironment(
  'API_BASE',
  defaultValue: 'http://192.168.6.187:8765',
);

String get _wsUrl => apiBaseUrl
    .replaceFirst('http://', 'ws://')
    .replaceFirst('https://', 'wss://') +
    '/api/ws';

// ---------------------------------------------------------------------------
// Wire types — mirror smart_home_backend/models.py
// ---------------------------------------------------------------------------

class DeviceWire {
  DeviceWire({
    required this.id,
    required this.name,
    required this.type,
    required this.on,
    required this.value,
    required this.min,
    required this.max,
    required this.unit,
    required this.valueLabel,
  });

  final String id;
  final String name;
  final String type;
  final bool on;
  final double value;
  final double min;
  final double max;
  final String unit;
  final String valueLabel;

  factory DeviceWire.fromJson(Map<String, dynamic> j) => DeviceWire(
        id: j['id'] as String,
        name: j['name'] as String,
        type: j['type'] as String,
        on: j['on'] as bool,
        value: (j['value'] as num).toDouble(),
        min: (j['min'] as num).toDouble(),
        max: (j['max'] as num).toDouble(),
        unit: j['unit'] as String,
        valueLabel: (j['valueLabel'] ?? j['value_label']) as String,
      );
}

class RoomWire {
  RoomWire({required this.id, required this.name, required this.devices});
  final String id;
  final String name;
  final List<DeviceWire> devices;

  factory RoomWire.fromJson(Map<String, dynamic> j) => RoomWire(
        id: j['id'] as String,
        name: j['name'] as String,
        devices: (j['devices'] as List)
            .map((e) => DeviceWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

class SceneWire {
  SceneWire({required this.id, required this.name, required this.color});
  final String id;
  final String name;
  final int color;

  factory SceneWire.fromJson(Map<String, dynamic> j) => SceneWire(
        id: j['id'] as String,
        name: j['name'] as String,
        color: (j['color'] as num).toInt(),
      );
}

class RoomTelemetryWire {
  RoomTelemetryWire({
    required this.roomId,
    required this.temperature,
    required this.humidity,
    required this.powerW,
    required this.dailyKwh,
    required this.pm25,
    required this.co2,
    required this.voc,
    required this.noiseDb,
    required this.lux,
    required this.comfortScore,
    required this.updatedAt,
  });

  final String roomId;
  final double temperature;
  final double humidity;
  final double powerW;
  final double dailyKwh;
  final double pm25;  // µg/m³
  final double co2;   // ppm
  final double voc;   // TVOC index 0..500
  final double noiseDb;  // dB SPL
  final double lux;      // ambient light
  final int comfortScore; // 0..100
  final double updatedAt;

  factory RoomTelemetryWire.fromJson(Map<String, dynamic> j) =>
      RoomTelemetryWire(
        roomId: (j['roomId'] ?? j['room_id']) as String,
        temperature: (j['temperature'] as num).toDouble(),
        humidity: (j['humidity'] as num).toDouble(),
        powerW: ((j['powerW'] ?? j['power_w']) as num).toDouble(),
        dailyKwh: ((j['dailyKwh'] ?? j['daily_kwh']) as num).toDouble(),
        // Fall back to 0 so the client stays forward-compatible if the
        // backend is an older revision that didn't ship these fields yet.
        pm25: ((j['pm25'] ?? 0) as num).toDouble(),
        co2: ((j['co2'] ?? 0) as num).toDouble(),
        voc: ((j['voc'] ?? 0) as num).toDouble(),
        noiseDb: ((j['noiseDb'] ?? j['noise_db'] ?? 35) as num).toDouble(),
        lux: ((j['lux'] ?? 300) as num).toDouble(),
        comfortScore: ((j['comfortScore'] ?? j['comfort_score'] ?? 85) as num).toInt(),
        updatedAt: ((j['updatedAt'] ?? j['updated_at']) as num).toDouble(),
      );
}

class WeatherDayWire {
  WeatherDayWire({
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

  factory WeatherDayWire.fromJson(Map<String, dynamic> j) => WeatherDayWire(
        label: j['label'] as String,
        condition: j['condition'] as String,
        high: (j['high'] as num).toDouble(),
        low: (j['low'] as num).toDouble(),
        pop: (j['pop'] as num).toInt(),
      );
}

class WeatherWire {
  WeatherWire({
    required this.temperature,
    required this.humidity,
    required this.aqi,
    required this.aqiLabel,
    required this.condition,
    required this.forecast,
    required this.updatedAt,
  });

  final double temperature;
  final double humidity;
  final int aqi;
  final String aqiLabel;
  final String condition;
  final List<WeatherDayWire> forecast;
  final double updatedAt;

  factory WeatherWire.fromJson(Map<String, dynamic> j) => WeatherWire(
        temperature: (j['temperature'] as num).toDouble(),
        humidity: (j['humidity'] as num).toDouble(),
        aqi: (j['aqi'] as num).toInt(),
        aqiLabel: (j['aqiLabel'] ?? j['aqi_label']) as String,
        condition: j['condition'] as String,
        forecast: ((j['forecast'] as List?) ?? const [])
            .map((e) => WeatherDayWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        updatedAt: ((j['updatedAt'] ?? j['updated_at']) as num).toDouble(),
      );
}

class TelemetryWire {
  TelemetryWire({required this.rooms, required this.weather});
  final List<RoomTelemetryWire> rooms;
  final WeatherWire weather;

  factory TelemetryWire.fromJson(Map<String, dynamic> j) => TelemetryWire(
        rooms: (j['rooms'] as List)
            .map((e) => RoomTelemetryWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        weather: WeatherWire.fromJson(j['weather'] as Map<String, dynamic>),
      );
}

class AutomationWire {
  AutomationWire({
    required this.id,
    required this.name,
    required this.description,
    required this.trigger,
    required this.actionSceneId,
    required this.enabled,
    required this.icon,
  });

  final String id;
  final String name;
  final String description;
  final String trigger;
  final String actionSceneId;
  final bool enabled;
  final String icon;

  factory AutomationWire.fromJson(Map<String, dynamic> j) => AutomationWire(
        id: j['id'] as String,
        name: j['name'] as String,
        description: j['description'] as String,
        trigger: j['trigger'] as String,
        actionSceneId:
            (j['actionSceneId'] ?? j['action_scene_id']) as String,
        enabled: j['enabled'] as bool,
        icon: j['icon'] as String,
      );
}

class FavoriteWire {
  FavoriteWire({required this.deviceId, required this.label});
  final String deviceId;
  final String label;

  factory FavoriteWire.fromJson(Map<String, dynamic> j) => FavoriteWire(
        deviceId: (j['deviceId'] ?? j['device_id']) as String,
        label: j['label'] as String,
      );
}

class NowPlayingWire {
  NowPlayingWire({
    required this.title,
    required this.artist,
    required this.album,
    required this.coverColor,
    required this.playing,
    required this.positionS,
    required this.durationS,
  });
  final String title;
  final String artist;
  final String album;
  final int coverColor;  // 0xAARRGGBB
  final bool playing;
  final double positionS;
  final double durationS;

  factory NowPlayingWire.fromJson(Map<String, dynamic> j) => NowPlayingWire(
        title: j['title'] as String,
        artist: j['artist'] as String,
        album: j['album'] as String,
        coverColor: ((j['coverColor'] ?? j['cover_color']) as num).toInt(),
        playing: j['playing'] as bool,
        positionS: ((j['positionS'] ?? j['position_s']) as num).toDouble(),
        durationS: ((j['durationS'] ?? j['duration_s']) as num).toDouble(),
      );
}

class TimeSeriesPointWire {
  TimeSeriesPointWire({required this.t, required this.v});
  final double t;
  final double v;

  factory TimeSeriesPointWire.fromJson(Map<String, dynamic> j) =>
      TimeSeriesPointWire(
        t: (j['t'] as num).toDouble(),
        v: (j['v'] as num).toDouble(),
      );
}

class RoomTimeSeriesWire {
  RoomTimeSeriesWire({
    required this.roomId,
    required this.powerW,
    required this.pm25,
  });
  final String roomId;
  final List<TimeSeriesPointWire> powerW;
  final List<TimeSeriesPointWire> pm25;

  factory RoomTimeSeriesWire.fromJson(Map<String, dynamic> j) =>
      RoomTimeSeriesWire(
        roomId: (j['roomId'] ?? j['room_id']) as String,
        powerW: (((j['powerW'] ?? j['power_w']) as List?) ?? const [])
            .map((e) => TimeSeriesPointWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        pm25: ((j['pm25'] as List?) ?? const [])
            .map((e) => TimeSeriesPointWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

class CostSummaryWire {
  CostSummaryWire({
    required this.todayKwh,
    required this.todayYuan,
    required this.rateYuanPerKwh,
    required this.co2Kg,
  });
  final double todayKwh;
  final double todayYuan;
  final double rateYuanPerKwh;
  final double co2Kg;

  factory CostSummaryWire.fromJson(Map<String, dynamic> j) => CostSummaryWire(
        todayKwh: ((j['todayKwh'] ?? j['today_kwh']) as num).toDouble(),
        todayYuan: ((j['todayYuan'] ?? j['today_yuan']) as num).toDouble(),
        rateYuanPerKwh:
            ((j['rateYuanPerKwh'] ?? j['rate_yuan_per_kwh']) as num).toDouble(),
        co2Kg: ((j['co2Kg'] ?? j['co2_kg']) as num).toDouble(),
      );
}

class DeviceUsageWire {
  DeviceUsageWire({required this.deviceId, required this.onSecondsToday});
  final String deviceId;
  final double onSecondsToday;

  factory DeviceUsageWire.fromJson(Map<String, dynamic> j) => DeviceUsageWire(
        deviceId: (j['deviceId'] ?? j['device_id']) as String,
        onSecondsToday:
            ((j['onSecondsToday'] ?? j['on_seconds_today']) as num).toDouble(),
      );
}

class TimerWire {
  TimerWire({
    required this.id,
    required this.deviceId,
    required this.action,
    required this.scheduledAt,
    required this.createdAt,
    required this.label,
  });
  final String id;
  final String deviceId;
  final String action;  // 'on' | 'off'
  final double scheduledAt;
  final double createdAt;
  final String label;

  factory TimerWire.fromJson(Map<String, dynamic> j) => TimerWire(
        id: j['id'] as String,
        deviceId: (j['deviceId'] ?? j['device_id']) as String,
        action: j['action'] as String,
        scheduledAt: ((j['scheduledAt'] ?? j['scheduled_at']) as num).toDouble(),
        createdAt: ((j['createdAt'] ?? j['created_at']) as num).toDouble(),
        label: (j['label'] ?? '') as String,
      );
}

class FamilyMemberWire {
  FamilyMemberWire({
    required this.id,
    required this.name,
    required this.avatarColor,
    required this.present,
    required this.role,
  });
  final String id;
  final String name;
  final int avatarColor;
  final bool present;
  final String role;

  factory FamilyMemberWire.fromJson(Map<String, dynamic> j) => FamilyMemberWire(
        id: j['id'] as String,
        name: j['name'] as String,
        avatarColor: ((j['avatarColor'] ?? j['avatar_color']) as num).toInt(),
        present: j['present'] as bool,
        role: (j['role'] ?? '') as String,
      );
}

class TodoWire {
  TodoWire({
    required this.id,
    required this.text,
    required this.done,
    required this.createdAt,
  });
  final int id;
  final String text;
  final bool done;
  final double createdAt;

  factory TodoWire.fromJson(Map<String, dynamic> j) => TodoWire(
        id: (j['id'] as num).toInt(),
        text: j['text'] as String,
        done: j['done'] as bool,
        createdAt: ((j['createdAt'] ?? j['created_at']) as num).toDouble(),
      );
}

class MotionEventWire {
  MotionEventWire({
    required this.id,
    required this.timestamp,
    required this.room,
    required this.zone,
    required this.kind,
    required this.previewSeed,
  });
  final int id;
  final double timestamp;
  final String room;
  final String zone;
  final String kind;  // 'motion' | 'doorbell' | 'door_open'
  final int previewSeed;

  factory MotionEventWire.fromJson(Map<String, dynamic> j) => MotionEventWire(
        id: (j['id'] as num).toInt(),
        timestamp: (j['timestamp'] as num).toDouble(),
        room: j['room'] as String,
        zone: j['zone'] as String,
        kind: j['kind'] as String,
        previewSeed: ((j['previewSeed'] ?? j['preview_seed']) as num).toInt(),
      );
}

class ActivityEventWire {
  ActivityEventWire({
    required this.id,
    required this.timestamp,
    required this.category,
    required this.title,
    required this.subtitle,
    required this.icon,
  });
  final int id;
  final double timestamp;
  final String category;  // device | scene | automation | system
  final String title;
  final String subtitle;
  final String icon;

  factory ActivityEventWire.fromJson(Map<String, dynamic> j) =>
      ActivityEventWire(
        id: (j['id'] as num).toInt(),
        timestamp: (j['timestamp'] as num).toDouble(),
        category: j['category'] as String,
        title: j['title'] as String,
        subtitle: j['subtitle'] as String,
        icon: j['icon'] as String,
      );
}

class SnapshotWire {
  SnapshotWire({
    required this.rooms,
    required this.scenes,
    required this.telemetry,
    required this.automations,
    required this.favorites,
    required this.nowPlaying,
    required this.recentActivity,
    required this.timeSeries,
    required this.cost,
    required this.deviceUsage,
    required this.timers,
    required this.securityMode,
    required this.family,
    required this.todos,
    required this.recentMotion,
    required this.revision,
  });
  final List<RoomWire> rooms;
  final List<SceneWire> scenes;
  final TelemetryWire telemetry;
  final List<AutomationWire> automations;
  final List<FavoriteWire> favorites;
  final NowPlayingWire nowPlaying;
  final List<ActivityEventWire> recentActivity;
  final List<RoomTimeSeriesWire> timeSeries;
  final CostSummaryWire cost;
  final List<DeviceUsageWire> deviceUsage;
  final List<TimerWire> timers;
  final String securityMode;
  final List<FamilyMemberWire> family;
  final List<TodoWire> todos;
  final List<MotionEventWire> recentMotion;
  final int revision;

  factory SnapshotWire.fromJson(Map<String, dynamic> j) => SnapshotWire(
        rooms: (j['rooms'] as List)
            .map((e) => RoomWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        scenes: (j['scenes'] as List)
            .map((e) => SceneWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        telemetry: TelemetryWire.fromJson(
          j['telemetry'] as Map<String, dynamic>,
        ),
        automations: ((j['automations'] as List?) ?? const [])
            .map((e) => AutomationWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        favorites: ((j['favorites'] as List?) ?? const [])
            .map((e) => FavoriteWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        nowPlaying: j['nowPlaying'] != null
            ? NowPlayingWire.fromJson(j['nowPlaying'] as Map<String, dynamic>)
            : j['now_playing'] != null
                ? NowPlayingWire.fromJson(
                    j['now_playing'] as Map<String, dynamic>,
                  )
                : NowPlayingWire(
                    title: '',
                    artist: '',
                    album: '',
                    coverColor: 0xFF5B8DEF,
                    playing: false,
                    positionS: 0,
                    durationS: 1,
                  ),
        recentActivity: (((j['recentActivity'] ?? j['recent_activity'])
                    as List?) ??
                const [])
            .map((e) => ActivityEventWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        timeSeries:
            (((j['timeSeries'] ?? j['time_series']) as List?) ?? const [])
                .map((e) =>
                    RoomTimeSeriesWire.fromJson(e as Map<String, dynamic>))
                .toList(),
        cost: j['cost'] != null
            ? CostSummaryWire.fromJson(j['cost'] as Map<String, dynamic>)
            : CostSummaryWire(
                todayKwh: 0,
                todayYuan: 0,
                rateYuanPerKwh: 0.56,
                co2Kg: 0,
              ),
        deviceUsage:
            (((j['deviceUsage'] ?? j['device_usage']) as List?) ?? const [])
                .map((e) => DeviceUsageWire.fromJson(e as Map<String, dynamic>))
                .toList(),
        timers: ((j['timers'] as List?) ?? const [])
            .map((e) => TimerWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        securityMode:
            (j['securityMode'] ?? j['security_mode'] ?? 'disarm') as String,
        family: ((j['family'] as List?) ?? const [])
            .map((e) => FamilyMemberWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        todos: ((j['todos'] as List?) ?? const [])
            .map((e) => TodoWire.fromJson(e as Map<String, dynamic>))
            .toList(),
        recentMotion:
            (((j['recentMotion'] ?? j['recent_motion']) as List?) ?? const [])
                .map((e) => MotionEventWire.fromJson(e as Map<String, dynamic>))
                .toList(),
        revision: (j['revision'] as num).toInt(),
      );
}

// ---------------------------------------------------------------------------
// Push events from the WebSocket
// ---------------------------------------------------------------------------

sealed class PushEvent {
  const PushEvent();
}

class HelloEvent extends PushEvent {
  const HelloEvent(this.snapshot);
  final SnapshotWire snapshot;
}

class DeviceUpdateEvent extends PushEvent {
  const DeviceUpdateEvent({
    required this.revision,
    required this.roomId,
    required this.device,
  });
  final int revision;
  final String roomId;
  final DeviceWire device;
}

class SceneActivatedEvent extends PushEvent {
  const SceneActivatedEvent({required this.revision, required this.sceneId});
  final int revision;
  final String sceneId;
}

class TelemetryUpdateEvent extends PushEvent {
  const TelemetryUpdateEvent(this.telemetry);
  final TelemetryWire telemetry;
}

class AutomationUpdateEvent extends PushEvent {
  const AutomationUpdateEvent({
    required this.revision,
    required this.automation,
  });
  final int revision;
  final AutomationWire automation;
}

class ActivityAppendEvent extends PushEvent {
  const ActivityAppendEvent(this.event);
  final ActivityEventWire event;
}

class MusicUpdateEvent extends PushEvent {
  const MusicUpdateEvent(this.nowPlaying);
  final NowPlayingWire nowPlaying;
}

class TimeSeriesPointEvent extends PushEvent {
  const TimeSeriesPointEvent({
    required this.roomId,
    required this.t,
    required this.powerW,
    required this.pm25,
  });
  final String roomId;
  final double t;
  final double powerW;
  final double pm25;
}

class CostUpdateEvent extends PushEvent {
  const CostUpdateEvent(this.cost);
  final CostSummaryWire cost;
}

class DeviceUsageUpdateEvent extends PushEvent {
  const DeviceUsageUpdateEvent(this.usage);
  final List<DeviceUsageWire> usage;
}

class SecurityModeChangedEvent extends PushEvent {
  const SecurityModeChangedEvent(this.mode);
  final String mode;
}

class TimerUpdateEvent extends PushEvent {
  const TimerUpdateEvent(this.timers);
  final List<TimerWire> timers;
}

class MotionEventPush extends PushEvent {
  const MotionEventPush(this.event);
  final MotionEventWire event;
}

class TodoUpdateEvent extends PushEvent {
  const TodoUpdateEvent(this.todos);
  final List<TodoWire> todos;
}

class FamilyUpdateEvent extends PushEvent {
  const FamilyUpdateEvent(this.family);
  final List<FamilyMemberWire> family;
}

class ConnectionEvent extends PushEvent {
  const ConnectionEvent(this.connected);
  final bool connected;
}

PushEvent _parseFrame(String text) {
  final j = jsonDecode(text) as Map<String, dynamic>;
  switch (j['kind']) {
    case 'hello':
      return HelloEvent(SnapshotWire.fromJson(j['snapshot'] as Map<String, dynamic>));
    case 'device_update':
      return DeviceUpdateEvent(
        revision: (j['revision'] as num).toInt(),
        roomId: (j['room_id'] ?? j['roomId']) as String,
        device: DeviceWire.fromJson(j['device'] as Map<String, dynamic>),
      );
    case 'scene_activated':
      return SceneActivatedEvent(
        revision: (j['revision'] as num).toInt(),
        sceneId: (j['scene_id'] ?? j['sceneId']) as String,
      );
    case 'telemetry_update':
      return TelemetryUpdateEvent(
        TelemetryWire.fromJson(j['telemetry'] as Map<String, dynamic>),
      );
    case 'automation_update':
      return AutomationUpdateEvent(
        revision: (j['revision'] as num).toInt(),
        automation: AutomationWire.fromJson(
          j['automation'] as Map<String, dynamic>,
        ),
      );
    case 'activity_append':
      return ActivityAppendEvent(
        ActivityEventWire.fromJson(j['event'] as Map<String, dynamic>),
      );
    case 'music_update':
      return MusicUpdateEvent(
        NowPlayingWire.fromJson(
          (j['nowPlaying'] ?? j['now_playing']) as Map<String, dynamic>,
        ),
      );
    case 'time_series_point':
      return TimeSeriesPointEvent(
        roomId: (j['roomId'] ?? j['room_id']) as String,
        t: (j['t'] as num).toDouble(),
        powerW: ((j['powerW'] ?? j['power_w']) as num).toDouble(),
        pm25: (j['pm25'] as num).toDouble(),
      );
    case 'cost_update':
      return CostUpdateEvent(
        CostSummaryWire.fromJson(j['cost'] as Map<String, dynamic>),
      );
    case 'device_usage_update':
      return DeviceUsageUpdateEvent(
        ((j['usage'] as List?) ?? const [])
            .map((e) => DeviceUsageWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
    case 'security_mode_changed':
      return SecurityModeChangedEvent(j['mode'] as String);
    case 'timer_update':
      return TimerUpdateEvent(
        ((j['timers'] as List?) ?? const [])
            .map((e) => TimerWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
    case 'motion_event':
      return MotionEventPush(
        MotionEventWire.fromJson(j['event'] as Map<String, dynamic>),
      );
    case 'todo_update':
      return TodoUpdateEvent(
        ((j['todos'] as List?) ?? const [])
            .map((e) => TodoWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
    case 'family_update':
      return FamilyUpdateEvent(
        ((j['family'] as List?) ?? const [])
            .map((e) => FamilyMemberWire.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
    default:
      throw StateError('unknown ws frame kind: ${j['kind']}');
  }
}

// ---------------------------------------------------------------------------
// ApiClient
// ---------------------------------------------------------------------------

class ApiClient {
  ApiClient({String? baseUrl, http.Client? client})
      : baseUrl = baseUrl ?? apiBaseUrl,
        _http = client ?? http.Client();

  final String baseUrl;
  final http.Client _http;

  Uri _u(String path) => Uri.parse('$baseUrl$path');

  /// Initial full snapshot.
  Future<SnapshotWire> getState() async {
    final r = await _http.get(_u('/api/state'));
    if (r.statusCode != 200) {
      throw HttpException('GET /api/state failed: ${r.statusCode}');
    }
    return SnapshotWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  /// Toggle a device on/off. Returns the device's new state from the server.
  Future<DeviceWire> toggleDevice(String deviceId) async {
    final r = await _http.post(_u('/api/devices/$deviceId/toggle'));
    if (r.statusCode != 200) {
      throw HttpException('toggle $deviceId failed: ${r.statusCode}');
    }
    final j = jsonDecode(r.body) as Map<String, dynamic>;
    return DeviceWire.fromJson(j['device'] as Map<String, dynamic>);
  }

  /// Set a numeric value (brightness/temperature/etc).
  /// If [turnOnIfNeeded] is true and the device was off, it will also turn on.
  Future<DeviceWire> setDeviceValue(
    String deviceId,
    double value, {
    bool turnOnIfNeeded = false,
  }) async {
    final r = await _http.put(
      _u('/api/devices/$deviceId/value'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'value': value, 'turn_on_if_needed': turnOnIfNeeded}),
    );
    if (r.statusCode != 200) {
      throw HttpException('setValue $deviceId failed: ${r.statusCode}');
    }
    final j = jsonDecode(r.body) as Map<String, dynamic>;
    return DeviceWire.fromJson(j['device'] as Map<String, dynamic>);
  }

  Future<AutomationWire> setAutomationEnabled(
    String automationId,
    bool enabled,
  ) async {
    final r = await _http.put(
      _u('/api/automations/$automationId/enabled'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'enabled': enabled}),
    );
    if (r.statusCode != 200) {
      throw HttpException(
        'setAutomationEnabled $automationId failed: ${r.statusCode}',
      );
    }
    final j = jsonDecode(r.body) as Map<String, dynamic>;
    return AutomationWire.fromJson(j['automation'] as Map<String, dynamic>);
  }

  Future<void> setSecurityMode(String mode) async {
    final r = await _http.put(
      _u('/api/security/mode'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'mode': mode}),
    );
    if (r.statusCode != 200) {
      throw HttpException('setSecurityMode failed: ${r.statusCode}');
    }
  }

  Future<TimerWire> createTimer({
    required String deviceId,
    required String action,
    required double secondsFromNow,
    String label = '',
  }) async {
    final r = await _http.post(
      _u('/api/timers'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({
        'device_id': deviceId,
        'action': action,
        'seconds_from_now': secondsFromNow,
        'label': label,
      }),
    );
    if (r.statusCode != 200) {
      throw HttpException('createTimer failed: ${r.statusCode} ${r.body}');
    }
    return TimerWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  Future<void> cancelTimer(String timerId) async {
    final r = await _http.delete(_u('/api/timers/$timerId'));
    if (r.statusCode != 200) {
      throw HttpException('cancelTimer failed: ${r.statusCode}');
    }
  }

  Future<TodoWire> addTodo(String text) async {
    final r = await _http.post(
      _u('/api/todos'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'text': text}),
    );
    if (r.statusCode != 200) {
      throw HttpException('addTodo failed: ${r.statusCode}');
    }
    return TodoWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  Future<TodoWire> setTodoDone(int todoId, bool done) async {
    final r = await _http.put(
      _u('/api/todos/$todoId/done'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'done': done}),
    );
    if (r.statusCode != 200) {
      throw HttpException('setTodoDone failed: ${r.statusCode}');
    }
    return TodoWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  Future<void> deleteTodo(int todoId) async {
    final r = await _http.delete(_u('/api/todos/$todoId'));
    if (r.statusCode != 200) {
      throw HttpException('deleteTodo failed: ${r.statusCode}');
    }
  }

  Future<FamilyMemberWire> setFamilyPresence(String memberId, bool present) async {
    final r = await _http.put(
      _u('/api/family/$memberId/presence'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'present': present}),
    );
    if (r.statusCode != 200) {
      throw HttpException('setFamilyPresence failed: ${r.statusCode}');
    }
    return FamilyMemberWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  /// Send a music command to the mock player.
  /// [command] is one of 'play', 'pause', 'toggle', 'next', 'prev'.
  Future<NowPlayingWire> musicCommand(String command) async {
    final r = await _http.post(
      _u('/api/music/command'),
      headers: const {'content-type': 'application/json'},
      body: jsonEncode({'command': command}),
    );
    if (r.statusCode != 200) {
      throw HttpException('music $command failed: ${r.statusCode}');
    }
    return NowPlayingWire.fromJson(jsonDecode(r.body) as Map<String, dynamic>);
  }

  Future<SceneWire> activateScene(String sceneId) async {
    final r = await _http.post(_u('/api/scenes/$sceneId/activate'));
    if (r.statusCode != 200) {
      throw HttpException('activate scene $sceneId failed: ${r.statusCode}');
    }
    final j = jsonDecode(r.body) as Map<String, dynamic>;
    return SceneWire.fromJson(j['scene'] as Map<String, dynamic>);
  }

  /// Subscribe to push events from the backend's WebSocket.
  ///
  /// The returned stream emits a `ConnectionEvent(true)` once connected,
  /// then a `HelloEvent` with the initial snapshot, then per-mutation
  /// events. On disconnect it emits `ConnectionEvent(false)` and
  /// auto-reconnects after a short delay.
  Stream<PushEvent> pushStream() {
    final controller = StreamController<PushEvent>();

    Timer? reconnectTimer;
    WebSocketChannel? channel;
    var closed = false;

    void connect() {
      if (closed) return;
      final url = Uri.parse(_wsUrl);
      try {
        channel = IOWebSocketChannel.connect(url);
      } catch (e) {
        debugPrint('[api] ws connect failed: $e');
        controller.add(const ConnectionEvent(false));
        reconnectTimer = Timer(const Duration(seconds: 2), connect);
        return;
      }
      controller.add(const ConnectionEvent(true));
      channel!.stream.listen(
        (msg) {
          try {
            final ev = _parseFrame(msg as String);
            controller.add(ev);
          } catch (e) {
            debugPrint('[api] ws parse error: $e');
          }
        },
        onError: (e, st) {
          debugPrint('[api] ws error: $e');
          controller.add(const ConnectionEvent(false));
          reconnectTimer = Timer(const Duration(seconds: 2), connect);
        },
        onDone: () {
          if (closed) return;
          controller.add(const ConnectionEvent(false));
          reconnectTimer = Timer(const Duration(seconds: 2), connect);
        },
        cancelOnError: true,
      );
    }

    controller.onListen = connect;
    controller.onCancel = () async {
      closed = true;
      reconnectTimer?.cancel();
      try {
        await channel?.sink.close();
      } catch (_) {}
    };

    return controller.stream;
  }

  // -----------------------------------------------------------------
  // EC200U Sensor Server (runs on remote cloud server at :5000)
  // Previous: Pi5 at 192.168.6.187:5000 (LAN only)
  // Now: public cloud server at 106.126.2.127:5000
  // -----------------------------------------------------------------
  static const String _sensorBase = String.fromEnvironment(
    'SENSOR_URL',
    defaultValue: 'http://106.126.2.127:5000',
  );

  Future<Map<String, dynamic>> getSensorLatest() async {
    try {
      final r = await _http.get(Uri.parse('$_sensorBase/data/latest'));
      if (r.statusCode != 200) return {};
      return jsonDecode(r.body) as Map<String, dynamic>;
    } catch (_) {
      return {};
    }
  }

  Future<List<Map<String, dynamic>>> getGpsHistory({int last = 100}) async {
    try {
      final r = await _http.get(
        Uri.parse('$_sensorBase/gps/history').replace(
          queryParameters: {'last': '$last'},
        ),
      );
      if (r.statusCode != 200) return [];
      final j = jsonDecode(r.body) as Map<String, dynamic>;
      return List<Map<String, dynamic>>.from(
        (j['points'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)),
      );
    } catch (_) {
      return [];
    }
  }

  Future<Map<String, dynamic>> getAsrLatest() async {
    try {
      final r = await _http.get(Uri.parse('$_sensorBase/latest'));
      if (r.statusCode != 200) return {};
      return jsonDecode(r.body) as Map<String, dynamic>;
    } catch (_) {
      return {};
    }
  }

  // -----------------------------------------------------------------
  // BLE Bridge (runs on the board at localhost:8091)
  // -----------------------------------------------------------------
  static const String _bleBase = String.fromEnvironment(
    'BLE_URL',
    defaultValue: 'http://127.0.0.1:8091',
  );

  Future<Map<String, dynamic>> getBleStatus() async {
    final r = await _http.get(Uri.parse('$_bleBase/status'));
    if (r.statusCode != 200) return {'connected': false};
    return jsonDecode(r.body) as Map<String, dynamic>;
  }

  Future<bool> sendBleCommand(String cmd) async {
    try {
      final r = await _http.post(
        Uri.parse('$_bleBase/send'),
        body: cmd,
      );
      if (r.statusCode != 200) return false;
      final j = jsonDecode(r.body) as Map<String, dynamic>;
      return j['sent'] == true;
    } catch (_) {
      return false;
    }
  }

  void close() => _http.close();
}

class HttpException implements Exception {
  HttpException(this.message);
  final String message;
  @override
  String toString() => 'HttpException: $message';
}
