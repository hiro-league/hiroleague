/// What the outbox decides for a kept message at a check.
enum OutboxStep {
  /// Send it (again).
  send,

  /// Sent a moment ago: leave it until the next check.
  wait,

  /// Tried as often as it may be: mark it failed and stop.
  giveUp,
}

class _Kept {
  _Kept(this.payload);

  final Map<String, dynamic> payload;
  int tries = 0;
  DateTime? lastSentAt;
}

/// Messages written on the phone that the core hasn't confirmed, kept to be
/// sent again (Ground B phase 2).
///
/// A message is kept from when it is written until the core confirms it; at
/// each check it is sent when it never left, when the line just came back
/// (`force`), or when it last left [resendAfter] ago, and given up after
/// [maxTries] sends that went out. Before, the app marked a message sent when
/// it left and never sent it again, so one sent on a dropped line was lost. The
/// core keeps a resent message once (by its id). After the app restarts, a
/// message older than [sendWithin] isn't sent again: Hiro would answer it as
/// if it were new.
///
/// Pure: the caller sends the frames and reads the messages' statuses; the
/// clock is passed in, so tests move time instead of waiting.
class Outbox {
  Outbox({
    this.resendAfter = const Duration(seconds: 20),
    this.maxTries = 5,
    this.sendWithin = const Duration(minutes: 10),
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  final Duration resendAfter;
  final int maxTries;
  final Duration sendWithin;
  final DateTime Function() _clock;
  final Map<String, _Kept> _kept = {};

  bool get isEmpty => _kept.isEmpty;

  /// The kept messages' ids, oldest first (a copy: safe to change the outbox
  /// while going through it).
  List<String> get ids => [..._kept.keys];

  bool holds(String id) => _kept.containsKey(id);

  /// Keeps [payload] until [id] is confirmed. Keeping an id again changes
  /// nothing: its tries go on.
  void keep(String id, Map<String, dynamic> payload) {
    _kept.putIfAbsent(id, () => _Kept(payload));
  }

  /// The core confirmed [id], or it is gone: nothing more to send.
  void drop(String id) => _kept.remove(id);

  /// What to do with [id] now: [force] when the line just came back.
  OutboxStep stepFor(String id, {bool force = false}) {
    final kept = _kept[id];
    if (kept == null) return OutboxStep.wait;
    final last = kept.lastSentAt;
    if (!force && last != null) {
      final since = _clock().difference(last);
      // A clock set back (the person changed the time) counts as due, so a
      // message never waits for the clock to catch up.
      if (since < resendAfter && !since.isNegative) return OutboxStep.wait;
    }
    return kept.tries >= maxTries ? OutboxStep.giveUp : OutboxStep.send;
  }

  /// The frame kept for [id].
  Map<String, dynamic>? payloadOf(String id) => _kept[id]?.payload;

  /// [id]'s frame went out now: one try.
  void sent(String id) {
    final kept = _kept[id];
    if (kept == null) return;
    kept.tries += 1;
    kept.lastSentAt = _clock();
  }

  /// How often [id] went out (0 once dropped).
  int triesOf(String id) => _kept[id]?.tries ?? 0;

  /// Whether a message written at [writtenAt] is too old to send again after
  /// a restart (see [sendWithin]).
  bool tooOldToSend(DateTime writtenAt) =>
      _clock().difference(writtenAt) > sendWithin;
}
