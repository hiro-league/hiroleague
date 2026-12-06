import 'package:drift/drift.dart';
import 'package:drift_flutter/drift_flutter.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:riverpod_annotation/riverpod_annotation.dart';

import 'daos/channels_dao.dart';
import 'daos/message_attachments_dao.dart';
import 'daos/messages_dao.dart';
import 'tables/channels_table.dart';
import 'tables/message_attachments_table.dart';
import 'tables/messages_table.dart';

part 'app_database.g.dart';

@DriftDatabase(
  tables: [Channels, Messages, MessageAttachments],
  daos: [ChannelsDao, MessagesDao, MessageAttachmentsDao],
)
class AppDatabase extends _$AppDatabase {
  AppDatabase([QueryExecutor? executor]) : super(executor ?? _openExecutor());

  @override
  int get schemaVersion => 9;

  /// Removes every chat, message and attachment kept on this device (the
  /// person disconnected and chose to remove their chats).
  Future<void> clearAll() => transaction(() async {
    for (final table in allTables) {
      await delete(table).go();
    }
  });

  /// The first version whose rows every later upgrade keeps.
  static const keptFromVersion = 9;

  @override
  MigrationStrategy get migration => MigrationStrategy(
    onCreate: (m) => m.createAll(),
    onUpgrade: (m, from, to) async {
      if (from < keptFromVersion) {
        // Databases from before version 9 are dev copies: made again.
        for (final table in allTables) {
          await m.deleteTable(table.actualTableName);
        }
        await m.createAll();
        return;
      }
      // From version 9 on, every change keeps the rows: unsent messages, where
      // each chat's history stopped, and the attachments (Ground B phase 2).
      // Each new version adds its own step here, in order, with what it adds
      // (for example `if (from < 10) await m.addColumn(messages, messages.x);`).
    },
  );
}

/// Picks the correct QueryExecutor for the current platform.
/// On web, DriftWebOptions are required by drift_flutter; sqlite3.wasm and
/// drift_worker.dart.js must be served from the same origin as the app.
QueryExecutor _openExecutor() {
  if (kIsWeb) {
    return driftDatabase(
      name: 'device_apps',
      web: DriftWebOptions(
        sqlite3Wasm: Uri.parse('sqlite3.wasm'),
        driftWorker: Uri.parse('drift_worker.dart.js'),
      ),
    );
  }
  return driftDatabase(name: 'device_apps');
}

@Riverpod(keepAlive: true)
AppDatabase appDatabase(Ref ref) {
  final db = AppDatabase();
  ref.onDispose(db.close);
  return db;
}
