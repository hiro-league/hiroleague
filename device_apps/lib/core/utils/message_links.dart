/// The links inside a message's words, so each can be shown as one.
library;

typedef MessagePart = ({String text, bool isLink});

final _address = RegExp(r'https?://[^\s<>"]+', caseSensitive: false);
final _endsTheSentence = RegExp(r"[.,;:!?)\]}'*_،؛؟]$");

/// The address without what only ends the sentence around it.
String _withoutEnding(String found) {
  var address = found;
  while (_endsTheSentence.hasMatch(address)) {
    // A closing bracket belongs to the address when it opened inside it
    if (address.endsWith(')') &&
        '('.allMatches(address).length >= ')'.allMatches(address).length) {
      break;
    }
    address = address.substring(0, address.length - 1);
  }
  return address;
}

/// The words cut at each link, in order; joined again they are the same words.
List<MessagePart> messageParts(String text) {
  final parts = <MessagePart>[];
  var from = 0;
  for (final match in _address.allMatches(text)) {
    final address = _withoutEnding(match[0]!);
    if (Uri.tryParse(address)?.host.isEmpty ?? true) continue;
    if (match.start > from) {
      parts.add((text: text.substring(from, match.start), isLink: false));
    }
    parts.add((text: address, isLink: true));
    from = match.start + address.length;
  }
  if (from < text.length) {
    parts.add((text: text.substring(from), isLink: false));
  }
  return parts;
}

/// The lines of the words that hold a link, for a message heard rather than
/// read; empty for none. A line whose only link is [shown] already (its card)
/// is left out.
String linkLines(String text, {String? shown}) => text
    .split('\n')
    .where((line) => messageParts(line).any((p) => p.isLink && p.text != shown))
    .map((line) => line.trim())
    .join('\n');
