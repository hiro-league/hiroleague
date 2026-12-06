import 'dart:async';
import 'dart:convert';

import 'package:riverpod_annotation/riverpod_annotation.dart';
import 'package:uuid/uuid.dart';

import '../../application/auth/auth_notifier.dart';
import '../../application/auth/auth_state.dart';
import '../../application/gateway/gateway_notifier.dart';
import '../../application/gateway/gateway_state.dart';
import '../../application/policy/policy_notifier.dart';
import '../../core/constants/app_constants.dart';
import '../../core/errors/app_exception.dart';
import '../../core/logging/device_problems.dart';
import '../../core/utils/blob_id.dart';
import '../../core/utils/logger.dart';
import '../../data/remote/gateway/gateway_contract.dart';
import '../../data/remote/gateway/unified_message.dart';
import '../../data/repositories/message_repository_impl.dart';
import '../../domain/repositories/message_repository.dart';
import '../../domain/models/message/message_status.dart';
import '../../domain/services/audio_recording_service.dart';
import '../../platform/storage/audio_storage_service.dart';

part 'message_send_notifier.g.dart';

/// An outgoing message the core hasn't confirmed yet: its frame, kept to send
/// again, and its tries.
class _Unconfirmed {
  _Unconfirmed(this.payload);

  final Map<String, dynamic> payload;
  int tries = 0;
  DateTime lastSentAt = DateTime.fromMillisecondsSinceEpoch(0);
}

// keepAlive: action service with no reactive state — must not be auto-disposed
// mid-send since sendText() crosses async gaps and uses ref after awaits.
@Riverpod(keepAlive: true)
class MessageSendNotifier extends _$MessageSendNotifier {
  static const _uuid = Uuid();
  static final _log = Logger.get('MessageSendNotifier');

  // A message is kept until the core confirms it (message.received marks it
  // delivered) and sent again when the line comes back, and every
  // [_resendAfter] while it stays unconfirmed. Before, the app marked it sent
  // when it left and never sent it again, so one sent on a dropped line was
  // lost (Ground B phase 2). The core keeps a resent message once.
  static const _resendAfter = Duration(seconds: 20);
  static const _checkEvery = Duration(seconds: 10);
  // After this many tries it is marked failed: one the gateway refuses every
  // time (too big) must not be sent forever.
  static const _maxTries = 5;
  final Map<String, _Unconfirmed> _outbox = {};

  @override
  void build() {
    ref.listen<GatewayState>(gatewayProvider, (previous, next) {
      if (next is GatewayConnected && previous is! GatewayConnected) {
        unawaited(resendUnconfirmed(force: true));
      }
    });
    final timer = Timer.periodic(
      _checkEvery,
      (_) => unawaited(resendUnconfirmed()),
    );
    ref.onDispose(timer.cancel);
  }

  /// Sends again each kept message the core hasn't confirmed: all of them when
  /// [force] (the line just came back), else those sent [_resendAfter] ago.
  Future<void> resendUnconfirmed({bool force = false}) async {
    if (_outbox.isEmpty) return;
    final repo = ref.read(messageRepositoryProvider);
    final gateway = ref.read(gatewayProvider.notifier);
    final now = DateTime.now();
    for (final entry in [..._outbox.entries]) {
      final status = await repo.messageStatus(entry.key);
      if (status == null ||
          status == MessageStatus.delivered ||
          status == MessageStatus.read) {
        _outbox.remove(entry.key); // confirmed, or gone
        continue;
      }
      if (!force && now.difference(entry.value.lastSentAt) < _resendAfter) {
        continue;
      }
      if (entry.value.tries >= _maxTries) {
        _outbox.remove(entry.key);
        await repo.updateMessageStatus(entry.key, MessageStatus.failed);
        _log.warning(
          'Message not confirmed after $_maxTries tries — marked failed',
          fields: {'message_id': entry.key},
        );
        continue;
      }
      await _attempt(repo, gateway, entry.key, entry.value);
    }
  }

