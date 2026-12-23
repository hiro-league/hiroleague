import 'dart:io';

import 'package:flutter/material.dart';

import '../../../../core/utils/open_link.dart';
import '../../../../core/utils/text_direction.dart';
import '../../../../domain/models/message/link_card.dart';

/// A link's card under a message's words: picture, title and a line. The whole
/// card opens the page.
class LinkCardView extends StatefulWidget {
  const LinkCardView({super.key, required this.card});

  final LinkCard card;

  @override
  State<LinkCardView> createState() => _LinkCardViewState();
}

class _LinkCardViewState extends State<LinkCardView> {
  static const double _maxWidth = 360;

  /// Read once for each picture: a list of messages is built again and again.
  ImageProvider? _picture;

  @override
  void initState() {
    super.initState();
    _picture = _read(widget.card.picture);
  }

  @override
  void didUpdateWidget(LinkCardView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.card.picture != widget.card.picture) {
      _picture = _read(widget.card.picture);
    }
  }

  /// This phone's copy: a file, or in a browser its bytes as a data address.
  static ImageProvider? _read(String? kept) {
    if (kept == null) return null;
    if (!kept.startsWith('data:')) return FileImage(File(kept));
    final bytes = Uri.tryParse(kept)?.data?.contentAsBytes();
    return bytes == null ? null : MemoryImage(bytes);
  }

  @override
  Widget build(BuildContext context) {
    final card = widget.card;
    final cs = Theme.of(context).colorScheme;
    final fallback = Directionality.of(context);

    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: _maxWidth),
      child: Material(
        clipBehavior: Clip.antiAlias,
        color: cs.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(10),
          side: BorderSide(color: cs.outlineVariant),
        ),
        child: Semantics(
          link: true,
          child: InkWell(
            onTap: () => openLink(card.url),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: [
                if (_picture case final picture?)
                  AspectRatio(
                    aspectRatio: 1.91,
                    child: Image(
                      image: picture,
                      fit: BoxFit.cover,
                      gaplessPlayback: true,
                      errorBuilder: (_, _, _) =>
                          ColoredBox(color: cs.surfaceContainerHighest),
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 8,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        card.title,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        textDirection: textDirectionOf(
                          card.title,
                          fallback: fallback,
                        ),
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: FontWeight.w600,
                          height: 1.3,
                          color: cs.onSurface,
                        ),
                      ),
                      if (card.line.isNotEmpty) ...[
                        const SizedBox(height: 2),
                        Text(
                          card.line,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          textDirection: textDirectionOf(
                            card.line,
                            fallback: fallback,
                          ),
                          style: TextStyle(
                            fontSize: 12,
                            height: 1.35,
                            color: cs.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
