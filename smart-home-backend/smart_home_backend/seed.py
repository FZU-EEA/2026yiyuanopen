"""Default room / device / scene data.

Mirrors `lib/data.dart` so the Flutter UI sees the same content
whether it talks to the in-memory backend or to a future B-phase
backend with real hardware.
"""
from __future__ import annotations

import time

from .models import (
    ActivityEvent,
    Automation,
    DeviceState,
    FamilyMember,
    Favorite,
    NowPlaying,
    Room,
    RoomTelemetry,
    Scene,
    Telemetry,
    Todo,
    Weather,
    WeatherDay,
)


def _dev(
    id: str,
    name: str,
    type: str,
    on: bool,
    value: float,
    minv: float,
    maxv: float,
    unit: str,
    label: str,
) -> DeviceState:
    return DeviceState(
        id=id,
        name=name,
        type=type,
        on=on,
        value=value,
        min=minv,
        max=maxv,
        unit=unit,
        valueLabel=label,
    )


def default_rooms() -> list[Room]:
    return [
        Room(id="living", name="客厅", devices=[
            _dev("living.main_light", "主灯",   "light",   True,  80, 0,  100, "%",  "亮度"),
            _dev("living.ambient",    "氛围灯", "light",   False, 40, 0,  100, "%",  "亮度"),
            _dev("living.ac",         "空调",   "ac",      True,  24, 16, 30,  "°C", "温度"),
            _dev("living.tv",         "电视",   "tv",      True,  50, 0,  100, "%",  "音量"),
            _dev("living.curtain",    "窗帘",   "curtain", True,  70, 0,  100, "%",  "开度"),
            _dev("living.robot",      "扫地机", "robot",   False, 0,  0,  0,   "",   ""),
            # New in Phase D — smart lock, shown on the Security page.
            # Type 'lock': value=0 locked, value=1 unlocked. on=True
            # means the lock has power (always true here).
            _dev("living.door_lock",  "入户门锁", "lock", True, 0, 0, 1, "", "状态"),
        ]),
        Room(id="bedroom", name="卧室", devices=[
            _dev("bedroom.ceiling",   "吸顶灯", "light", False, 60, 0,  100, "%",  "亮度"),
            _dev("bedroom.bedside",   "床头灯", "light", True,  25, 0,  100, "%",  "亮度"),
            _dev("bedroom.ac",        "空调",   "ac",    True,  22, 16, 30,  "°C", "温度"),
            _dev("bedroom.humidifier","加湿器", "humi",  True,  55, 30, 90,  "%",  "湿度"),
        ]),
        Room(id="kitchen", name="厨房", devices=[
            _dev("kitchen.pendant",  "吊灯",   "light", True,  100, 0, 100, "%", "亮度"),
            _dev("kitchen.hood",     "油烟机", "fan",   False, 0,   0, 0,   "",  ""),
            _dev("kitchen.purifier", "净水器", "water", True,  0,   0, 0,   "",  ""),
        ]),
        Room(id="study", name="书房", devices=[
            _dev("study.desklamp", "台灯", "light",   True,  70, 0,  100, "%",  "亮度"),
            _dev("study.ac",       "空调", "ac",      False, 26, 16, 30,  "°C", "温度"),
            _dev("study.speaker",  "音箱", "speaker", False, 30, 0,  100, "%",  "音量"),
        ]),
    ]


def default_telemetry() -> Telemetry:
    """Initial sensor readings before the simulator has run."""
    now = time.time()
    # noiseDb / lux / comfortScore seeds — will start drifting as
    # soon as the simulator begins ticking.
    return Telemetry(
        rooms=[
            RoomTelemetry(roomId="living",  temperature=24.5, humidity=55.0, powerW=182.0, dailyKwh=1.84, pm25=18.0, co2=620.0, voc=85.0,  noiseDb=42.0, lux=420, comfortScore=88, updatedAt=now),
            RoomTelemetry(roomId="bedroom", temperature=22.8, humidity=58.0, powerW=68.0,  dailyKwh=1.12, pm25=12.0, co2=540.0, voc=60.0,  noiseDb=32.0, lux=150, comfortScore=92, updatedAt=now),
            RoomTelemetry(roomId="kitchen", temperature=25.1, humidity=52.0, powerW=44.0,  dailyKwh=0.41, pm25=28.0, co2=780.0, voc=155.0, noiseDb=48.0, lux=580, comfortScore=74, updatedAt=now),
            RoomTelemetry(roomId="study",   temperature=23.6, humidity=54.0, powerW=36.0,  dailyKwh=0.27, pm25=14.0, co2=580.0, voc=70.0,  noiseDb=35.0, lux=480, comfortScore=90, updatedAt=now),
        ],
        weather=Weather(
            temperature=26.0,
            humidity=58.0,
            aqi=42,
            aqiLabel="优",
            condition="晴",
            forecast=default_forecast(),
            updatedAt=now,
        ),
    )


