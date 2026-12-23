/// The card of a message's first link: what the page says of itself.
class LinkCard {
  const LinkCard({
    required this.url,
    required this.title,
    this.line = '',
    this.picture,
  });

  final String url;
  final String title;

  /// One line about the page; empty when the page gave none.
  final String line;

  /// Where this phone keeps the core's small copy of the page's picture; null
  /// when the page gave none, or until it is fetched.
  final String? picture;
}
