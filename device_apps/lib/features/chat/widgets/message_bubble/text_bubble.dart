import 'package:flutter/material.dart';

import '../../../../core/ui/theme/app_text_styles.dart';
import '../../../../core/utils/message_formatters.dart';
import '../../../../domain/models/message/message.dart';
import '../../../../domain/models/message/message_content.dart';
import 'delivery_indicator.dart';
import 'link_card_view.dart';
import 'linked_text.dart';
import 'message_quote.dart';

class TextBubble extends StatelessWidget {
  const TextBubble({
    super.key,
    required this.message,
    required this.content,
    this.onQuote,
  });

  final Message message;
  final TextContent content;

  /// Goes to the message it quotes.
  final VoidCallback? onQuote;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final isOut = message.isOutbound;

    final bubbleColor = isOut ? cs.primary : cs.surfaceContainerHigh;
    final textColor = isOut ? cs.onPrimary : cs.onSurface;
    final metaColor =
        isOut ? cs.onPrimary.withValues(alpha: 0.7) : cs.onSurfaceVariant;

    return Align(
      alignment: isOut ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxWidth: MediaQuery.sizeOf(context).width * 0.75,
        ),
        child: Container(
          margin: EdgeInsets.only(
            left: isOut ? 56 : 8,
            right: isOut ? 8 : 56,
            top: 2,
            bottom: 2,
          ),
          padding:
              const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: bubbleColor,
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(18),
              topRight: const Radius.circular(18),
              bottomLeft: Radius.circular(isOut ? 18 : 4),
              bottomRight: Radius.circular(isOut ? 4 : 18),
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (!isOut) ...[
                Text(
                  MessageFormatters.shortDeviceId(message.senderId),
                  style: AppTextStyles.messageTimestamp.copyWith(
                    color: cs.primary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 2),
              ],
              if (message.replyTo case final quote?) ...[
                MessageQuote(quote: quote, color: textColor, onTap: onQuote),
                const SizedBox(height: 6),
              ],
              // Each message in the direction it is written in, starting at
              // its own side of the bubble (Ground B phase 3)
              LinkedText(
                content.text,
                style: AppTextStyles.messageBody.copyWith(color: textColor),
              ),
              if (content.card case final card?) ...[
                const SizedBox(height: 6),
                LinkCardView(card: card),
              ],
              const SizedBox(height: 4),
              Row(
                mainAxisSize: MainAxisSize.min,
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  const Spacer(),
                  Text(
                    MessageFormatters.formatTime(message.timestamp),
                    style: AppTextStyles.messageTimestamp
                        .copyWith(color: metaColor),
                  ),
                  if (message.isOutbound) ...[
                    const SizedBox(width: 3),
                    DeliveryIndicator(
                      status: message.status,
                      readColor: isOut ? Colors.white : null,
                      defaultColor: isOut
                          ? Colors.white.withValues(alpha: 0.6)
                          : null,
                    ),
                  ],
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
