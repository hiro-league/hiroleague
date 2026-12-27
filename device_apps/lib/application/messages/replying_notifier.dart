import 'package:riverpod_annotation/riverpod_annotation.dart';

import '../../domain/models/message/message_marks.dart';

part 'replying_notifier.g.dart';

/// The message the next one written in a chat replies to; it stays with its
/// chat until it is sent or taken off.
@Riverpod(keepAlive: true)
class Replying extends _$Replying {
  @override
  QuotedMessage? build(String channelId) => null;

  void to(QuotedMessage message) => state = message;

  void cancel() => state = null;

  /// What the message being sent now replies to: it goes with that one only.
  QuotedMessage? take() {
    final quote = state;
    state = null;
    return quote;
  }
}
