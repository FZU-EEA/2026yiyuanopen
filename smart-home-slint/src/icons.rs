//! Material Icons codepoint map.
//!
//! Built from the Flutter SDK codepoints file at
//! `~/flutter/bin/cache/artifacts/material_fonts/codepoints`. All
//! codepoints are the `_baseline` or `_outlined` variant that the
//! Flutter UI uses (Icons.xxx → _baseline, Icons.xxx_outlined →
//! _outlined). The bundled font `assets/MaterialIcons-Regular.otf`
//! contains all glyphs.
//!
//! Unknown icon names fall back to `home_outlined` so a missing
//! mapping never renders as a tofu box.

/// Returns the Material Icons codepoint as a char for the given icon
/// name. Matches Flutter's `Icons.<name>` identifier.
pub fn icon_char(name: &str) -> char {
    match name {
        // ----- Bottom nav -----
        "home_outlined" => '\u{f107}',
        "bolt_outlined" => '\u{eedd}',
        "smart_toy_outlined" => '\u{f3a8}',
        "shield_outlined" => '\u{f379}',
        "settings_outlined" => '\u{f36e}',

        // ----- Device types (outlined variants match Flutter _iconFor) -----
        "lightbulb_outline" => '\u{e37c}',
        "lightbulb" => '\u{e37b}',
        "ac_unit" => '\u{e037}',
        "tv" => '\u{e687}',
        "tv_outlined" => '\u{f46b}',
        "blinds" => '\u{f078f}',
        "blinds_closed" => '\u{f0790}',
        "blinds_outlined" => '\u{f06e0}',
        "water_drop_outlined" => '\u{f0695}',
        "air" => '\u{e064}',
        "air_outlined" => '\u{ee55}',
        "opacity" => '\u{e459}',
        "speaker" => '\u{e5db}',
        "speaker_outlined" => '\u{f3c1}',
        "device_unknown" => '\u{e1ca}',
        "lock_outline" => '\u{e3b1}',
        "lock_open_outlined" => '\u{f196}',
        "videocam_outlined" => '\u{f48c}',
        "videocam_off_outlined" => '\u{f48b}',
        "cleaning_services_outlined" => '\u{ef56}',
        "toys_outlined" => '\u{f455}',
        "water_outlined" => '\u{f4b4}',
        "auto_awesome_outlined" => '\u{eea9}',

        // ----- Lock screen hero pills -----
        "thermostat" => '\u{e656}',
        "bolt" => '\u{e0ee}',
        "devices_other_outlined" => '\u{efba}',
        "blur_on" => '\u{e0ed}',
        "keyboard_arrow_up_rounded" => '\u{f82e}',

        // ----- Activity categories -----
        "history" => '\u{e314}',
        "alarm_outlined" => '\u{ee66}',
        "directions_run_outlined" => '\u{efcb}',
        "wb_twilight_outlined" => '\u{f4bd}',
        "nightlight_outlined" => '\u{f214}',
        "sensor_door_outlined" => '\u{f357}',
        "thermostat_outlined" => '\u{f43a}',
        "motion_photos_on_outlined" => '\u{f1ed}',
        "doorbell_outlined" => '\u{efed}',
        "directions_run" => '\u{e1dc}',

        // ----- Security modes -----
        "directions_walk" => '\u{e1e1}',

        // ----- Dialogs / UI chrome -----
        "close" => '\u{e16a}',
        "close_rounded" => '\u{f647}',
        "open_in_full" => '\u{e45b}',

        // ----- Music -----
        "music_note" => '\u{e415}',
        "music_note_outlined" => '\u{f1fb}',
        "play_arrow" => '\u{e4cb}',
        "pause" => '\u{e47c}',
        "skip_next" => '\u{e5bd}',
        "skip_previous" => '\u{e5be}',

        // ----- Family presence -----
        "person_outline" => '\u{e497}',
        "person" => '\u{e491}',

        // ----- Energy tab -----
        "payments_outlined" => '\u{f266}',
        "eco_outlined" => '\u{f005}',

        // ----- BLE / connectivity -----
        "bluetooth" => '\u{e0e4}',
        "bluetooth_disabled" => '\u{e0e7}',
        // Settings-tab Bluetooth section glyphs (bluetooth-dialog.slint
        // / settings-page.slint embed these as `\u{...}` literals).
        "bluetooth_connected" => '\u{e1a8}',
        "link" => '\u{e88f}',
        "signal_cellular_4_bar" => '\u{e5a6}',
        // ----- MQTT tab (Team 4) -----
        // `router` — antenna/broker glyph for the MQTT bottom-nav tab.
        "router" => '\u{e328}',
        "wifi_tethering" => '\u{e1e9}',
        // ----- Settings / WiFi -----
        "wifi" => '\u{e63e}',
        "wifi_off" => '\u{e648}',
        "refresh" => '\u{e5d5}',

        // ----- Weather (forecast chips on lock/briefing) -----
        "wb_sunny_outlined" => '\u{f4bc}',
        "wb_cloudy_outlined" => '\u{f4b8}',
        "filter_drama_outlined" => '\u{f06b}',
        "cloud_outlined" => '\u{ef62}',
        "umbrella_outlined" => '\u{f46d}',
        "science_outlined" => '\u{f33d}',

        // ----- Misc used across screens -----
        "satellite_alt" => '\u{f322}',
        "mic" => '\u{e3c9}',
        "mic_none" => '\u{e3ca}',
        "power_settings_new" => '\u{e8ac}',
        "schedule_outlined" => '\u{ef94}',

        // ----- UI-chrome glyphs used by .slint components (Team UI fix)
        // These are the _filled_ Material Icons variants embedded
        // directly as `\u{...}` literals in the .slint files (device
        // card buttons, TV/AC dialogs, doorbell overlay, energy cards).
        // All verified present in assets/MaterialIcons-Regular.otf.
        "schedule" => '\u{e8b5}',              // device-card timer button
        "more_horiz" => '\u{e5d3}',            // device-card details button
        // d-pad arrows (xiaomi / tv remote). Codepoints verified
        // against the bundled font's cmap with fonttools — this font
        // numbers glyphs as `<name>_baseline`, so the standard
        // Material Icons codepoints do NOT apply. The previous values
        // (e313/e314/e315/e316) were a copy-paste mistake: they map to
        // `hiking` / `history` / `history_edu` / `history_toggle_off`
        // in this font. The `keyboard_arrow_*_baseline` glyphs are:
        "keyboard_arrow_up" => '\u{e356}',     // d-pad up
        "keyboard_arrow_down" => '\u{e353}',   // d-pad down
        "keyboard_arrow_left" => '\u{e354}',   // d-pad left
        "keyboard_arrow_right" => '\u{e355}',  // d-pad right
        "arrow_back" => '\u{e5c4}',            // tv-remote back key
        "tv_filled" => '\u{e333}',             // tv-remote header icon
        "home_filled" => '\u{e88a}',           // tv-remote home key
        "volume_off" => '\u{e04f}',            // tv-remote mute key
        "menu" => '\u{e5d2}',                  // tv-remote menu key
        "skip_previous_filled" => '\u{e045}',  // tv-remote prev key
        "skip_next_filled" => '\u{e044}',      // tv-remote next key
        "ac_unit_filled" => '\u{e037}',        // ac-panel header icon
        "thermostat_filled" => '\u{e1ff}',     // ac-panel room-temp row
        "water_drop" => '\u{e798}',            // ac-panel humidity row
        "videocam_off" => '\u{e04c}',          // camera/doorbell offline
        "notifications_active" => '\u{e7f7}',  // doorbell overlay header
        "call" => '\u{e0b0}',                  // doorbell answer button
        "lock_open" => '\u{e898}',             // doorbell unlock button
        "bolt_filled" => '\u{ea0b}',           // energy realtime-power card
        "payments_filled" => '\u{ef63}',       // energy cost card
        "eco_filled" => '\u{ea35}',            // energy CO2 card
        "device_unknown_filled" => '\u{e1ca}', // device-card default icon
        "lock_open_filled" => '\u{e898}',      // security "撤防" mode tile
        "directions_walk_filled" => '\u{e554}',// security "离家" mode tile
        "bedtime" => '\u{ea19}',               // security "睡眠" mode tile

        _ => '\u{f107}', // home_outlined fallback
    }
}

