// Colors and spacing for the smart home UI.
//
// Designed as a one-file palette so non-coder UI AIs can tweak the look
// without touching layout code. Change values here and re-deploy.

import 'package:flutter/material.dart';

class AppColors {
  // Warm background gradient (top -> bottom).
  static const bg1 = Color(0xFFF5EEE6);
  static const bg2 = Color(0xFFE8E4F2);
  static const bg3 = Color(0xFFD9E9F4);
  static const ambientGold = Color(0x55FFD782);
  static const ambientSky = Color(0x554AAAF8);
  static const ambientMint = Color(0x5546CFA7);

  // Cards.
  static const card = Color(0xFFFFFFFF);
  static const cardShadow = Color(0xFFC3C0CD);
  static const cardShadowStrong = Color(0x2F736B85);

  // Sidebar background (frosted glass target color).
  static const sidebarBg = Color(0xA8FFF9F2);
  static const sidebarBorder = Color(0x99FFFFFF);
  static const glassCard = Color(0x9EFFFFFF);
  static const glassCardOff = Color(0x88FCFAF7);
  static const glassStroke = Color(0x7AFFFFFF);
  static const glassHighlight = Color(0xA6FFFFFF);
  static const overlayDark = Color(0x120A1220);

  // Accent palette (borrowed from iOS system colors).
  static const accent = Color(0xFF007AFF);
  static const warm   = Color(0xFFFF9500);
  static const purple = Color(0xFFAF52DE);
  static const green  = Color(0xFF34C759);
  static const teal   = Color(0xFF5AC8FA);

  // Text hierarchy (highest to lowest contrast).
  static const text1 = Color(0xFF1C1C1E);
  static const text2 = Color(0xFF3C3C43);
  static const text3 = Color(0xFF8E8E93);
  static const text4 = Color(0xFFAEAEB2);

  // Separator line color.
  static const separator = Color(0xFFDCDAE1);

  // Off state pill background.
  static const pillOff = Color(0xFFE8E6EE);

  // Per-device-type tint: (bg, fg) pair.
  // bg is the subtle card tint when the device is ON,
  // fg is the accent used for the icon + value text.
  static const Map<String, List<Color>> deviceTint = {
    'light':   [Color(0xFFFFF8E4), Color(0xFFFFC332)],
    'ac':      [Color(0xFFE4F2FF), Color(0xFF46AAFF)],
    'tv':      [Color(0xFFE4FAE8), Color(0xFF32C35F)],
    'curtain': [Color(0xFFE8F8E8), Color(0xFF78C378)],
    'robot':   [Color(0xFFFFEEE1), Color(0xFFFF9B32)],
    'humi':    [Color(0xFFE4EEFF), Color(0xFF55AFFF)],
    'fan':     [Color(0xFFEEEBF5), Color(0xFF9B96AC)],
    'water':   [Color(0xFFE4F2FF), Color(0xFF4BB4FF)],
    'speaker': [Color(0xFFEEE6FF), Color(0xFF915FEB)],
  };
}

/// Layout metrics. Tweak here, all widgets re-flow automatically.
class AppMetrics {
  static const double sidebarWidth = 240;
  static const double cardHeight = 148;
  static const double cardGap = 16;
  static const int cardColumns = 3;
  static const double pageEdge = 28;
  static const double panelRadius = 28;
  static const double cardRadius = 24;
  static const double sidebarInset = 12;
  static const double sidebarBlur = 12;
  static const double cardBlur = 0;
  static const double dialogWidth = 456;
  static const double dialogBlur = 16;
  static const double dialogRadius = 38;
  static const double dialogSectionRadius = 26;
  static const double dialogChipRadius = 20;
}
