import 'package:flutter/material.dart';

import '../../../../core/constants/app_strings.dart';
import '../../../../core/ui/theme/app_text_styles.dart';
import '../../../../core/utils/text_direction.dart';
import '../../../../domain/models/message/message.dart';
import '../../../../domain/models/message/message_content.dart';
import '../../../../domain/models/message/message_marks.dart';

/// As many letters of the quoted words as the core keeps.
const _quotedLength = 200;

/// [message] as another one quotes it.
QuotedMessage quoteOf(Message message) {
  final text = switch (message.content) {
    final TextContent c => c.text,
    final AudioContent c => c.transcript ?? '',
    UnsupportedContent() => '',
  };
  final words = text.replaceAll(RegExp(r'\s+'), ' ').trim();
  final letters = words.characters;
  return QuotedMessage(
    id: message.id,
    byHiro: !message.isOutbound,
    words: letters.length > _quotedLength
        ? '${letters.take(_quotedLength).toString().trimRight()}…'
        : words,
  );
}

/// The message another one replies to: whose it is and its first words, on two
/// lines at most, on the side its words read from.
class MessageQuote extends StatelessWidget {
  const MessageQuote({
    super.key,
    required this.quote,
    required this.color,
    this.onTap,
  });

  final QuotedMessage quote;

  /// The colour of the words around it.
  final Color color;

  /// Goes to the message.
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final words = quote.words.isEmpty ? AppStrings.voiceMessage : quote.words;
    return Directionality(
      textDirection: textDirectionOf(
        words,
        fallback: Directionality.of(context),
      ),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(
            color: color.withValues(alpha: 0.08),
            border: BorderDirectional(
              start: BorderSide(color: color.withValues(alpha: 0.5), width: 3),
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                quote.byHiro ? AppStrings.appName : AppStrings.you,
                style: AppTextStyles.messageTimestamp.copyWith(
                  color: color,
                  fontWeight: FontWeight.w600,
                ),
              ),
              Text(
                words,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.messageTimestamp.copyWith(
                  color: color.withValues(alpha: 0.8),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