/// Map a backend device "type" short string to the Material Icon
/// name that matches the Flutter version. Mirrors
/// `_DeviceIcon._iconFor` in lib/main.dart.
pub fn device_type_to_icon_name(ty: &str) -> &'static str {
    match ty {
        "light" | "lamp" => "lightbulb_outline",
        "ac" | "aircon" => "ac_unit",
        "tv" => "tv",
        "curtain" | "blind" => "blinds",
        "robot" => "smart_toy_outlined",
        "humi" | "humidifier" => "water_drop_outlined",
        "fan" => "air",
        "water" => "opacity",
        "speaker" | "music" => "speaker",
        "lock" | "door" => "lock_outline",
        "camera" => "videocam_outlined",
        "plug" | "outlet" => "bolt_outlined",
        _ => "device_unknown",
    }
}

/// Icon name for a "room" id — matches the sidebar's implicit mapping
/// from Flutter. Flutter doesn't actually render a per-room icon in
/// the sidebar (rooms are text-only). We keep one because the Slint
/// RoomRow component still has an icon slot; using generic door/home
/// for each room type.
pub fn room_icon_name(id: &str) -> &'static str {
    match id {
        "living" => "home_outlined",
        "bedroom" | "master" => "nightlight_outlined",
        "kitchen" => "eco_outlined",
        "bathroom" => "water_drop_outlined",
        "study" => "auto_awesome_outlined",
        "balcony" => "wb_sunny_outlined",
        "entrance" => "sensor_door_outlined",
        "dining" => "eco_outlined",
        _ => "home_outlined",
    }
}

