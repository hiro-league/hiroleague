// The messages a phone sent that the core never confirmed outlive a restart
// (Ground B phase 2): the next run takes them back and sends them again, or
// marks them failed when they are too old or their recording is gone.
//
// The real notifier and outbox run here; the gateway, the device's store and
// its recordings are stand-ins.

import 'dart:convert';
import 'dart:typed_data';

import 'package:device_apps/application/auth/auth_notifier.dart';
import 'package:device_apps/application/auth/auth_state.dart';
import 'package:device_apps/application/gateway/gateway_notifier.dart';
import 'package:device_apps/application/gateway/gateway_state.dart';
import 'package:device_apps/application/messages/message_send_notifier.dart';
import 'package:device_apps/application/policy/policy_notifier.dart';
import 'package:device_apps/core/logging/app_talker.dart';
import 'package:device_apps/data/remote/gateway/gateway_contract.dart';
import 'package:device_apps/data/remote/gateway/unified_message.dart';
import 'package:device_apps/data/repositories/message_repository_impl.dart';
import 'package:device_apps/domain/models/identity/device_identity.dart';
import 'package:device_apps/domain/models/message/message_status.dart';
import 'package:device_apps/domain/repositories/message_repository.dart';
import 'package:device_apps/platform/storage/audio_storage_service.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _channel = 'channel-1';

class _Gateway extends GatewayNotifier {
  final sent = <Map<String, dynamic>>[];
  bool takes = true;

  @override
  GatewayState build() => const GatewayState.connected(deviceId: 'phone-1');

  @override
  bool send(Map<String, dynamic> payload, {String? targetDeviceId}) {
    if (!takes) return false;
    sent.add(payload);
    return true;
  }

  void drop() => state = const GatewayState.disconnected();

  void comeBack() => state = const GatewayState.connected(deviceId: 'phone-1');
}

class _Auth extends AuthNotifier {
  @override
  Future<AuthState> build() async => const AuthState.authenticated(
    DeviceIdentity(
      deviceId: 'phone-1',
      seedBase64: 'seed',
      publicKeyBase64: 'key',
      gatewayUrl: 'ws://127.0.0.1:0',
    ),
  );
}

/// What the device kept from the last run.
class _Store implements MessageRepository {
  _Store(this.kept) {
    for (final m in kept) {
      statuses[m.id] = MessageStatus.sending;
    }
  }

  final List<UnconfirmedMessage> kept;
  final statuses = <String, MessageStatus>{};
  int reads = 0;

  @override
  Future<List<UnconfirmedMessage>> unconfirmedOutbound() async {
    reads++;
    return kept;
  }

  @override
  Future<MessageStatus?> messageStatus(String messageId) async =>
      statuses[messageId];

  @override
  Future<void> updateMessageStatus(
    String messageId,
    MessageStatus status,
  ) async {
    statuses[messageId] = status;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw UnimplementedError('${invocation.memberName}');
}

class _Recordings extends AudioStorageService {
  final files = <String, Uint8List>{};

