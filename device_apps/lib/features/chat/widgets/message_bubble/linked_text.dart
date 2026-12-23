import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';

import '../../../../core/utils/message_links.dart';
import '../../../../core/utils/open_link.dart';
import '../../../../core/utils/text_direction.dart';

/// A message's words, in the direction they are written in, starting at their
/// own side of the bubble; each link inside them opens when tapped.
class LinkedText extends StatefulWidget {
  const LinkedText(this.text, {super.key, required this.style});

  final String text;
  final TextStyle style;

  @override
  State<LinkedText> createState() => _LinkedTextState();
}

class _LinkedTextState extends State<LinkedText> {
  final _taps = <TapGestureRecognizer>[];
  late List<InlineSpan> _spans;

  @override
  void initState() {
    super.initState();
    _cut();
  }

  @override
  void didUpdateWidget(LinkedText oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.text != widget.text) _cut();
  }

  @override
  void dispose() {
    _forget();
    super.dispose();
  }

  void _forget() {
    for (final tap in _taps) {
      tap.dispose();
    }
    _taps.clear();
  }

  void _cut() {
    _forget();
    _spans = [
      for (final part in messageParts(widget.text))
        if (part.isLink) _link(part.text) else TextSpan(text: part.text),
    ];
  }

  TextSpan _link(String address) {
    final tap = TapGestureRecognizer()..onTap = () => openLink(address);
    _taps.add(tap);
    return TextSpan(
      text: address,
      style: const TextStyle(decoration: TextDecoration.underline),
      recognizer: tap,
      mouseCursor: SystemMouseCursors.click,
    );
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      child: Text.rich(
        TextSpan(children: _spans),
        textDirection: textDirectionOf(
          widget.text,
          fallback: Directionality.of(context),
        ),
        textAlign: TextAlign.start,
        style: widget.style,
      ),
    );
  }
}