/// Icon name for a scene id — Flutter sidebar uses a colored dot, but
/// the detail dialog + some list tiles render an icon. Keep this
/// mapping for dialog/tile use.
pub fn scene_icon_name(id: &str) -> &'static str {
    match id {
        "home" => "home_outlined",
        "away" => "directions_walk",
        "night" | "sleep" => "nightlight_outlined",
        "morning" => "wb_twilight_outlined",
        "movie" | "theater" => "tv_outlined",
        "work" => "auto_awesome_outlined",
        "party" => "music_note",
        "reading" => "auto_awesome_outlined",
        _ => "auto_awesome_outlined",
    }
}

/// Icon name for a backend `ActivityEntry.icon` string (light / ac /
/// music / scene / …). Mirrors the Flutter _iconFor in
/// _NotificationBanner.
pub fn activity_icon_name(icon: &str) -> &'static str {
    match icon {
        "light" => "lightbulb_outline",
        "ac" => "ac_unit",
        "tv" => "tv",
        "curtain" => "blinds",
        "robot" => "smart_toy_outlined",
        "humi" => "water_drop_outlined",
        "fan" => "air",
        "water" => "opacity",
        "speaker" => "speaker",
        "scene" => "auto_awesome_outlined",
        "auto" => "smart_toy_outlined",
        "music" => "music_note",
        "info" => "history",
        _ => "bolt",
    }
}

/// Icon name for an automation kind (alarm / motion / sunrise / …).
/// Mirrors the Flutter helper at ~lib/main.dart:2774.
pub fn automation_icon_name(kind: &str) -> &'static str {
    match kind {
        "alarm" => "alarm_outlined",
        "motion" => "directions_run_outlined",
        "sunrise" => "wb_twilight_outlined",
        "sunset" => "nightlight_outlined",
        "door" => "sensor_door_outlined",
        "temp" => "thermostat_outlined",
        _ => "smart_toy_outlined",
    }
}

/// Icon name for a motion-event kind (doorbell / door_open / motion).
pub fn motion_kind_icon_name(kind: &str) -> &'static str {
    match kind {
        "doorbell" => "doorbell_outlined",
        "door_open" => "sensor_door_outlined",
        _ => "directions_run",
    }
}

/// Material Icons codepoint for a Chinese weather condition label
/// (Flutter backend sends localized strings like "晴"/"多云"/"小雨").
/// Matches the mapping used by the Flutter lock-screen weather card.
pub fn weather_icon_for(condition: &str) -> char {
    match condition {
        "晴" => icon_char("wb_sunny_outlined"),
        "多云" => icon_char("wb_cloudy_outlined"),
        "阴" => icon_char("cloud_outlined"),
        "小雨" | "中雨" | "大雨" | "阵雨" | "雷阵雨" => icon_char("umbrella_outlined"),
        "雪" | "小雪" | "中雪" | "大雪" => icon_char("ac_unit"),
        "雾" | "霾" => icon_char("filter_drama_outlined"),
        _ => icon_char("wb_sunny_outlined"),
    }
}
