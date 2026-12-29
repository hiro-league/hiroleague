import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../application/messages/message_send_notifier.dart';
import '../../../application/messages/messages_provider.dart';
import '../../../application/messages/replying_notifier.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/app_exception.dart';
import '../../../domain/models/message/message.dart';
import 'message_bubble/message_actions.dart';
import 'message_bubble/message_bubble.dart';
import 'message_bubble/message_quote.dart';

class MessageList extends ConsumerStatefulWidget {
  const MessageList({super.key, required this.channelId, this.onRefresh});

  final String channelId;
  final Future<void> Function()? onRefresh;

  @override
  ConsumerState<MessageList> createState() => _MessageListState();
}

class _MessageListState extends ConsumerState<MessageList> {
  final _scrollController = ScrollController();
  int _prevCount = 0;

  /// The conversation is read at its bottom: it stays there when a message
  /// already shown grows, as when its link's card joins it.
  bool _atBottom = true;
  bool _moving = false;

  static const double _nearBottom = 40;

  /// Each message drawn so far, to go to one that another quotes.
  final _keys = <String, GlobalKey>{};

  Future<void> _scrollToBottom({bool animated = true}) async {
    if (!_scrollController.hasClients) return;
    final pos = _scrollController.position;
    if (!pos.hasContentDimensions) return;

    if (!_atBottom) setState(() => _atBottom = true);
    if (animated) {
      _moving = true;
      await _scrollController.animateTo(
        pos.maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
      _moving = false;
      _stayAtBottom(); // it may have grown on the way
    } else {
      _scrollController.jumpTo(pos.maxScrollExtent);
    }
  }

  void _stayAtBottom() {
    if (!mounted || !_atBottom || _moving || !_scrollController.hasClients) {
      return;
    }
    final pos = _scrollController.position;
    if (pos.pixels < pos.maxScrollExtent) {
      _scrollController.jumpTo(pos.maxScrollExtent);
    }
  }

  bool _onScroll(ScrollUpdateNotification scroll) {
    final atBottom = scroll.metrics.extentAfter < _nearBottom;
    if (!_moving && atBottom != _atBottom) setState(() => _atBottom = atBottom);
    return false;
  }

  /// Goes to a message: only those near the screen are laid out, so it moves a
  /// screen at a time until the message is.
  Future<void> _goTo(String id, List<Message> messages) async {
    final target = messages.indexWhere((m) => m.id == id);
    if (target < 0) return;
    for (var step = 0; step < messages.length; step++) {
      if (!mounted || !_scrollController.hasClients) return;
      final there = _keys[id]?.currentContext;
      if (there != null && there.mounted) {
        await Scrollable.ensureVisible(
          there,
          alignment: 0.3,
          duration: const Duration(milliseconds: 250),
        );
        return;
      }
      final first = messages.indexWhere(
        (m) => _keys[m.id]?.currentContext != null,
      );
      final pos = _scrollController.position;
      final by = pos.viewportDimension * (target < first ? -0.9 : 0.9);
      pos.jumpTo(
        (pos.pixels + by).clamp(pos.minScrollExtent, pos.maxScrollExtent),
      );
      await WidgetsBinding.instance.endOfFrame;
    }
  }

  Future<void> _held(Message message) async {
    final sender = ref.read(messageSendProvider.notifier);
    final replying = ref.read(replyingProvider(widget.channelId).notifier);
    final messenger = ScaffoldMessenger.of(context);
    final chosen = await showMessageActions(
      context,
      own: message.emojis.person,
    );
    switch (chosen) {
      case null:
        return;
      case ReplyAction():
        replying.to(quoteOf(message));
      case EmojiAction(:final emoji):
        try {
          await sender.react(
            channelId: widget.channelId,
            messageId: message.id,
            emoji: emoji,
          );
        } on AppException catch (e) {
          messenger.showSnackBar(
            SnackBar(content: Text('${AppStrings.emojiFailed}: ${e.message}')),
          );
        }
    }
  }

  bool _onGrown(ScrollMetricsNotification _) {
    WidgetsBinding.instance.addPostFrameCallback((_) => _stayAtBottom());
    return false;
  }

  @override
  Widget build(BuildContext context) {
    final messagesAsync = ref.watch(channelMessagesProvider(widget.channelId));

    return messagesAsync.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Center(
        child: Text(
          'Failed to load messages',
          style: TextStyle(color: Theme.of(context).colorScheme.error),
        ),
      ),
      data: (messages) {
        // Scroll to bottom when new messages arrive.
        if (messages.length != _prevCount) {
          _prevCount = messages.length;
          WidgetsBinding.instance.addPostFrameCallback(
            (_) => _scrollToBottom(animated: _prevCount > 1),
          );
        }

        if (messages.isEmpty) {
          return RefreshIndicator(
            onRefresh: widget.onRefresh ?? () async {},
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              children: [
                SizedBox(
                  height: MediaQuery.sizeOf(context).height * 0.5,
                  child: Center(
                    child: Text(
                      'No messages yet.\nSend the first one!',
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          );
        }

        return RefreshIndicator(
          onRefresh: widget.onRefresh ?? () async {},
          child: NotificationListener<ScrollMetricsNotification>(
            onNotification: _onGrown,
            child: NotificationListener<ScrollUpdateNotification>(
              onNotification: _onScroll,
              child: Stack(
                children: [
                  ListView.builder(
                    controller: _scrollController,
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 8,
                    ),
                    itemCount: messages.length,
                    itemBuilder: (context, index) {
                      final message = messages[index];
                      return MessageBubble(
                        key: _keys.putIfAbsent(message.id, GlobalKey.new),
                        message: message,
                        onHeld: () => _held(message),
                        onQuote: () => _goTo(message.replyTo!.id, messages),
                      );
                    },
                  ),
                  if (!_atBottom)
                    Positioned(
                      left: 0,
                      right: 0,
                      bottom: 12,
                      child: Center(
                        child: IconButton.filledTonal(
                          tooltip: AppStrings.goToLastMessage,
                          onPressed: _scrollToBottom,
                          icon: const Icon(Icons.keyboard_arrow_down_rounded),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }
}
