/// What people put on a message beside its words: the earlier message it
/// replies to, and an emoji from each side.
library;

/// The earlier message another one replies to: its first words are a copy, so
/// the quote still reads when its message is gone.
final class QuotedMessage {
  const QuotedMessage({
    required this.id,
    required this.byHiro,
    required this.words,
  });

  final String id;
  final bool byHiro;
  final String words;

  /// As the core gives it; null for none, or one that can't be read.
  static QuotedMessage? read(Object? raw) {
    if (raw is! Map) return null;
    final id = raw['id'];
    final by = raw['by'];
    if (id is! String || id.isEmpty || (by != _hiro && by != _person)) {
      return null;
    }
    return QuotedMessage(
      id: id,
      byHiro: by == _hiro,
      words: raw['words']?.toString() ?? '',
    );
  }

  Map<String, dynamic> toJson() => {
    'id': id,
    'by': byHiro ? _hiro : _person,
    'words': words,
  };

  @override
  bool operator ==(Object other) =>
      other is QuotedMessage &&
      other.id == id &&
      other.byHiro == byHiro &&
      other.words == words;

  @override
  int get hashCode => Object.hash(id, byHiro, words);
}

/// The emojis on a message, the person's and Hiro's.
final class MessageEmojis {
  const MessageEmojis({this.person, this.hiro});

  final String? person;
  final String? hiro;

  bool get isEmpty => person == null && hiro == null;

  /// As the core gives them; none for what can't be read.
  static MessageEmojis read(Object? raw) {
    if (raw is! Map) return const MessageEmojis();
    String? of(String side) {
      final emoji = raw[side];
      return emoji is String && emoji.isNotEmpty ? emoji : null;
    }

    return MessageEmojis(person: of(_person), hiro: of(_hiro));
  }

  Map<String, dynamic> toJson() => {_person: ?person, _hiro: ?hiro};

  @override
  bool operator ==(Object other) =>
      other is MessageEmojis && other.person == person && other.hiro == hiro;

  @override
  int get hashCode => Object.hash(person, hiro);
}

const _person = 'person';
const _hiro = 'hiro';
