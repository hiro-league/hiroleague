import 'package:device_apps/core/utils/message_links.dart';
import 'package:flutter_test/flutter_test.dart';

List<String> _links(String text) => [
  for (final part in messageParts(text))
    if (part.isLink) part.text,
];

void main() {
  test('the parts are the same words, cut at each link', () {
    const text = 'See https://a.example/x, then http://b.example. Enjoy!';
    expect(_links(text), ['https://a.example/x', 'http://b.example']);
    expect(messageParts(text).map((p) => p.text).join(), text);
  });

  test('what ends the sentence is not the link, a bracket of its own is', () {
    expect(_links('(https://a.example/x)'), ['https://a.example/x']);
    expect(_links('https://a.example/x_(film).'), ['https://a.example/x_(film)']);
    expect(_links('شاهد https://a.example/x؟'), ['https://a.example/x']);
  });

  test('a name with a dot, and words with no link, are no links', () {
    expect(_links('Run main.py, or a.example'), isEmpty);
    expect(messageParts(''), isEmpty);
  });

  test('the lines with a link, without the one its card shows', () {
    const words = 'Two songs for you:\n- One: https://a.example/1\n- Two: https://b.example/2.\nEnjoy';
    expect(
      linkLines(words),
      '- One: https://a.example/1\n- Two: https://b.example/2.',
    );
    expect(linkLines(words, shown: 'https://a.example/1'), '- Two: https://b.example/2.');
    expect(linkLines('No link here'), '');
  });
}