  /// Keeps [payload] until the core confirms [messageId], and sends it now.
  Future<void> _sendKept(
    MessageRepository repo,
    GatewayNotifier gateway,
    String messageId,
    Map<String, dynamic> payload,
  ) async {
    final entry = _Unconfirmed(payload);
    _outbox[messageId] = entry;
    await _attempt(repo, gateway, messageId, entry);
  }

  Future<void> _attempt(
    MessageRepository repo,
    GatewayNotifier gateway,
    String messageId,
    _Unconfirmed entry,
  ) async {
    entry.tries += 1;
    entry.lastSentAt = DateTime.now();
    // Not connected: it stays "sending" and goes when the line comes back.
    if (!gateway.send(entry.payload)) return;
    final status = await repo.messageStatus(messageId);
    if (status == MessageStatus.sending) {
      // Left the phone (one tick); delivered once the core confirms it.
      await repo.updateMessageStatus(messageId, MessageStatus.sent);
    }
  }

  /// Sends a text message to [channelId].
  ///
  /// Writes optimistically to the DB with [MessageStatus.sending] and sends it
  /// through the gateway, kept until the core confirms it (see [_outbox]).
  /// Throws [AppException] on failure so the caller (UI) can surface the error.
  Future<void> sendText({
    required String channelId,
    required String text,
  }) async {
    final authState = ref.read(authProvider).value;
    if (authState is! AuthAuthenticated) return;

    final identity = authState.identity;
    final messageId = _uuid.v4();
    final now = DateTime.now().toUtc();

    // Capture all refs before the first await — ref must not be read after an
    // async gap in case the provider is rebuilt between awaits (Riverpod v3).
    final repo = ref.read(messageRepositoryProvider);
    final gateway = ref.read(gatewayProvider.notifier);
    final requestVoiceReply = ref.read(
      channelVoiceReplyEnabledProvider(channelId),
    );

    // The message's own story: a problem while it is sent carries its id (device_problems.dart).
    await DeviceProblems.inStory(messageId, () async {
      try {
        await repo.insertOutbound(
          id: messageId,
          channelId: channelId,
          senderId: identity.deviceId,
          contentType: ContentWire.text,
          body: text,
          timestamp: now,
        );

        // Build the outbound UnifiedMessage using the typed model so that
        // toJson() is the single authoritative serialization path. If the schema
        // changes, only UnifiedMessage.toJson() needs updating — this call site
        // will fail at compile time if required fields are removed or renamed.
        await _sendKept(
          repo,
          gateway,
          messageId,
          UnifiedMessage(
            routing: MessageRouting(
              id: messageId,
              channel: AppConstants.gatewayChannelName,
              direction: UnifiedMessageWire.directionOutbound,
              senderId: identity.deviceId,
              timestamp: now.toIso8601String(),
              metadata: {
                MetadataWire.chatChannelId: channelId,
                if (requestVoiceReply) MetadataWire.requestVoiceReply: true,
              },
            ),
            content: [ContentItem(contentType: ContentWire.text, body: text)],
          ).toJson(),
        );
      } on AppException {
        _log.error('Failed to send message — DB or storage error');
        rethrow;
      } catch (e) {
        _log.error('Failed to send message (unexpected)', error: e);
        throw UnknownException(e.toString());
      }
    });
  }

