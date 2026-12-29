import 'package:drift/drift.dart';

import '../app_database.dart';
import '../tables/messages_table.dart';

part 'messages_dao.g.dart';

@DriftAccessor(tables: [Messages])
class MessagesDao extends DatabaseAccessor<AppDatabase>
    with _$MessagesDaoMixin {
  MessagesDao(super.db);

  Stream<List<MessageRecord>> watchChannelMessages(String channelId) {
    return (select(messages)
          ..where((m) => m.channelId.equals(channelId))
          ..orderBy([
            (m) =>
                OrderingTerm(expression: m.timestampMs, mode: OrderingMode.asc),
          ]))
        .watch();
  }

  Future<void> insertMessage(MessagesCompanion companion) async {
    await into(messages).insertOnConflictUpdate(companion);
  }

  Future<void> insertMessageOrIgnore(MessagesCompanion companion) async {
    await into(messages).insert(companion, mode: InsertMode.insertOrIgnore);
  }

  /// Marks a message delivered when it is still waiting for the core's
  /// confirmation ([waiting] statuses): the core's history holds it, so a lost
  /// confirmation doesn't leave it at one tick for good (Ground B phase 2).
  Future<void> markDeliveredIfWaiting(
    String messageId,
    List<String> waiting,
    String delivered,
  ) async {
    await (update(messages)
          ..where((m) => m.id.equals(messageId) & m.status.isIn(waiting)))
        .write(MessagesCompanion(status: Value(delivered)));
  }

  /// Messages this device sent that the core hasn't confirmed ([waiting]
  /// statuses), oldest first: kept to send again after the app restarts.
  Future<List<MessageRecord>> unconfirmedOutbound(List<String> waiting) {
    return (select(messages)
          ..where((m) => m.isOutbound.equals(true) & m.status.isIn(waiting))
          ..orderBy([(m) => OrderingTerm(expression: m.timestampMs)]))
        .get();
  }

  Future<void> updateStatus(String messageId, String status) async {
    await (update(messages)..where((m) => m.id.equals(messageId))).write(
      MessagesCompanion(status: Value(status)),
    );
  }

  Future<void> updateMetadata(String messageId, String metadata) async {
    await (update(messages)..where((m) => m.id.equals(messageId))).write(
      MessagesCompanion(metadata: Value(metadata)),
    );
  }

  /// The emojis on a message ([emojis] as JSON). One that has them already is
  /// left alone, so the open chat isn't drawn again for nothing.
  Future<void> updateEmojis(String messageId, String emojis) async {
    await (update(messages)..where(
          (m) =>
              m.id.equals(messageId) &
              (m.emojis.isNull() | m.emojis.equals(emojis).not()),
        ))
        .write(MessagesCompanion(emojis: Value(emojis)));
  }

  Future<void> updateTranscript(String messageId, String transcript) async {
    await (update(messages)..where((m) => m.id.equals(messageId))).write(
      MessagesCompanion(transcript: Value(transcript)),
    );
  }

  Future<MessageRecord?> getById(String messageId) async {
    return (select(
      messages,
    )..where((m) => m.id.equals(messageId))).getSingleOrNull();
  }

  /// Removes all rows for one channel — attachment rows cascade.
  Future<int> deleteForChannel(String channelId) {
    return (delete(messages)..where((m) => m.channelId.equals(channelId))).go();
  }
}
