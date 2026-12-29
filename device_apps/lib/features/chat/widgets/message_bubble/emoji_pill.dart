import 'package:flutter/material.dart';

import '../../../../core/constants/app_strings.dart';
import '../../../../domain/models/message/message_marks.dart';

/// The emojis on a message, over its bubble's lower edge.
class EmojiPill extends StatelessWidget {
  const EmojiPill({super.key, required this.emojis});

  final MessageEmojis emojis;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: cs.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: cs.outlineVariant),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 4,
        children: [
          if (emojis.person case final emoji?)
            Text(
              emoji,
              semanticsLabel: '${AppStrings.you}: $emoji',
              style: const TextStyle(fontSize: 15),
            ),
          if (emojis.hiro case final emoji?)
            Text(
              emoji,
              semanticsLabel: '${AppStrings.appName}: $emoji',
              style: const TextStyle(fontSize: 15),
            ),
        ],
      ),
    );
  }
}