def default_forecast() -> list[WeatherDay]:
    """Static 3-day forecast seed. The simulator nudges high/low/pop
    once per day rather than per tick so the forecast stays believable.
    """
    return [
        WeatherDay(label="今天", condition="晴",   high=28, low=19, pop=5),
        WeatherDay(label="明天", condition="多云", high=26, low=18, pop=20),
        WeatherDay(label="后天", condition="小雨", high=23, low=17, pop=70),
    ]


def default_favorites() -> list[Favorite]:
    """Pinned shortcuts on the Home page quick-access row."""
    return [
        Favorite(deviceId="living.main_light", label="主灯"),
        Favorite(deviceId="living.ac",         label="客厅空调"),
        Favorite(deviceId="living.curtain",    label="窗帘"),
        Favorite(deviceId="bedroom.bedside",   label="床头灯"),
        Favorite(deviceId="kitchen.pendant",   label="厨房吊灯"),
        Favorite(deviceId="study.desklamp",    label="书房台灯"),
    ]


def default_now_playing() -> NowPlaying:
    """Mock music player state. Phase B will wire this up to a real player."""
    return NowPlaying(
        title="夜空中最亮的星",
        artist="逃跑计划",
        album="世界",
        coverColor=0xFF5B8DEF,
        playing=False,
        positionS=42.0,
        durationS=252.0,
    )


# Fake catalog the next/prev buttons cycle through. Mix of pop tracks
# and ambient sounds — ambient sounds have very long "duration" so
# they effectively loop for an hour.
def music_catalog() -> list[NowPlaying]:
    return [
        NowPlaying(title="夜空中最亮的星", artist="逃跑计划",  album="世界",          coverColor=0xFF5B8DEF, playing=False, positionS=0.0, durationS=252.0),
        NowPlaying(title="晴天",           artist="周杰伦",    album="叶惠美",        coverColor=0xFFFFB020, playing=False, positionS=0.0, durationS=269.0),
        NowPlaying(title="起风了",         artist="买辣椒也用券", album="起风了",        coverColor=0xFF34C759, playing=False, positionS=0.0, durationS=326.0),
        NowPlaying(title="平凡之路",       artist="朴树",      album="猎户星座",      coverColor=0xFFFF3B30, playing=False, positionS=0.0, durationS=297.0),
        NowPlaying(title="后来",           artist="刘若英",    album="我等你",        coverColor=0xFFAF52DE, playing=False, positionS=0.0, durationS=344.0),
        # Ambient sounds — long duration so they "loop" in the UI.
        NowPlaying(title="白噪音",         artist="助眠",      album="Ambient",      coverColor=0xFF8E8E93, playing=False, positionS=0.0, durationS=3600.0),
        NowPlaying(title="雨声",           artist="自然",      album="Ambient",      coverColor=0xFF4C6EF5, playing=False, positionS=0.0, durationS=3600.0),
        NowPlaying(title="篝火",           artist="自然",      album="Ambient",      coverColor=0xFFE67E22, playing=False, positionS=0.0, durationS=3600.0),
        NowPlaying(title="咖啡馆氛围",     artist="环境声",    album="Ambient",      coverColor=0xFF8D6E63, playing=False, positionS=0.0, durationS=3600.0),
    ]


def default_family() -> list[FamilyMember]:
    """Mock family presence data. In a real deploy this would come
    from geofencing (Life360/Home Assistant zones) or a mmWave radar
    at the front door.
    """
    return [
        FamilyMember(id="dad",  name="爸爸",   avatarColor=0xFF4C6EF5, present=True,  role="家长"),
        FamilyMember(id="mom",  name="妈妈",   avatarColor=0xFFE91E63, present=True,  role="家长"),
        FamilyMember(id="kid",  name="小明",   avatarColor=0xFFFFB020, present=False, role="学生"),
        FamilyMember(id="gran", name="奶奶",   avatarColor=0xFF34C759, present=True,  role="老人"),
    ]


def default_todos() -> list[Todo]:
    """Seed entries so the TODO widget isn't empty on first boot."""
    now = time.time()
    return [
        Todo(id=1, text="检查扫地机滤网", done=False, createdAt=now - 3600),
        Todo(id=2, text="晚上 7 点给花浇水", done=False, createdAt=now - 1800),
        Todo(id=3, text="买厨房纸巾", done=True, createdAt=now - 86400),
    ]


