//! Device registry — the sources the hub connects to and the gateway beacon
//! it only watches. UUIDs match the device protocol specs in `docs/`.

use bluer::Uuid;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Hand {
    Left,
    Right,
}

/// What kind of source a connection is — drives how the hub routes its frames.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SourceKind {
    /// Bike telemetry (`ar-network-spec/20-ble-helmet-protocol.md`).
    Helmet,
    /// Control glove (`ar-network-spec/21-ble-glove-protocol.md`).
    Glove(Hand),
    /// Omnidirectional radar threat ring (`ar-network-spec/23-ble-radar-protocol.md`).
    /// Notify-only; its `RADAR:`/`RADAR_OK:` lines relay to the same socket as
    /// helmet telemetry. Does NOT participate in mode arbitration.
    Radar,
}

/// A subscribable source: acceptable GAP names + GATT service/characteristic.
#[derive(Clone, Copy)]
pub struct SourceSpec {
    pub kind: SourceKind,
    pub label: &'static str,
    pub names: &'static [&'static str],
    pub service: Uuid,
    pub characteristic: Uuid,
}

// Helmet GATT (legacy XR_HUD_ESP32 UUIDs, reused per the V2 spec).
const HELMET_SVC: u128 = 0x4fafc201_1fb5_459e_8fcc_c5c9c331914b;
const HELMET_CHR: u128 = 0xbeb5483e_36e1_4688_b7f5_ea07361b26a8;
// Glove GATT (project-local, ar-network-spec/21-ble-glove-protocol.md).
const GLOVE_SVC: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0001;
const GLOVE_INPUT_CHR: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0002;
// Radar GATT (omni threat ring, ar-network-spec/23-ble-radar-protocol.md).
const RADAR_SVC: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0005;
const RADAR_CHR: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0006;

/// Network-membership service UUID advertised by EVERY device in this AR
/// network (helmet, both gloves, gateway). The central filters discovery on
/// it so a crowded RF environment — many foreign BLE devices — is rejected at
/// the controller, not in our code. See ar-network-spec/10-ble-connection-scheme.md.
pub const AR_NET_SVC: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0000;

/// UUIDs to seed the BlueZ discovery filter with: the membership marker plus
/// every connectable source's service. A device is surfaced if it advertises
/// any of these — so foreign devices never reach our scan loop.
///
/// RADAR_SVC was missing here until 2026-07-19: the omni radar (GAP "ar_radar")
/// was then only findable via the membership marker, so a crowded scan window
/// could drop it before its advert surfaced ("有时候连不到"). Per
/// ar-network-spec/23-ble-radar-protocol.md:82 the filter must carry
/// {membership, radar-svc}. Callers iterate this array, so its length is free
/// to grow — see ble::apply_discovery_filter (`.into_iter().collect()`).
pub fn discovery_uuids() -> [Uuid; 4] {
    [
        Uuid::from_u128(AR_NET_SVC),
        Uuid::from_u128(HELMET_SVC),
        Uuid::from_u128(GLOVE_SVC),
        Uuid::from_u128(RADAR_SVC),
    ]
}

/// Sources the hub holds connections to (input plane + telemetry).
pub const SOURCES: &[SourceSpec] = &[
    SourceSpec {
        kind: SourceKind::Helmet,
        label: "helmet",
        names: &["200helmet", "XR_HUD_ESP32"],
        service: Uuid::from_u128(HELMET_SVC),
        characteristic: Uuid::from_u128(HELMET_CHR),
    },
    SourceSpec {
        kind: SourceKind::Glove(Hand::Left),
        label: "glove_L",
        names: &["glove_L"],
        service: Uuid::from_u128(GLOVE_SVC),
        characteristic: Uuid::from_u128(GLOVE_INPUT_CHR),
    },
    SourceSpec {
        kind: SourceKind::Glove(Hand::Right),
        label: "glove_R",
        names: &["glove_R"],
        service: Uuid::from_u128(GLOVE_SVC),
        characteristic: Uuid::from_u128(GLOVE_INPUT_CHR),
    },
    SourceSpec {
        kind: SourceKind::Radar,
        label: "radar",
        names: &["ar_radar"],
        service: Uuid::from_u128(RADAR_SVC),
        characteristic: Uuid::from_u128(RADAR_CHR),
    },
];

/// Gateway BLE advert name. Retained for reference / membership-UUID docs;
/// home presence is now keyed on the home WiFi SSID (home.rs), not this weak
/// beacon. Matches smart-home-backend/tools/ar-provision-bringup.sh.
#[allow(dead_code)]
pub const GATEWAY_NAME: &str = "qsm368_home";
