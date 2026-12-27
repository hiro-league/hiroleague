// A link's card reaches this phone in three ways: the event that says it
// joined its message, a message that waited for the phone, and the history.

import 'dart:async';

import 'package:device_apps/application/sync/message_history_sync.dart';
import 'package:device_apps/core/logging/app_talker.dart';
import 'package:device_apps/data/local/database/app_database.dart';
import 'package:device_apps/data/remote/gateway/gateway_inbound_frame.dart';
import 'package:device_apps/data/repositories/message_repository_impl.dart';
import 'package:device_apps/domain/models/message/link_card.dart';
import 'package:device_apps/domain/models/message/message_content.dart';
import 'package:device_apps/platform/storage/audio_storage_service.dart';
import 'package:drift/drift.dart' hide isNull;
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _card({bool picture = true}) => {
  'content_type': 'link_card',
  'body': 'message_attachment:m1:1',
  'metadata': {
    'url': 'https://films.example/a',
    'title': 'Arrival',
    'line': 'A film.',
    if (picture) ...{
      'blob_id': 'sha256:1',
      'size': 10,
      'media_type': 'image/jpeg',
      'chunk_size': 49152,
      'chunk_count': 1,
      'width': 600,
      'height': 315,
    },
  },
};

const _words = {'content_type': 'text', 'body': 'See https://films.example/a'};

Map<String, dynamic> _frame(String type, {List<Object>? content, Object? event}) => {
  'version': '0.1',
  'message_type': type,
  'routing': {
    'id': type == 'event' ? 'e1' : 'm1',
    'channel': 'devices',
    'direction': 'outbound',
    'sender_id': 'server',
    'timestamp': '2026-12-23T10:00:00Z',
    'metadata': {'chat_channel_id': 'server-42'},
  },
  'content': content ?? <Object>[],
  'event': event,
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late AppDatabase db;
  late StreamController<GatewayInboundFrame> frames;
  late MessageRepositoryImpl repository;
  var toFetch = 0;

  setUpAll(() async => ensureAppTalkerInitialized());

  setUp(() async {
    toFetch = 0;
    db = AppDatabase(NativeDatabase.memory());
    await db.into(db.channels).insert(
      ChannelsCompanion.insert(id: 'server-42', name: 'Hiro', serverId: const Value(42)),
    );
    frames = StreamController<GatewayInboundFrame>.broadcast();
    repository = MessageRepositoryImpl(
      messagesDao: db.messagesDao,
      channelsDao: db.channelsDao,
      attachmentsDao: db.messageAttachmentsDao,
      frameStream: frames.stream,
      audioStorage: AudioStorageService(),
      onFileToFetch: () => toFetch += 1,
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

  Future<LinkCard?> shown() async {
    final messages = await repository.watchMessages('server-42').first;
    // The attachments are read beside the messages: the last word has both
    final all = await repository
        .watchMessages('server-42')
        .timeout(const Duration(milliseconds: 100), onTimeout: (s) => s.close())
        .toList();
    expect(messages, isNotEmpty);
    return (all.last.single.content as TextContent).card;
  }

  Map<String, dynamic> joined(Map<String, dynamic> card) => _frame(
    'event',
    event: {'type': 'message.content_added', 'ref_id': 'm1', 'data': card},
  );

  test('a card joins a message already shown, and its picture is fetched', () async {
    await arrives(_frame('message', content: [_words]));
    expect(await shown(), isNull);
    await arrives(joined(_card()));
    var card = (await shown())!;
    expect((card.url, card.title, card.line, card.picture), (
      'https://films.example/a',
      'Arrival',
      'A film.',
      null,
    ));
    expect(toFetch, 1);
    await db.messageAttachmentsDao.markReady('m1', 1, '/kept/m1_1.jpg');
    // Told twice, it stays as it is
    await arrives(joined(_card()));
    card = (await shown())!;
    expect(card.picture, '/kept/m1_1.jpg');
  });

  test('a card with no picture has nothing to fetch', () async {
    await arrives(_frame('message', content: [_words]));
    await arrives(joined(_card(picture: false)));
    expect((await shown())!.title, 'Arrival');
    expect(toFetch, 0);
    expect(await db.messageAttachmentsDao.getFetchCandidates(nowMs: 0), isEmpty);
  });

  test('a message that waited for this phone brings its card', () async {
    await arrives(_frame('message', content: [_words, _card()]));
    expect((await shown())!.title, 'Arrival');
    expect(toFetch, 1);
  });

  test('a card of an unknown message, or one that says nothing, is left out', () async {
    await arrives(joined(_card()));
    await arrives(_frame('message', content: [_words]));
    await arrives(joined({'content_type': 'link_card', 'body': 'message_attachment:m1:1', 'metadata': {'url': 'x'}}));
    await arrives(joined({'content_type': 'image', 'body': 'message_attachment:m1:1', 'metadata': {}}));
    expect(await shown(), isNull);
  });

  test('a phone that was away when the card joined gets it as it catches up', () async {
    var content = <Object>[_words];
    final asked = <Map<String, dynamic>>[];
    final sync = MessageHistorySync(
      channelsDao: db.channelsDao,
      messagesDao: db.messagesDao,
      attachmentsDao: db.messageAttachmentsDao,
      requestEmojis: (_) async => {'status': 'ok', 'data': {'emojis': {}}},
      requestHistory: (params) async {
        asked.add(params);
        final after = DateTime.tryParse(params['after']?.toString() ?? '');
        final sent = DateTime.utc(2026, 12, 23, 10);
        return {
          'data': {
            'messages': [
              if (after == null || sent.isAfter(after))
                {
                  'id': 'm1',
                  'sender_type': 'agent',
                  'sender_id': 'server',
                  'created_at': '2026-12-23T10:00:00Z',
                  'content': content,
                },
            ],
          },
        };
      },
    );
    Future<void> catchUp() async => sync.syncChannel((await db.channelsDao.getById('server-42'))!);

    await catchUp();
    expect(await shown(), isNull);
    content = [_words, _card()];
    await catchUp();
    expect((await shown())!.title, 'Arrival');
    expect(asked.last.containsKey('after_id'), isFalse);
    expect(await db.messageAttachmentsDao.getFetchCandidates(nowMs: 0), hasLength(1));
  });
}
