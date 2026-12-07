import 'package:device_apps/data/local/database/app_database.dart';
import 'package:drift/drift.dart' show Value;
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  late AppDatabase db;

  setUp(() {
    db = AppDatabase(NativeDatabase.memory());
  });

  tearDown(() async {
    await db.close();
  });

  Future<void> insert(String id, String status) => db.messagesDao.insertMessage(
    MessagesCompanion.insert(
      id: id,
      channelId: 'channel-1',
      senderId: 'device',
      contentType: 'text',
      body: 'hello',
      timestampMs: 1000,
      status: status,
    ),
  );

  Future<void> insertOutbound(String id, String status, int at) =>
      db.messagesDao.insertMessage(
        MessagesCompanion.insert(
          id: id,
          channelId: 'channel-1',
          senderId: 'device',
          contentType: 'text',
          body: 'hello',
          timestampMs: at,
          status: status,
          isOutbound: const Value(true),
        ),
      );

  Future<String> statusOf(String id) async => (await (db.select(
    db.messages,
  )..where((m) => m.id.equals(id))).getSingle()).status;

  test('markDeliveredIfWaiting raises only a message still waiting', () async {
    await insert('waiting', 'sent');
    await insert('read', 'read');

    for (final id in ['waiting', 'read']) {
      await db.messagesDao.markDeliveredIfWaiting(id, [
        'sending',
        'sent',
        'failed',
      ], 'delivered');
    }

    expect(await statusOf('waiting'), 'delivered');
    expect(await statusOf('read'), 'read');
  });

  test('clearAll removes every chat and message', () async {
    await db
        .into(db.channels)
        .insert(ChannelsCompanion.insert(id: 'channel-1', name: 'Hiro'));
    await insert('m1', 'sent');

    await db.clearAll();

    expect(await db.select(db.channels).get(), isEmpty);
    expect(await db.select(db.messages).get(), isEmpty);
  });

  test(
    "unconfirmedOutbound lists only this device's waiting messages, oldest first",
    () async {
      await insertOutbound('later', 'sent', 3000);
      await insertOutbound('first', 'sending', 1000);
      await insertOutbound('confirmed', 'delivered', 2000);
      await insertOutbound('failed', 'failed', 2500);
      await insert('from-hiro', 'sent');

      final rows = await db.messagesDao.unconfirmedOutbound([
        'sending',
        'sent',
      ]);

      expect(rows.map((r) => r.id), ['first', 'later']);
    },
  );
}
