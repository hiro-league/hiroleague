import '../models/message/message.dart';
import '../models/message/message_marks.dart';
import '../models/message/message_status.dart';

/// A message this device sent that the core hasn't confirmed, as kept on the
/// device: enough to send it again after the app restarts.
class UnconfirmedMessage {
  const UnconfirmedMessage({
    required this.id,
    required this.channelId,
    required this.contentType,
    required this.body,
    required this.timestamp,
    this.audio,
    this.replyTo,
  });

  final String id;
  final String channelId;
  final String contentType;
  final String body;
  final DateTime timestamp;

  /// A voice note's recording, kept on the device (null for text).
  final UnconfirmedAudio? audio;

  /// The earlier message it replies to.
  final QuotedMessage? replyTo;
}

class UnconfirmedAudio {
  const UnconfirmedAudio({
    required this.localPath,
    required this.blobId,
    required this.mimeType,
    required this.size,
    required this.durationMs,
    required this.chunkSize,
    required this.chunkCount,
  });

  final String localPath;
  final String blobId;
  final String mimeType;
  final int size;
  final int durationMs;
  final int chunkSize;
  final int chunkCount;
}

abstract class MessageRepository {
  /// Live stream of messages for [channelId], ordered oldest→newest.
  Stream<List<Message>> watchMessages(String channelId);

  Future<void> insertOutbound({
    required String id,
    required String channelId,
    required String senderId,
    required String contentType,
    required String body,
    required DateTime timestamp,
    String? metadata,
    QuotedMessage? replyTo,
  });

  /// The core's number for a chat; null for one it hasn't made yet.
  Future<int?> serverChannelId(String channelId);

  Future<void> setEmojis(String messageId, MessageEmojis emojis);

  Future<void> upsertLocalAudioAttachment({
    required String messageId,
    required String localPath,
    required String blobId,
    required String mimeType,
    required int size,
    required int durationMs,
    int slotIndex = 0,
    int? chunkSize,
    int? chunkCount,
  });

  Future<void> updateMessageStatus(String messageId, MessageStatus status);

  /// A message's status now; null when there is no such message.
  Future<MessageStatus?> messageStatus(String messageId);

  /// Messages this device sent that the core hasn't confirmed (sending, or
  /// sent), oldest first. A voice note whose recording is gone has no [audio].
  Future<List<UnconfirmedMessage>> unconfirmedOutbound();

  void dispose();
}
