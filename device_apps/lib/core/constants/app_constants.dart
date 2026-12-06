abstract final class AppConstants {
  static const String appName = 'Hiro';
  // The build's version, as the build kit's version rule works it out (dev.sh and `hiro-work up` pass it):
  // 0.1.2+b3 for a release, 0.1.3.dev4+g1a2b3c4d5 for a dev build. "dev" when nothing passed it (a bare flutter run).
  static const String appVersion = String.fromEnvironment('HIRO_VERSION', defaultValue: 'dev');

  // The longest voice note: recording stops by itself then (Michel, Ground B phase 2).
  static const int maxRecordingSeconds = 180;

  // Layout
  static const double wideLayoutBreakpoint = 720.0;

  // Gateway / WebSocket
  static const Duration authTimeout = Duration(seconds: 20);
  static const Duration pairingTimeout = Duration(seconds: 40);
  static const Duration reconnectInitialDelay = Duration(seconds: 2);
  static const Duration reconnectMaxDelay = Duration(seconds: 30);
  static const Duration heartbeatInterval = Duration(seconds: 30);

  // Messaging — wire format (must match hirocli UnifiedMessage schema)
  /// Transport channel name registered on hirocli.
  static const String gatewayChannelName = 'devices';
}