def default_scenes() -> list[Scene]:
    return [
        Scene(id="home",    name="回家", color=0xFF007AFF),
        Scene(id="away",    name="离家", color=0xFF8E8E93),
        Scene(id="sleep",   name="睡眠", color=0xFFAF52DE),
        Scene(id="theater", name="影院", color=0xFFFF9500),
    ]


def default_automations() -> list[Automation]:
    return [
        Automation(
            id="morning",
            name="晨起唤醒",
            description="每天早上 7:00 打开卧室床头灯、窗帘，空调调至舒适温度",
            trigger="每天 07:00",
            actionSceneId="home",
            enabled=True,
            icon="sunrise",
        ),
        Automation(
            id="sunset_lights",
            name="日落亮灯",
            description="日落后 15 分钟自动打开客厅氛围灯",
            trigger="日落 +15 分钟",
            actionSceneId="home",
            enabled=True,
            icon="sunset",
        ),
        Automation(
            id="motion_kitchen",
            name="厨房人体感应",
            description="厨房检测到人移动时打开吊灯，3 分钟无人自动关闭",
            trigger="厨房运动传感器",
            actionSceneId="home",
            enabled=False,
            icon="motion",
        ),
        Automation(
            id="bedtime",
            name="睡眠模式",
            description="每天 23:30 切换到睡眠场景，关闭主要灯光和电视",
            trigger="每天 23:30",
            actionSceneId="sleep",
            enabled=True,
            icon="alarm",
        ),
        Automation(
            id="arrive_home",
            name="回家亮灯",
            description="摄像头认出第一个家人回家时自动执行回家场景",
            trigger="第一个人回家",
            actionSceneId="home",
            enabled=True,
            icon="door",
        ),
        Automation(
            id="leave_home",
            name="离家关电",
            description="摄像头确认所有人离开时自动执行离家场景",
            trigger="所有人离开",
            actionSceneId="away",
            enabled=True,
            icon="door",
        ),
        Automation(
            id="overheat_protect",
            name="高温保护",
            description="室温超过 30°C 自动打开空调并降至 24°C",
            trigger="室温 > 30°C",
            actionSceneId="home",
            enabled=False,
            icon="temp",
        ),
    ]


# ---------------------------------------------------------------------------
# Scene actions: what each scene actually does to devices when activated.
#
# A scene action is a dict: device_id → {on?: bool, value?: float}
# missing fields are left untouched. State.activate_scene loops over
# the action map and routes each change through the device's driver,
# so a scene that touches MQTT-driven devices will publish to MQTT,
# while one that touches HA-driven devices will hit Home Assistant.
# ---------------------------------------------------------------------------

SceneAction = dict[str, dict]  # device_id -> {"on": bool, "value": float}

def scene_actions() -> dict[str, SceneAction]:
    return {
        # 回家：客厅主灯开亮、空调舒适温度、窗帘开
        "home": {
            "living.main_light": {"on": True, "value": 90},
            "living.ambient":    {"on": True, "value": 60},
            "living.ac":         {"on": True, "value": 24},
            "living.curtain":    {"on": True, "value": 100},
            "living.tv":         {"on": False},
            "bedroom.bedside":   {"on": False},
        },
        # 离家：所有灯关、电视关、空调关、窗帘关
        "away": {
            "living.main_light":  {"on": False},
            "living.ambient":     {"on": False},
            "living.ac":          {"on": False},
            "living.tv":          {"on": False},
            "living.curtain":     {"on": False, "value": 0},
            "bedroom.ceiling":    {"on": False},
            "bedroom.bedside":    {"on": False},
            "bedroom.ac":         {"on": False},
            "kitchen.pendant":    {"on": False},
            "study.desklamp":     {"on": False},
            "study.ac":           {"on": False},
        },
        # 睡眠：所有主灯关，床头灯弱光，空调睡眠温度
        "sleep": {
            "living.main_light":  {"on": False},
            "living.ambient":     {"on": False},
            "living.tv":          {"on": False},
            "bedroom.ceiling":    {"on": False},
            "bedroom.bedside":    {"on": True, "value": 15},
            "bedroom.ac":         {"on": True, "value": 26},
            "bedroom.humidifier": {"on": True, "value": 60},
        },
        # 影院：客厅灯弱光、电视开
        "theater": {
            "living.main_light":  {"on": True, "value": 20},
            "living.ambient":     {"on": True, "value": 40},
            "living.tv":          {"on": True, "value": 65},
            "living.curtain":     {"on": True, "value": 0},
        },
    }
