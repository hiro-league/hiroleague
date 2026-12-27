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
import '../../core/constants/app_strings.dart';
import '../../core/errors/app_exception.dart';
import '../../core/logging/device_problems.dart';
import '../../core/utils/blob_id.dart';
import '../../core/utils/logger.dart';
import '../../data/remote/gateway/gateway_contract.dart';
import '../../data/remote/gateway/unified_message.dart';
import '../../data/repositories/message_repository_impl.dart';
import '../../domain/repositories/message_repository.dart';
import '../../domain/models/message/message_marks.dart';
import '../../domain/models/message/message_status.dart';
import '../../domain/services/audio_recording_service.dart';
import '../../platform/storage/audio_storage_service.dart';
import 'outbox.dart';

part 'message_send_notifier.g.dart';

// keepAlive: action service with no reactive state — must not be auto-disposed
// mid-send since sendText() crosses async gaps and uses ref after awaits.
@Riverpod(keepAlive: true)
class MessageSendNotifier extends _$MessageSendNotifier {
  static const _uuid = Uuid();
  static final _log = Logger.get('MessageSendNotifier');

  // Each message stays in the outbox until the core confirms it
  // (message.received marks it delivered); see [Outbox].
  static const _checkEvery = Duration(seconds: 10);
  final _outbox = Outbox();
  // One resend pass at a time: the timer and a reconnect may both start one.
  bool _resending = false;
  // The line came back during a pass: send everything once more after it.
  bool _forceAgain = false;
  // The messages left unconfirmed by an earlier run are taken back once, at
  // the first check while connected (Ground B phase 2).
  bool _restored = false;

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
  /// [force] (the line just came back), else those due (see [Outbox]). Does
  /// nothing while offline: a send then counts no try, and the line coming back
  /// sends them all.
  Future<void> resendUnconfirmed({bool force = false}) async {
    if (ref.read(gatewayProvider) is! GatewayConnected) return;
    if (_resending) {
      _forceAgain = _forceAgain || force;
      return;
    }
    _resending = true;
    try {
      final repo = ref.read(messageRepositoryProvider);
      final gateway = ref.read(gatewayProvider.notifier);
      if (!_restored) await _restoreUnconfirmed(repo);
      var forced = force;
      do {
        _forceAgain = false;
        await _resendPass(repo, gateway, force: forced);
        forced = true;
      } while (_forceAgain);
    } finally {
      _resending = false;
    }
  }

  Future<void> _resendPass(
    MessageRepository repo,
    GatewayNotifier gateway, {
    required bool force,
  }) async {
    for (final id in _outbox.ids) {
      final status = await repo.messageStatus(id);
      if (status == null ||
          status == MessageStatus.delivered ||
          status == MessageStatus.read) {
        _outbox.drop(id); // confirmed, or gone
        continue;
      }
      switch (_outbox.stepFor(id, force: force)) {
        case OutboxStep.wait:
          continue;
        case OutboxStep.giveUp:
          // One the gateway refuses every time (too big) must not be sent forever.
          _outbox.drop(id);
          await repo.updateMessageStatus(id, MessageStatus.failed);
          _log.warning(
            'Message not confirmed after ${_outbox.maxTries} tries — marked failed',
            fields: {'message_id': id},
          );
        case OutboxStep.send:
          await _attempt(repo, gateway, id);
      }
    }
  }

  /// Takes back the messages an earlier run left unconfirmed (the app was
  /// closed or reloaded while they waited): each is rebuilt from what the
  /// device keeps and sent again, unless too old or its recording is gone.
  Future<void> _restoreUnconfirmed(MessageRepository repo) async {
    final auth = ref.read(authProvider).value;
    if (auth is! AuthAuthenticated) return;
    _restored = true;
    final audioStorage = ref.read(audioStorageProvider);
    for (final kept in await repo.unconfirmedOutbound()) {
      if (_outbox.holds(kept.id)) continue; // written in this run
      final payload = await _rebuild(kept, auth.identity.deviceId, audioStorage);
      if (payload == null || _outbox.tooOldToSend(kept.timestamp)) {
        await repo.updateMessageStatus(kept.id, MessageStatus.failed);
        _log.info(
          'Unsent message from before the app restarted — marked failed',
          fields: {'message_id': kept.id, 'kept': payload != null},
        );
        continue;
      }
      _outbox.keep(kept.id, payload);
    }
  }

  Future<Map<String, dynamic>?> _rebuild(
    UnconfirmedMessage kept,
    String deviceId,
    AudioStorageService audioStorage,
  ) async {
    if (kept.contentType == ContentWire.text) {
      return _frame(
        messageId: kept.id,
        channelId: kept.channelId,
        deviceId: deviceId,
        timestamp: kept.timestamp,
        replyTo: kept.replyTo,
        content: ContentItem(contentType: ContentWire.text, body: kept.body),
      );
    }
    final audio = kept.audio;
    if (kept.contentType != ContentWire.audio || audio == null) return null;
    final bytes = await audioStorage.loadBytes(audio.localPath);
    if (bytes == null || bytes.isEmpty) return null;
    return _frame(
      messageId: kept.id,
      channelId: kept.channelId,
      deviceId: deviceId,
      timestamp: kept.timestamp,
      replyTo: kept.replyTo,
      content: _audioItem(
        base64Body: base64Encode(bytes),
        durationMs: audio.durationMs,
        mimeType: audio.mimeType,
        blobId: audio.blobId,
        size: audio.size,
        chunkSize: audio.chunkSize,
        chunkCount: audio.chunkCount,
      ),
    );
  }

