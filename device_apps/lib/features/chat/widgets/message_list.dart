import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../application/messages/messages_provider.dart';
import 'message_bubble/message_bubble.dart';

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

  Future<void> _scrollToBottom({bool animated = true}) async {
    if (!_scrollController.hasClients) return;
    final pos = _scrollController.position;
    if (!pos.hasContentDimensions) return;

    _atBottom = true;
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
    if (!_moving) {
      _atBottom = scroll.metrics.extentAfter < _nearBottom;
    }
    return false;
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
              child: ListView.builder(
                controller: _scrollController,
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
                itemCount: messages.length,
                itemBuilder: (context, index) =>
                    MessageBubble(message: messages[index]),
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
