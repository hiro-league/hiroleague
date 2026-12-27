/// Wire-level constants shared by the Flutter gateway client.
///
/// These values mirror `hiro-channel-sdk` and the schemas under
/// `protocol/`. Keep user-facing domain constants out of this file.
library;

abstract final class UnifiedMessageWire {
  /// The message format this app sends. It reads any second number under the
  /// same first one (a core one step ahead), as the core does (the SDK's
  /// device_versions.py). Before, it dropped every message not exactly "0.1".
  static const version = '0.1';

  static bool readable(Object? version) {
    final m = RegExp(r'^(\d+)\.(\d+)$').firstMatch(version is String ? version : '');
    return m != null && m.group(1) == UnifiedMessageWire.version.split('.').first;
  }

  static const typeMessage = 'message';
  static const typeEvent = 'event';
  static const typeRequest = 'request';
  static const typeResponse = 'response';
  static const typeStream = 'stream';

  static const directionInbound = 'inbound';
  static const directionOutbound = 'outbound';
}

abstract final class ContentWire {
  static const text = 'text';
  static const json = 'json';
  static const image = 'image';
  static const audio = 'audio';
  static const video = 'video';
  static const file = 'file';
  static const location = 'location';
  static const linkCard = 'link_card';
}

abstract final class EventWire {
  static const messageReceived = 'message.received';
  static const messageTranscribed = 'message.transcribed';
  static const messageVoiced = 'message.voiced';
  static const messageContentAdded = 'message.content_added';
  static const messageEmojis = 'message.emojis';
  static const resourceChanged = 'resource.changed';
}

abstract final class GatewayEnvelopeWire {
  static const senderDeviceId = 'sender_device_id';
  static const targetDeviceId = 'target_device_id';
  static const payload = 'payload';
}

abstract final class GatewayAuthWire {
  static const type = 'type';
  static const authChallenge = 'auth_challenge';
  static const authResponse = 'auth_response';
  static const authOk = 'auth_ok';
  static const authFailed = 'auth_failed';
  static const authMode = 'auth_mode';
  static const authModeDevice = 'device';
  static const nonce = 'nonce';
  static const nonceSignature = 'nonce_signature';
  static const attestation = 'attestation';
  static const deviceId = 'device_id';
  static const deviceName = 'device_name';
  static const reason = 'reason';
  // The versions (Ground B phase 3): the app's own in auth_response; the
  // core's and the oldest app it talks to in auth_ok; auth_failed's code when
  // this app is older than that.
  static const appVersion = 'app_version';
  static const coreVersion = 'core_version';
  static const oldestApp = 'oldest_app';
  static const code = 'code';
  static const codeUpdateApp = 'update_app';
}

abstract final class GatewayPairingWire {
  static const pairingRequest = 'pairing_request';
  static const pairingPending = 'pairing_pending';
  static const pairingResponse = 'pairing_response';
}

abstract final class MetadataWire {
  static const chatChannelId = 'chat_channel_id';
  static const replyTo = 'reply_to';
  static const deviceName = 'device_name';
  static const senderDeviceId = 'sender_device_id';
  static const friendlyName = 'friendly_name';
}
