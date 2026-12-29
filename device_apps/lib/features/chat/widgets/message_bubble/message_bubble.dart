import 'package:flutter/material.dart';

import '../../../../core/constants/app_strings.dart';
import '../../../../domain/models/message/message.dart';
import '../../../../domain/models/message/message_content.dart';
import 'audio_message_bubble.dart';
import 'emoji_pill.dart';
import 'text_bubble.dart';

/// Dispatcher — selects the correct bubble widget for the message content type.
class MessageBubble extends StatelessWidget {
  const MessageBubble({
    super.key,
    required this.message,
    this.onHeld,
    this.onQuote,
  });

  final Message message;

  /// It was held down (or pressed with a mouse's right button).
  final VoidCallback? onHeld;

  /// The message it quotes was pressed.
  final VoidCallback? onQuote;

  @override
  Widget build(BuildContext context) {
    final bubble = GestureDetector(
      onLongPress: onHeld,
      onSecondaryTap: onHeld,
      child: _bubble(),
    );
    if (message.emojis.isEmpty) return bubble;
    return Column(
      crossAxisAlignment: message.isOutbound
          ? CrossAxisAlignment.end
          : CrossAxisAlignment.start,
      children: [
        bubble,
        // Over the bubble's edge, by its own room
        Align(
          heightFactor: 0.75,
          alignment: message.isOutbound
              ? Alignment.bottomRight
              : Alignment.bottomLeft,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 18),
            child: EmojiPill(emojis: message.emojis),
          ),
        ),
      ],
    );
  }

  Widget _bubble() {
    return switch (message.content) {
      final TextContent c when c.hasVoice => AudioMessageBubble(
          message: message,
          audio: c.voiceReply!,
          expandableText: c.text,
          expandableLabel: AppStrings.viewMessage,
          card: c.card,
          onQuote: onQuote,
        ),
      final TextContent c =>
        TextBubble(message: message, content: c, onQuote: onQuote),
      final AudioContent c => AudioMessageBubble(
          message: message,
          audio: c.audio,
          expandableText: c.transcript,
          expandableLabel: AppStrings.transcriptLabel,
          onQuote: onQuote,
        ),
      final UnsupportedContent c => _UnsupportedBubble(rawType: c.rawType),
    };
  }
}

class _UnsupportedBubble extends StatelessWidget {
  const _UnsupportedBubble({required this.rawType});

  final String rawType;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.errorContainer,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Text(
          '[${AppStrings.unsupportedContent}: $rawType]',
          style: TextStyle(
            color: Theme.of(context).colorScheme.onErrorContainer,
            fontSize: 13,
          ),
        ),
      ),
    );
  }
}