  /// Records an audio message, persists locally, and sends to the server.
  ///
  /// Inserts an optimistic DB row with [MessageStatus.sending] and sends the
  /// audio as a base64-encoded [ContentItem] through the gateway, kept until
  /// the core confirms it (see [_outbox]). Throws [AppException] on failure.
  Future<void> sendAudio({
    required String channelId,
    required AudioRecordingResult recordingResult,
  }) async {
    final authState = ref.read(authProvider).value;
    if (authState is! AuthAuthenticated) return;

    final identity = authState.identity;
    final messageId = _uuid.v4();
    final now = DateTime.now().toUtc();

    final repo = ref.read(messageRepositoryProvider);
    final gateway = ref.read(gatewayProvider.notifier);
    // Captured before first await — ref must not be read across async gaps.
    final audioStorage = ref.read(audioStorageProvider);
    final voiceInputAllowed =
        ref.read(channelCapabilitiesProvider(channelId))?.input.voice ?? true;
    final requestVoiceReply = ref.read(
      channelVoiceReplyEnabledProvider(channelId),
    );

    // The message's own story: a problem while it is sent carries its id (device_problems.dart).
    await DeviceProblems.inStory(messageId, () async {
      try {
        if (!voiceInputAllowed) {
          throw const UnknownException(
            'Voice messages are unavailable for this chat.',
          );
        }
        // 1. Resolve the byte payload. On web the recorder may only give us a
        // blob URL, so save/load that source before publishing the blob cache row.
        var bytes = recordingResult.bytes;
        if (bytes.isEmpty) {
          final sourcePath = await audioStorage.save(
            messageId: messageId,
            bytes: bytes,
            tempPath: recordingResult.tempPath,
            blobUrl: recordingResult.tempPath,
          );
          bytes = (await audioStorage.loadBytes(sourcePath)) ?? bytes;
        }
        if (bytes.isEmpty) {
          throw const UnknownException('Recorded audio was empty.');
        }

        final blobId = blobIdForBytes(bytes);
        final chunkSize = defaultBlobChunkSize;
        final chunkCount = blobChunkCountForSize(bytes.length, chunkSize);
        const slotIndex = 0;
        final localPath = await audioStorage.saveBytes(
          messageId: attachmentStorageId(messageId, slotIndex),
          bytes: bytes,
          mimeType: recordingResult.mimeType,
        );
        final base64Body = base64Encode(bytes);

        // 2. Build metadata JSON stored in the DB. Playback comes from the
        // attachment row; metadata is retained only for non-playback details.
        final metadataJson = jsonEncode({
          'duration_ms': recordingResult.durationMs,
          'mime_type': recordingResult.mimeType,
        });

        // 3. Insert optimistic row and its ready local attachment.
        await repo.insertOutbound(
          id: messageId,
          channelId: channelId,
          senderId: identity.deviceId,
          contentType: ContentWire.audio,
          body: '',
          metadata: metadataJson,
          timestamp: now,
        );
        await repo.upsertLocalAudioAttachment(
          messageId: messageId,
          localPath: localPath,
          blobId: blobId,
          mimeType: recordingResult.mimeType,
          size: bytes.length,
          durationMs: recordingResult.durationMs,
          chunkSize: chunkSize,
          chunkCount: chunkCount,
        );

        // 4. Send over WebSocket, kept until the core confirms it.
        await _sendKept(
          repo,
          gateway,
          messageId,
          UnifiedMessage(
            routing: MessageRouting(
              id: messageId,
              channel: AppConstants.gatewayChannelName,
              direction: UnifiedMessageWire.directionOutbound,
              senderId: identity.deviceId,
              timestamp: now.toIso8601String(),
              metadata: {
                MetadataWire.chatChannelId: channelId,
                if (requestVoiceReply) MetadataWire.requestVoiceReply: true,
              },
            ),
            content: [
              ContentItem(
                contentType: ContentWire.audio,
                body: base64Body,
                metadata: {
                  'duration_ms': recordingResult.durationMs,
                  'mime_type': recordingResult.mimeType,
                  'blob_id': blobId,
                  'size': bytes.length,
                  'chunk_size': chunkSize,
                  'chunk_count': chunkCount,
                },
              ),
            ],
          ).toJson(),
        );
      } on AppException {
        _log.error('Failed to send audio — DB or storage error');
        rethrow;
      } catch (e) {
        _log.error('Failed to send audio (unexpected)', error: e);
        throw UnknownException(e.toString());
      }
    });
  }
}