  /// The frame a message goes out in. Built with the typed model so toJson()
  /// is the single serialization path: a schema change fails here at compile
  /// time.
  static Map<String, dynamic> _frame({
    required String messageId,
    required String channelId,
    required String deviceId,
    required DateTime timestamp,
    required ContentItem content,
    QuotedMessage? replyTo,
  }) {
    return UnifiedMessage(
      routing: MessageRouting(
        id: messageId,
        channel: AppConstants.gatewayChannelName,
        direction: UnifiedMessageWire.directionOutbound,
        senderId: deviceId,
        timestamp: timestamp.toUtc().toIso8601String(),
        metadata: {
          MetadataWire.chatChannelId: channelId,
          MetadataWire.replyTo: ?replyTo?.toJson(),
        },
      ),
      content: [content],
    ).toJson();
  }

  static ContentItem _audioItem({
    required String base64Body,
    required int durationMs,
    required String mimeType,
    required String blobId,
    required int size,
    required int chunkSize,
    required int chunkCount,
  }) {
    return ContentItem(
      contentType: ContentWire.audio,
      body: base64Body,
      metadata: {
        'duration_ms': durationMs,
        'mime_type': mimeType,
        'blob_id': blobId,
        'size': size,
        'chunk_size': chunkSize,
        'chunk_count': chunkCount,
      },
    );
  }

  /// Keeps [payload] until the core confirms [messageId], and sends it now.
  Future<void> _sendKept(
    MessageRepository repo,
    GatewayNotifier gateway,
    String messageId,
    Map<String, dynamic> payload,
  ) async {
    _outbox.keep(messageId, payload);
    await _attempt(repo, gateway, messageId);
  }

  Future<void> _attempt(
    MessageRepository repo,
    GatewayNotifier gateway,
    String messageId,
  ) async {
    final payload = _outbox.payloadOf(messageId);
    // Not connected: it stays "sending", counts no try, and goes when the line
    // comes back.
    if (payload == null || !gateway.send(payload)) return;
    _outbox.sent(messageId);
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
    QuotedMessage? replyTo,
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
          replyTo: replyTo,
        );

        await _sendKept(
          repo,
          gateway,
          messageId,
          _frame(
            messageId: messageId,
            channelId: channelId,
            deviceId: identity.deviceId,
            timestamp: now,
            replyTo: replyTo,
            content: ContentItem(contentType: ContentWire.text, body: text),
          ),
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

  /// Puts the person's emoji on a message, or takes it off (empty). It shows
  /// once the core has it; throws [AppException] with why it doesn't.
  Future<void> react({
    required String channelId,
    required String messageId,
    required String emoji,
  }) async {
    final repo = ref.read(messageRepositoryProvider);
    final client = ref.read(gatewayProvider.notifier).requestClient;
    final serverId = await repo.serverChannelId(channelId);
    if (client == null || serverId == null) {
      throw const NetworkException(AppStrings.notConnected);
    }
    final Map<String, dynamic> answer;
    try {
      answer = await client.request(
        'messages.react',
        params: {
          'channel_id': serverId,
          'message_id': messageId,
          'emoji': emoji,
        },
        idempotent: false,
      );
    } catch (e) {
      _log.warning('An emoji got no answer', fields: {'error': '$e'});
      throw const NetworkException(AppStrings.notConnected);
    }
    final data = answer['data'];
    if (answer['status'] != 'ok' || data is! Map) {
      final error = answer['error'];
      throw GatewayException(
        error is Map ? '${error['message']}' : AppStrings.errorGeneric,
      );
    }
    await repo.setEmojis(messageId, MessageEmojis.read(data['emojis']));
  }

  /// Records an audio message, persists locally, and sends to the server.
  ///
  /// Inserts an optimistic DB row with [MessageStatus.sending] and sends the
  /// audio as a base64-encoded [ContentItem] through the gateway, kept until
  /// the core confirms it (see [_outbox]). Throws [AppException] on failure.
  Future<void> sendAudio({
    required String channelId,
    required AudioRecordingResult recordingResult,
    QuotedMessage? replyTo,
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
          replyTo: replyTo,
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
          _frame(
            messageId: messageId,
            channelId: channelId,
            deviceId: identity.deviceId,
            timestamp: now,
            replyTo: replyTo,
            content: _audioItem(
              base64Body: base64Body,
              durationMs: recordingResult.durationMs,
              mimeType: recordingResult.mimeType,
              blobId: blobId,
              size: bytes.length,
              chunkSize: chunkSize,
              chunkCount: chunkCount,
            ),
          ),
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
