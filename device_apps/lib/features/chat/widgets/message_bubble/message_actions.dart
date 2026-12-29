import 'package:flutter/material.dart';

import '../../../../core/constants/app_strings.dart';

/// What was chosen for a message held down.
sealed class MessageAction {
  const MessageAction();
}

final class ReplyAction extends MessageAction {
  const ReplyAction();
}

final class EmojiAction extends MessageAction {
  const EmojiAction(this.emoji);

  /// The emoji to put on it; empty takes the person's off.
  final String emoji;
}

const _common = ['👍', '❤️', '😂', '😮', '😢', '🙏', '🎉'];

const _more = [
  '😀', '😄', '😁', '😅', '🤣', '😊', '😇', '🙂', '😉', '😍', '🥰', '😘', //
  '😋', '😜', '🤪', '🤗', '🤔', '🤨', '😐', '🙄', '😏', '😴', '🤤', '😎',
  '🤓', '🥳', '😕', '😟', '🥺', '😭', '😤', '😡', '🤯', '😱', '😳', '🥵',
  '🥶', '🤒', '🤢', '🫣', '🤭', '🫡', '👎', '👏', '🙌', '👌', '✌️', '🤞',
  '💪', '👋', '🫶', '🤝', '🧡', '💛', '💚', '💙', '💜', '🤍', '💔', '🔥',
  '✨', '⭐', '💯', '✅', '❌', '❓', '👀', '🎂', '🎁', '⚽', '☕', '🌹',
];

/// The same emoji, whether or not it asks for its coloured drawing.
bool _same(String a, String? b) =>
    b != null && a.replaceAll('\ufe0f', '') == b.replaceAll('\ufe0f', '');

/// Reply and the emojis, for a message held down; [own] is the person's emoji
/// on it now. Null when nothing was chosen.
Future<MessageAction?> showMessageActions(BuildContext context, {String? own}) {
  return showModalBottomSheet<MessageAction>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (_) => _MessageActions(own: own),
  );
}

class _MessageActions extends StatefulWidget {
  const _MessageActions({this.own});

  final String? own;

  @override
  State<_MessageActions> createState() => _MessageActionsState();
}

class _MessageActionsState extends State<_MessageActions> {
  bool _all = false;

  Widget _emoji(String emoji) {
    final given = _same(emoji, widget.own);
    return IconButton(
      isSelected: given,
      tooltip: given ? AppStrings.takeEmojiOff : null,
      style: IconButton.styleFrom(
        backgroundColor: given
            ? Theme.of(context).colorScheme.primaryContainer
            : null,
      ),
      onPressed: () => Navigator.pop(context, EmojiAction(given ? '' : emoji)),
      icon: Text(emoji, style: const TextStyle(fontSize: 24)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final own = widget.own;
    final listed = [..._common, if (_all) ..._more];
    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxHeight: MediaQuery.sizeOf(context).height * 0.6,
        ),
        child: SingleChildScrollView(
          padding: const EdgeInsets.only(bottom: 8),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Wrap(
                alignment: WrapAlignment.center,
                children: [
                  for (final emoji in listed) _emoji(emoji),
                  // One given elsewhere can be taken off here too
                  if (own != null && !listed.any((e) => _same(e, own)))
                    _emoji(own),
                  if (!_all)
                    IconButton(
                      tooltip: AppStrings.moreEmojis,
                      onPressed: () => setState(() => _all = true),
                      icon: const Icon(Icons.add_rounded),
                    ),
                ],
              ),
              ListTile(
                leading: const Icon(Icons.reply_rounded),
                title: const Text(AppStrings.reply),
                onTap: () => Navigator.pop(context, const ReplyAction()),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
