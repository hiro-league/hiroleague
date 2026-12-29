// A message's quote and its emojis on the phone: arriving live, caught up with
// after being away, and sent from here. Every text is made up.

import 'dart:async';
import 'dart:convert';

import 'package:device_apps/application/auth/auth_notifier.dart';
import 'package:device_apps/application/auth/auth_state.dart';
import 'package:device_apps/application/gateway/gateway_notifier.dart';
import 'package:device_apps/application/gateway/gateway_state.dart';
import 'package:device_apps/application/messages/message_send_notifier.dart';
import 'package:device_apps/application/sync/message_history_sync.dart';
import 'package:device_apps/core/errors/app_exception.dart';
import 'package:device_apps/core/logging/app_talker.dart';
import 'package:device_apps/data/local/database/app_database.dart';
import 'package:device_apps/data/remote/gateway/gateway_inbound_frame.dart';
import 'package:device_apps/data/remote/gateway/gateway_request_client.dart';
import 'package:device_apps/data/repositories/message_repository_impl.dart';
import 'package:device_apps/domain/models/identity/device_identity.dart';
import 'package:device_apps/domain/models/message/message.dart';
import 'package:device_apps/domain/models/message/message_marks.dart';
import 'package:device_apps/platform/storage/audio_storage_service.dart';
import 'package:drift/drift.dart' hide isNull;
import 'package:drift/native.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _chat = 'server-42';
const _quote = QuotedMessage(id: 'm1', byHiro: true, words: 'Brave duck!');

class _Gateway extends GatewayNotifier {
  final sent = <Map<String, dynamic>>[];
  Map<String, dynamic> answer = {};

  late final GatewayRequestClient _client = GatewayRequestClient(
    sendFn: (frame) {
      sent.add(frame);
      scheduleMicrotask(
        () => _client.completeRequest(
          frame['request_id'] as String,
          jsonEncode(answer),
        ),
      );
    },
  );

  @override
  GatewayRequestClient? get requestClient => _client;

  @override
  GatewayState build() => const GatewayState.connected(deviceId: 'phone-1');

