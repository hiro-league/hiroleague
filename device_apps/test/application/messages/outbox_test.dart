import 'dart:math';

import 'package:device_apps/application/messages/outbox.dart';
import 'package:flutter_test/flutter_test.dart';

/// A clock the test moves by hand.
class _Clock {
  DateTime now = DateTime.utc(2026, 12, 7, 9);
  DateTime call() => now;
  void advance(Duration by) => now = now.add(by);
}

void main() {
  late _Clock clock;
  late Outbox outbox;

  setUp(() {
    clock = _Clock();
    outbox = Outbox(clock: clock.call);
  });

  Map<String, dynamic> payload(String id) => {'id': id};

  test('a message sent a moment ago waits; past the delay it is due', () {
    outbox.keep('m1', payload('m1'));
    expect(outbox.stepFor('m1'), OutboxStep.send);
    outbox.sent('m1');

    clock.advance(const Duration(seconds: 19));
    expect(outbox.stepFor('m1'), OutboxStep.wait);
    clock.advance(const Duration(seconds: 1));
    expect(outbox.stepFor('m1'), OutboxStep.send);
  });

  test('the line coming back sends it at once, however recent', () {
    outbox.keep('m1', payload('m1'));
    outbox.sent('m1');
    expect(outbox.stepFor('m1', force: true), OutboxStep.send);
  });

  test('after the last try it is given up, even when the line comes back', () {
    outbox.keep('m1', payload('m1'));
    for (var i = 0; i < outbox.maxTries; i++) {
      expect(outbox.stepFor('m1', force: true), OutboxStep.send);
      outbox.sent('m1');
    }
    expect(outbox.stepFor('m1', force: true), OutboxStep.giveUp);
    clock.advance(const Duration(hours: 1));
    expect(outbox.stepFor('m1'), OutboxStep.giveUp);
  });

  test('a confirmed message is never sent again', () {
    outbox.keep('m1', payload('m1'));
    outbox.sent('m1');
    outbox.drop('m1');

    expect(outbox.holds('m1'), isFalse);
    expect(outbox.stepFor('m1', force: true), OutboxStep.wait);
    expect(outbox.ids, isEmpty);
  });

  test('keeping a message again does not reset its tries', () {
    outbox.keep('m1', payload('m1'));
    outbox.sent('m1');
    outbox.keep('m1', {'id': 'other'});

    expect(outbox.triesOf('m1'), 1);
    expect(outbox.payloadOf('m1'), payload('m1'));
  });

  test('a message never sent is due at once; an unsent try counts nothing', () {
    outbox.keep('m1', payload('m1'));
    expect(outbox.stepFor('m1'), OutboxStep.send);
    // The send didn't go out (offline): no try counted, still due.
    expect(outbox.triesOf('m1'), 0);
    expect(outbox.stepFor('m1'), OutboxStep.send);
  });

  test('after a restart, a message written long ago is too old to send', () {
    expect(outbox.tooOldToSend(clock.now.subtract(const Duration(minutes: 9))), isFalse);
    expect(outbox.tooOldToSend(clock.now.subtract(const Duration(minutes: 11))), isTrue);
  });

  test('a clock set back does not hold a message until it catches up', () {
    outbox.keep('m1', payload('m1'));
    outbox.sent('m1');
    clock.advance(const Duration(hours: -2));
    expect(outbox.stepFor('m1'), OutboxStep.send);
  });

  test('the ids are a copy: dropping while going through them is safe', () {
    for (var i = 0; i < 5; i++) {
      outbox.keep('m$i', payload('m$i'));
    }
    for (final id in outbox.ids) {
      outbox.drop(id);
    }
    expect(outbox.isEmpty, isTrue);
  });

  test('a thousand messages over an hour: each sent at most its tries, none '
      'after it is confirmed, every unconfirmed one ends given up', () {
    final rng = Random(11); // the same run every time
    final sends = <String, int>{};
    final confirmed = <String>{};
    final givenUp = <String>{};
    final ids = [for (var i = 0; i < 1000; i++) 'm$i'];

    // Messages are written over the first ten minutes, in uneven bursts.
    var next = 0;
    for (var second = 0; second < 3600; second += 10) {
      final burst = second < 600 ? rng.nextInt(35) : ids.length;
      for (var i = 0; i < burst && next < ids.length; i++) {
        outbox.keep(ids[next], payload(ids[next]));
        next++;
      }
      // The line drops and comes back now and then.
      final force = rng.nextInt(30) == 0;
      for (final id in outbox.ids) {
        // About a third of messages are confirmed by the core along the way.
        if (rng.nextInt(9) == 0 && int.parse(id.substring(1)) % 3 == 0) {
          confirmed.add(id);
          outbox.drop(id);
          continue;
        }
        switch (outbox.stepFor(id, force: force)) {
          case OutboxStep.wait:
            break;
          case OutboxStep.giveUp:
            givenUp.add(id);
            outbox.drop(id);
          case OutboxStep.send:
            expect(confirmed, isNot(contains(id)));
            outbox.sent(id);
            sends[id] = (sends[id] ?? 0) + 1;
        }
      }
      clock.advance(const Duration(seconds: 10));
    }

    expect(next, ids.length, reason: 'every message was written');
    expect(sends.values.every((n) => n <= outbox.maxTries), isTrue);
    expect(outbox.isEmpty, isTrue, reason: 'an hour is enough to settle all');
    expect(confirmed.intersection(givenUp), isEmpty);
    expect(confirmed.length + givenUp.length, ids.length);
    for (final id in givenUp) {
      expect(sends[id], outbox.maxTries);
    }
  });
}
