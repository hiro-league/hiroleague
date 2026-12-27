// An upgrade of the phone's own database keeps every row (from version 9 on).

import 'dart:io';

import 'package:device_apps/data/local/database/app_database.dart';
import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('what Hiro started, filed under a bare number, goes back to its chat', () async {
    final folder = await Directory.systemTemp.createTemp('hiro_upgrade');
    addTearDown(() => folder.delete(recursive: true));
    final file = File('${folder.path}/device_apps.sqlite');

    final before = AppDatabase(NativeDatabase(file));
    for (final (id, chat) in [
      ('reminder', '1'),
      ('wake', '12'),
      ('reply', 'server-1'),
      ('own', 'local-3'),
    ]) {
      await before.messagesDao.insertMessage(
        MessagesCompanion.insert(
          id: id,
          channelId: chat,
          senderId: 'server',
          contentType: 'text',
          body: 'words of $id',
          timestampMs: 1000,
          status: 'delivered',
        ),
      );
    }
    // As version 9 had it: no quotes and no emojis
    for (final column in ['reply_to', 'emojis']) {
      await before.customStatement('ALTER TABLE messages DROP COLUMN $column');
    }
    await before.customStatement('PRAGMA user_version = 9');
    await before.close();

    final after = AppDatabase(NativeDatabase(file));
    final rows = await after.select(after.messages).get();
    expect(
      {for (final row in rows) row.id: (row.channelId, row.body)},
      {
        'reminder': ('server-1', 'words of reminder'),
        'wake': ('server-12', 'words of wake'),
        'reply': ('server-1', 'words of reply'),
        'own': ('local-3', 'words of own'),
      },
    );
    await after.messagesDao.updateEmojis('wake', '{"hiro":"❤️"}');
    expect((await after.messagesDao.getById('wake'))?.emojis, '{"hiro":"❤️"}');
    await after.close();
  });
}