  @override
  bool send(Map<String, dynamic> payload, {String? targetDeviceId}) {
    sent.add(payload);
    return true;
  }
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

Map<String, dynamic> _frame(
  String id, {
  Object? replyTo,
  Map<String, dynamic>? event,
}) => {
  'version': '0.1',
  'message_type': event == null ? 'message' : 'event',
  'routing': {
    'id': id,
    'channel': 'devices',
    'direction': 'outbound',
    'sender_id': 'server',
    'metadata': {'chat_channel_id': _chat, 'reply_to': ?replyTo},
  },
  'content': [
    if (event == null) {'content_type': 'text', 'body': 'words of $id'},
  ],
  'event': event,
};

void main() {
  late AppDatabase db;
  late StreamController<GatewayInboundFrame> frames;
  late MessageRepositoryImpl repository;

  setUpAll(() async => ensureAppTalkerInitialized());

  setUp(() async {
    db = AppDatabase(NativeDatabase.memory());
    await db
        .into(db.channels)
        .insert(
          ChannelsCompanion.insert(
            id: _chat,
            name: 'Hiro',
            serverId: const Value(42),
          ),
        );
    frames = StreamController<GatewayInboundFrame>.broadcast();
    repository = MessageRepositoryImpl(
      messagesDao: db.messagesDao,
      channelsDao: db.channelsDao,
      attachmentsDao: db.messageAttachmentsDao,
      frameStream: frames.stream,
      audioStorage: AudioStorageService(),
    );
  });

  tearDown(() async {
    repository.dispose();
    await frames.close();
    await db.close();
  });

  Future<void> arrives(Map<String, dynamic> frame) async {
    frames.add(GatewayInboundFrame(senderDeviceId: 'server', payload: frame));
    await Future<void>.delayed(const Duration(milliseconds: 50));
  }

  Future<Map<String, Message>> shown() async => {
    for (final m in await repository.watchMessages(_chat).first) m.id: m,
  };

  Map<String, dynamic> emojis(String id, Object given) => _frame(
    'e1',
    event: {
      'type': 'message.emojis',
      'ref_id': id,
      'data': {'emojis': given},
    },
  );

  test(
    'a live message shows what it replies to, and each change of its emojis',
    () async {
      await arrives(_frame('m1'));
      await arrives(_frame('m2', replyTo: _quote.toJson()));
      await arrives(_frame('m3', replyTo: {'id': 'x', 'by': 'nobody'}));
      expect((await shown()).map((id, m) => MapEntry(id, m.replyTo)), {
        'm1': null,
        'm2': _quote,
        'm3': null,
      });

      await arrives(emojis('m1', {'person': '❤️', 'hiro': '😂'}));
      expect(
        (await shown())['m1']!.emojis,
        const MessageEmojis(person: '❤️', hiro: '😂'),
      );
      await arrives(emojis('m1', <String, String>{}));
      expect((await shown())['m1']!.emojis.isEmpty, isTrue);
    },
  );

  test(
    'a phone that was away gets the quotes, and the emojis of older messages',
    () async {
      await arrives(_frame('m1'));
      await arrives(emojis('m1', {'hiro': '😂'}));
      await MessageHistorySync(
        channelsDao: db.channelsDao,
        messagesDao: db.messagesDao,
        attachmentsDao: db.messageAttachmentsDao,
        requestHistory: (_) async => {
          'data': {
            'messages': [
              {
                'id': 'm2',
                'sender_type': 'agent',
                'sender_id': 'server',
                'created_at': '2026-12-27T10:00:00Z',
                'content': [
                  {'content_type': 'text', 'body': 'words of m2'},
                ],
                'metadata': {'reply_to': _quote.toJson()},
              },
            ],
          },
        },
        requestEmojis: (params) async {
          expect(params, {'channel_id': 42});
          return {
            'data': {
              'emojis': {
                'm1': <String, String>{},
                'm2': {'person': '🎉'},
              },
            },
          };
        },
      ).syncChannel((await db.channelsDao.getById(_chat))!);

      final all = await shown();
      expect(all['m1']!.emojis.isEmpty, isTrue);
      expect(all['m2']!.emojis, const MessageEmojis(person: '🎉'));
      expect(all['m2']!.replyTo, _quote);
    },
  );

  group('sent from here', () {
    late _Gateway gateway;

    Future<MessageSendNotifier> sender() async {
      gateway = _Gateway();
      final container = ProviderContainer(
        overrides: [
          gatewayProvider.overrideWith(() => gateway),
          authProvider.overrideWith(_Auth.new),
          messageRepositoryProvider.overrideWithValue(repository),
          audioStorageProvider.overrideWithValue(AudioStorageService()),
        ],
      );
      addTearDown(container.dispose);
      container.read(gatewayProvider);
      await container.read(authProvider.future);
      return container.read(messageSendProvider.notifier);
    }

    Map<String, dynamic> meta(Map<String, dynamic> frame) =>
        (frame['routing'] as Map)['metadata'] as Map<String, dynamic>;

    test(
      'a reply names its message, also when it is sent again after a restart',
      () async {
        await (await sender()).sendText(
          channelId: _chat,
          text: 'She is',
          replyTo: _quote,
        );
        expect(meta(gateway.sent.single)['reply_to'], _quote.toJson());
        expect((await shown()).values.single.replyTo, _quote);

        final next = await sender();
        await next.resendUnconfirmed(force: true);
        expect(meta(gateway.sent.single)['reply_to'], _quote.toJson());

        gateway.sent.clear();
        await next.sendText(channelId: _chat, text: 'Good night');
        expect(meta(gateway.sent.single).containsKey('reply_to'), isFalse);
      },
    );

    test(
      'an emoji shows once the core has it, and a refusal says why',
      () async {
        await arrives(_frame('m1'));
        final from = await sender();
        gateway.answer = {
          'status': 'ok',
          'data': {
            'emojis': {'person': '❤️'},
          },
        };
        await from.react(channelId: _chat, messageId: 'm1', emoji: '❤️');
        final asked = jsonDecode(
          ((gateway.sent.single['content'] as List).single as Map)['body']
              as String,
        );
        expect(asked, {
          'method': 'messages.react',
          'params': {'channel_id': 42, 'message_id': 'm1', 'emoji': '❤️'},
        });
        expect((await shown())['m1']!.emojis.person, '❤️');

        gateway.answer = {
          'status': 'error',
          'error': {
            'code': 'invalid',
            'message': "That message isn't in this chat.",
          },
        };
        await expectLater(
          from.react(channelId: _chat, messageId: 'm1', emoji: ''),
          throwsA(
            isA<AppException>().having(
              (e) => e.message,
              'message',
              "That message isn't in this chat.",
            ),
          ),
        );
        expect((await shown())['m1']!.emojis.person, '❤️');
      },
    );
  });
}
