import 'package:flutter/painting.dart';

// Letters of the scripts written right to left
final _rtlLetter = RegExp(
  r'[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}\p{Script=Adlam}]',
  unicode: true,
);
final _letter = RegExp(r'\p{L}', unicode: true);

/// The direction a message is written in, from its first letter: an Arabic
/// message reads right to left even in an English app, and an English one left
/// to right in an Arabic app (Ground B phase 3). Before, every message took the
/// app's direction. Text with no letter (digits, emoji) takes [fallback].
TextDirection textDirectionOf(
  String text, {
  TextDirection fallback = TextDirection.ltr,
}) {
  final first = _letter.firstMatch(text);
  if (first == null) return fallback;
  return _rtlLetter.hasMatch(first.group(0)!)
      ? TextDirection.rtl
      : TextDirection.ltr;
}
