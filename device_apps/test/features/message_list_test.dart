// A conversation read at its bottom stays there when a card joins a message
// already shown; one read further up stays where it is.

import 'dart:async';

import 'package:device_apps/application/messages/messages_provider.dart';
import 'package:device_apps/domain/models/message/link_card.dart';
import 'package:device_apps/domain/models/message/message.dart';
import 'package:device_apps/domain/models/message/message_content.dart';
import 'package:device_apps/features/chat/widgets/message_list.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _card = LinkCard(url: 'https://films.example/a', title: 'Arrival', line: 'A film.');

List<Message> _messages({LinkCard? card}) => [
  for (var i = 0; i < 30; i++)
    Message(
      id: 'm$i',
      channelId: '1',
      senderId: 'server',
      content: TextContent('Message $i', card: i == 29 ? card : null),
      timestamp: DateTime.utc(2026, 12, 23, 10, i),
    ),
];

void main() {
  late StreamController<List<Message>> messages;

  Future<ScrollPosition> open(WidgetTester tester) async {
    messages = StreamController<List<Message>>();
    addTearDown(messages.close);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        channelMessagesProvider('1').overrideWith((ref) => messages.stream),
      ],
      child: const MaterialApp(home: Scaffold(body: MessageList(channelId: '1'))),
    ));
    messages.add(_messages());
    await tester.pumpAndSettle();
    return tester.state<ScrollableState>(find.byType(Scrollable).first).position;
  }

  testWidgets('read at its bottom, it follows a card down', (tester) async {
    final position = await open(tester);
    expect(position.extentAfter, 0);
    messages.add(_messages(card: _card));
    await tester.pumpAndSettle();
    expect(find.text('Arrival'), findsOneWidget);
    expect(position.extentAfter, 0);
  });

  testWidgets('read further up, it stays where it is', (tester) async {
    final position = await open(tester);
    await tester.drag(find.byType(ListView), const Offset(0, 500));
    await tester.pumpAndSettle();
    final before = position.pixels;
    messages.add(_messages(card: _card));
    await tester.pumpAndSettle();
    expect(position.pixels, before);
  });
}
