// An Arabic message is laid out right to left, and a tick says what it means
// to a screen reader (Ground B phase 3).

import 'package:device_apps/core/constants/app_strings.dart';
import 'package:device_apps/domain/models/message/message.dart';
import 'package:device_apps/domain/models/message/message_content.dart';
import 'package:device_apps/domain/models/message/message_status.dart';
import 'package:device_apps/features/chat/widgets/message_bubble/delivery_indicator.dart';
import 'package:device_apps/features/chat/widgets/message_bubble/text_bubble.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Message _message(String text) => Message(
  id: 'm1',
  channelId: '1',
  senderId: 'hiro',
  content: TextContent(text),
  timestamp: DateTime.utc(2026, 12, 7, 10),
);

TextDirection _directionOf(WidgetTester tester, String text) =>
    tester.widget<Text>(find.text(text)).textDirection!;

void main() {
  testWidgets('an Arabic message reads right to left in an English app', (tester) async {
    const arabic = 'تذكير: موعد الطبيب غدا';
    const english = 'Reminder: the doctor tomorrow';
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: Column(children: [
        for (final text in [arabic, english])
          TextBubble(message: _message(text), content: TextContent(text)),
      ])),
    ));

    expect(_directionOf(tester, arabic), TextDirection.rtl);
    expect(_directionOf(tester, english), TextDirection.ltr);

    // Each starts at its own side of the bubble: Arabic at the right
    for (final text in [arabic, english]) {
      expect(tester.widget<Text>(find.text(text)).textAlign, TextAlign.start);
      final box = tester.getRect(find.ancestor(of: find.text(text), matching: find.byType(SizedBox)).first);
      expect(tester.getRect(find.text(text)).width, box.width, reason: text);
    }
  });

  testWidgets('every tick has its label for a screen reader', (tester) async {
    final handle = tester.ensureSemantics();
    for (final status in MessageStatus.values) {
      await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: DeliveryIndicator(status: status))),
      );
      expect(
        find.bySemanticsLabel(DeliveryIndicator.statusLabel(status)),
        findsOneWidget,
        reason: '$status',
      );
    }
    handle.dispose();
  });

  test('the labels say what happened to the message', () {
    expect(DeliveryIndicator.statusLabel(MessageStatus.read), AppStrings.statusRead);
    expect(DeliveryIndicator.statusLabel(MessageStatus.failed), 'Not sent');
  });
}
