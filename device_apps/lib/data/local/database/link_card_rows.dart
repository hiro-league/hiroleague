/// A link's card between the wire and this phone's database: one attachment of
/// its message, whose details hold the title, the line and the link, and whose
/// file is the core's small copy of the page's picture.
library;

import 'dart:convert';

import 'package:drift/drift.dart' show Value;

import '../../../core/utils/blob_id.dart';
import '../../../domain/models/message/audio_attachment.dart';
import '../../../domain/models/message/link_card.dart';
import '../../remote/gateway/gateway_contract.dart';
import 'app_database.dart';

/// The row of the card in [item], a piece of the content of [messageId] as the
/// core gives it (in the history, in a message, in ``message.content_added``);
/// null when it holds none. One with no picture has nothing to fetch.
MessageAttachmentsCompanion? linkCardRow(
  String messageId,
  Map<String, dynamic> item, {
  required int createdAtMs,
}) {
  final metadata = item['metadata'];
  final ref = item['body'];
  if (item['content_type'] != ContentWire.linkCard ||
      metadata is! Map ||
      ref is! String ||
      _cardOf(metadata) == null) {
    return null;
  }
  final blobId = metadata['blob_id'] as String? ?? '';
  final size = (metadata['size'] as num?)?.toInt() ?? 0;
  final chunkSize =
      (metadata['chunk_size'] as num?)?.toInt() ?? defaultBlobChunkSize;
  return MessageAttachmentsCompanion.insert(
    messageId: messageId,
    slotIndex: slotIndexFromAttachmentRef(ref) ?? 1,
    contentType: ContentWire.linkCard,
    blobId: blobId,
    mediaType: metadata['media_type'] as String? ?? '',
    size: size,
    chunkSize: chunkSize,
    chunkCount:
        (metadata['chunk_count'] as num?)?.toInt() ??
        blobChunkCountForSize(size, chunkSize),
    remoteRef: ref,
    fetchStatus: blobId.isEmpty
        ? AttachmentFetchStatus.ready.name
        : AttachmentFetchStatus.pending.name,
    metadata: Value(jsonEncode(metadata)),
    createdAtMs: createdAtMs,
  );
}

/// The card among a message's attachments; null when it has none.
LinkCard? linkCardAmong(Iterable<MessageAttachmentRecord> attachments) {
  for (final row in attachments) {
    if (row.contentType != ContentWire.linkCard) continue;
    try {
      final metadata = jsonDecode(row.metadata ?? '');
      if (metadata is Map) return _cardOf(metadata, picture: row.localPath);
    } on FormatException {
      // Details that can't be read show no card; its message stands without it
    }
  }
  return null;
}

LinkCard? _cardOf(Map<dynamic, dynamic> metadata, {String? picture}) {
  final url = metadata['url'];
  final title = metadata['title'];
  final line = metadata['line'];
  if (url is! String || url.isEmpty || title is! String || title.isEmpty) {
    return null;
  }
  return LinkCard(
    url: url,
    title: title,
    line: line is String ? line : '',
    picture: picture == null || picture.isEmpty ? null : picture,
  );
}
