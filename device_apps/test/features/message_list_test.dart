// A conversation read at its bottom stays there when a card joins a message
// already shown; one read further up stays where it is.

import 'dart:async';

import 'package:device_apps/application/messages/message_send_notifier.dart';
import 'package:device_apps/application/messages/messages_provider.dart';
import 'package:device_apps/application/messages/replying_notifier.dart';
import 'package:device_apps/core/constants/app_strings.dart';
import 'package:device_apps/core/errors/app_exception.dart';
import 'package:device_apps/domain/models/message/link_card.dart';
import 'package:device_apps/domain/models/message/message.dart';
import 'package:device_apps/domain/models/message/message_content.dart';
import 'package:device_apps/domain/models/message/message_marks.dart';
import 'package:device_apps/features/chat/widgets/message_list.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _card = LinkCard(url: 'https://films.example/a', title: 'Arrival', line: 'A film.');

/// Sends nothing: what would go is kept, and [refuses] is why it doesn't.
class _Sender extends MessageSendNotifier {
  final reacted = <(String, String)>[];
  String? refuses;

  @override
  void build() {}

  @override
  Future<void> react({
    required String channelId,
    required String messageId,
    required String emoji,
  }) async {
    if (refuses case final why?) throw GatewayException(why);
    reacted.add((messageId, emoji));
  }
}

List<Message> _messages({LinkCard? card}) => [
  for (var i = 0; i < 30; i++)
    Message(
      id: 'm$i',
      channelId: '1',
      senderId: 'server',
      content: TextContent('Message $i', card: i == 29 ? card : null),
      timestamp: DateTime.utc(2026, 12, 23, 10, i),
      replyTo: i == 28
          ? const QuotedMessage(id: 'm2', byHiro: true, words: 'About the duck')
          : null,
      emojis: i == 29
          ? const MessageEmojis(person: '🎉', hiro: '😂')
          : const MessageEmojis(),
    ),
];

void main() {
  late StreamController<List<Message>> messages;
  late _Sender sender;

  Future<ScrollPosition> open(WidgetTester tester) async {
    messages = StreamController<List<Message>>();
    addTearDown(messages.close);
    sender = _Sender();
    await tester.pumpWidget(ProviderScope(
      overrides: [
        channelMessagesProvider('1').overrideWith((ref) => messages.stream),
        messageSendProvider.overrideWith(() => sender),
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

  testWidgets('the arrow shows away from the end, and goes back to it', (tester) async {
    final position = await open(tester);
    final arrow = find.byTooltip(AppStrings.goToLastMessage);
    expect(arrow, findsNothing);
    await tester.drag(find.byType(ListView), const Offset(0, 500));
    await tester.pumpAndSettle();
    await tester.tap(arrow);
    await tester.pumpAndSettle();
    expect(position.extentAfter, 0);
    expect(arrow, findsNothing);
  });

  testWidgets('a pressed quote goes to its message, far up the chat', (tester) async {
    await open(tester);
    expect(find.text('Message 2'), findsNothing);
    await tester.tap(find.text('About the duck'));
    await tester.pumpAndSettle();
    expect(find.text('Message 2').hitTestable(), findsOneWidget);
  });

  testWidgets('a message held down can be replied to', (tester) async {
    await open(tester);
    await tester.longPress(find.text('Message 27'));
    await tester.pumpAndSettle();
    await tester.tap(find.text(AppStrings.reply));
    await tester.pumpAndSettle();
    final container = ProviderScope.containerOf(tester.element(find.byType(MessageList)));
    expect(
      container.read(replyingProvider('1')),
      const QuotedMessage(id: 'm27', byHiro: true, words: 'Message 27'),
    );
  });

  testWidgets('and given an emoji; the one it has comes off', (tester) async {
    await open(tester);
    expect(
      find.bySemanticsLabel(RegExp('${AppStrings.you}: 🎉\\s+${AppStrings.appName}: 😂')),
      findsOneWidget,
    );
    for (final (message, emoji) in [('Message 27', '❤️'), ('Message 29', '🎉')]) {
      await tester.longPress(find.text(message));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(IconButton, emoji));
      await tester.pumpAndSettle();
    }
    expect(sender.reacted, [('m27', '❤️'), ('m29', '')]);

    sender.refuses = 'Hiro is busy.';
    await tester.longPress(find.text('Message 27'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip(AppStrings.moreEmojis));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(IconButton, '😎'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Hiro is busy.'), findsOneWidget);
  });
}