  @override
  Future<Uint8List?> loadBytes(String localPath) async => files[localPath];
}

UnconfirmedMessage _text(
  String id, {
  Duration age = const Duration(minutes: 1),
}) => UnconfirmedMessage(
  id: id,
  channelId: _channel,
  contentType: ContentWire.text,
  body: 'hello from $id',
  timestamp: DateTime.now().toUtc().subtract(age),
);

UnconfirmedMessage _voice(String id, String path) => UnconfirmedMessage(
  id: id,
  channelId: _channel,
  contentType: ContentWire.audio,
  body: '',
  timestamp: DateTime.now().toUtc().subtract(const Duration(minutes: 1)),
  audio: UnconfirmedAudio(
    localPath: path,
    blobId: 'blob-$id',
    mimeType: 'audio/mp4',
    size: 3,
    durationMs: 1200,
    chunkSize: 3,
    chunkCount: 1,
  ),
);

void main() {
  late _Gateway gateway;
  late _Store store;
  late _Recordings recordings;
  late ProviderContainer container;

  setUpAll(() async {
    await ensureAppTalkerInitialized();
  });

  Future<MessageSendNotifier> start(List<UnconfirmedMessage> kept) async {
    gateway = _Gateway();
    store = _Store(kept);
    recordings = _Recordings();
    container = ProviderContainer(
      overrides: [
        gatewayProvider.overrideWith(() => gateway),
        authProvider.overrideWith(_Auth.new),
        messageRepositoryProvider.overrideWithValue(store),
        audioStorageProvider.overrideWithValue(recordings),
        channelVoiceReplyEnabledProvider(_channel).overrideWithValue(false),
      ],
    );
    addTearDown(container.dispose);
    container.read(gatewayProvider);
    await container.read(authProvider.future);
    return container.read(messageSendProvider.notifier);
  }

  List<UnifiedMessage> sentMessages() =>
      gateway.sent.map(UnifiedMessage.fromJson).toList();

  test(
    'a message left unsent by the last run is sent once the line is up',
    () async {
      final sender = await start([_text('m1'), _text('m2')]);

      await sender.resendUnconfirmed(force: true);

      final sent = sentMessages();
      expect(sent.map((m) => m.routing.id), ['m1', 'm2']);
      expect(sent.first.content.single.body, 'hello from m1');
      expect(sent.first.routing.metadata[MetadataWire.chatChannelId], _channel);
      expect(store.statuses['m1'], MessageStatus.sent);
    },
  );

  test('one written too long ago is marked failed, never sent', () async {
    final sender = await start([
      _text('old', age: const Duration(minutes: 11)),
      _text('fresh'),
    ]);

    await sender.resendUnconfirmed(force: true);

    expect(sentMessages().map((m) => m.routing.id), ['fresh']);
    expect(store.statuses['old'], MessageStatus.failed);
  });

  test(
    'a voice note goes again with its recording, or fails without it',
    () async {
      final sender = await start([
        _voice('kept', '/audio/kept.m4a'),
        _voice('lost', '/audio/lost.m4a'),
      ]);
      recordings.files['/audio/kept.m4a'] = Uint8List.fromList([1, 2, 3]);

      await sender.resendUnconfirmed(force: true);

      final sent = sentMessages();
      expect(sent.map((m) => m.routing.id), ['kept']);
      final item = sent.single.content.single;
      expect(item.contentType, ContentWire.audio);
      expect(base64Decode(item.body), [1, 2, 3]);
      expect(item.metadata['blob_id'], 'blob-kept');
      expect(store.statuses['lost'], MessageStatus.failed);
    },
  );

  test('offline, nothing is taken back and no try is counted', () async {
    final sender = await start([_text('m1')]);
    gateway.drop();

    await sender.resendUnconfirmed(force: true);

    expect(store.reads, 0);
    expect(store.statuses['m1'], MessageStatus.sending);

    // The line coming back sends them on its own.
    gateway.comeBack();
    await pumpEventQueue();
    expect(sentMessages().map((m) => m.routing.id), ['m1']);
  });

  test(
    'the last run is read once, and a confirmed message stops going',
    () async {
      final sender = await start([_text('m1')]);

      await sender.resendUnconfirmed(force: true);
      store.statuses['m1'] = MessageStatus.delivered;
      await sender.resendUnconfirmed(force: true);
      await sender.resendUnconfirmed(force: true);

      expect(store.reads, 1);
      expect(gateway.sent, hasLength(1));
    },
  );

  test('a send the gateway refuses counts no try and stays sending', () async {
    final sender = await start([_text('m1')]);
    gateway.takes = false;

    for (var i = 0; i < 10; i++) {
      await sender.resendUnconfirmed(force: true);
    }

    expect(store.statuses['m1'], MessageStatus.sending);
    gateway.takes = true;
    await sender.resendUnconfirmed(force: true);
    expect(store.statuses['m1'], MessageStatus.sent);
  });
}
