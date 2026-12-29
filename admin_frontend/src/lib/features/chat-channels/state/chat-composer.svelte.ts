import { errorMessage } from '$kit/api/client';
import { sendChatMessage, type ChatHistoryMessage, type ReplyTo } from '$lib/api/chat-channels';
import { getDeviceSetup } from '$lib/api/https';
import type { ToastKind } from '$kit/ui/toast.svelte';
import { pickRecordingMimeType } from '$lib/features/chat-channels/shared/chat-channel-media';
import {
  buildRecordingBlobFromChunks,
  recordingBlobToBase64,
  stopMediaRecorderAndDetach
} from '$lib/features/chat-channels/shared/chat-channel-recording';
import {
  pauseClock,
  recordedMs,
  resumeClock,
  startClock,
  type RecordingClock
} from '$lib/features/chat-channels/shared/recording-clock';
import { createRecordingMeter, type RecordingMeter } from '$lib/features/chat-channels/shared/recording-meter';
import { cantRecord, type CantRecord } from '$lib/features/https/https-address';
import { quoteOf } from '$lib/features/chat-channels/messages/message-quote';
import { withoutReply, withReply, type PendingReplies } from '$lib/features/chat-channels/state/pending-replies';
import type { ChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import type { ChatChannelsUiPrefs } from '$lib/features/chat-channels/state/chat-channels-ui-prefs.svelte';

// The face test (Hiro Row 1 - Body): in the dev admin only, never built into the live one. Removed at the plan's end.
const faceTestModule = import.meta.env.DEV ? import('$lib/features/chat-channels/face/face-test.svelte') : null;

type ChatComposerOptions = {
  getSelectedChannelId: () => string | null;
  engine: ChatMessagesEngine;
  uiPrefs: ChatChannelsUiPrefs;
  /** Whether a reply can come with a voice: Hiro has one here. */
  canSpeak: () => boolean;
  notify: (kind: ToastKind, message: string) => void;
};

/**
 * Message composer: the draft text box plus microphone capture and the text/voice
 * send flow (optimistic echo + agent-reply arming via the message engine). Owns its
 * own busy/recording state; reads the selected channel back from the parent controller.
 */
export function createChatComposer(opts: ChatComposerOptions) {
  const { getSelectedChannelId, engine, uiPrefs, canSpeak, notify } = opts;

  let draftMessage = $state('');
  let clock = $state<RecordingClock | null>(null);
  let composingBusy = $state(false);
  /** The message each chat's next one replies to: it stays with its chat, and until what goes with it is sent. */
  let replies = $state.raw<PendingReplies>({});
  /** Why the microphone can't be used at this address, shown until the next try or message. */
  let micRefused = $state<CantRecord | null>(null);

  let mediaRecorderObj: MediaRecorder | null = null;
  let recordingChunks: Blob[] = [];
  let meter: RecordingMeter | null = null;

  function stopMeter() {
    meter?.stop();
    meter = null;
  }

  const replyIn = (chat: string | null): ReplyTo | undefined => (chat === null ? undefined : replies[chat]);

  function replyTo(message: ChatHistoryMessage) {
    replies = withReply(replies, String(message.channel_id), quoteOf(message));
  }

  function cancelReply() {
    const chat = getSelectedChannelId();
    if (chat !== null) replies = withoutReply(replies, chat);
  }

  async function submitDraftText() {
    const id = getSelectedChannelId() ? Number(getSelectedChannelId()) : NaN;
    const text = draftMessage.trim();
    if (!Number.isFinite(id) || !text) return;
    // While the face test is on (dev only), a send stays in the page, with no AI.
    const faceTest = faceTestModule ? (await faceTestModule).faceTest : null;
    if (faceTest?.on) {
      draftMessage = '';
      cancelReply();
      faceTest.send(engine, id, text);
      return;
    }
    composingBusy = true;
    micRefused = null;
    const quote = replyIn(String(id));
    try {
      const sent = await sendChatMessage(id, {
        text,
        use_knowledge: uiPrefs.useKnowledge,
        disable_tools: uiPrefs.disableTools || undefined,
        reply_to: quote?.id
      });
      const sentAt = new Date().toISOString();
      draftMessage = '';
      replies = withoutReply(replies, String(id), quote);
      engine.addOptimisticMessage({
        id: sent.message_id,
        message_pk: engine.nextOptimisticPk(),
        channel_id: id,
        sender_type: 'user',
        sender_id: 'admin',
        created_at: sentAt,
        content: [{ content_type: 'text', body: text }],
        metadata: quote && { reply_to: quote }
      });
      engine.markAgentReplyPending(sent.message_id, canSpeak());
    } catch (err) {
      notify('error', errorMessage(err));
    } finally {
      composingBusy = false;
    }
  }

  async function beginRecording() {
    const channelId = getSelectedChannelId();
    if (!channelId || clock !== null) return;
    micRefused = null;
    // A browser gives no page at plain http the microphone: the address is why, not the browser
    if (!window.isSecureContext) {
      micRefused = cantRecord(window.location.origin, await getDeviceSetup().catch(() => null));
      return;
    }
    if (typeof MediaRecorder === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      notify('error', 'Microphone recording is unavailable in this browser.');
      return;
    }
    const id = Number(channelId);
    if (!Number.isFinite(id)) return;
    composingBusy = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = pickRecordingMimeType();
      const mr = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      recordingChunks = [];
      mr.ondataavailable = (ev: BlobEvent) => {
        if (ev.data && ev.data.size > 0) recordingChunks.push(ev.data);
      };
      mr.start(250);
      mediaRecorderObj = mr;
      meter = createRecordingMeter(stream);
      clock = startClock(performance.now());
    } catch (err) {
      clock = null;
      mediaRecorderObj = null;
      notify('error', errorMessage(err));
    } finally {
      composingBusy = false;
    }
  }

  async function finalizeRecording() {
    if (!mediaRecorderObj || clock === null) return;
    const mr = mediaRecorderObj;
    const duration_ms = Math.max(1, Math.round(recordedMs(clock, performance.now())));
    const id = Number(getSelectedChannelId());
    const quote = replyIn(String(id));

    clock = null;
    mediaRecorderObj = null;
    stopMeter();

    await stopMediaRecorderAndDetach(mr);
    // Taken after the stop, which hands over the last piece: a copy taken before it loses the end of the words.
    const chunkSnapshot = recordingChunks;
    recordingChunks = [];

    composingBusy = true;
    try {
      const { blob, effectiveMime } = buildRecordingBlobFromChunks(chunkSnapshot, mr.mimeType);
      const b64 = await recordingBlobToBase64(blob);
      const sent = await sendChatMessage(id, {
        audio_base64: b64,
        audio_mime_type: effectiveMime,
        audio_duration_ms: duration_ms,
        use_knowledge: uiPrefs.useKnowledge,
        disable_tools: uiPrefs.disableTools || undefined,
        reply_to: quote?.id
      });
      const sentAt = new Date().toISOString();
      replies = withoutReply(replies, String(id), quote);
      engine.addOptimisticMessage({
        id: sent.message_id,
        message_pk: engine.nextOptimisticPk(),
        channel_id: id,
        sender_type: 'user',
        sender_id: 'admin',
        created_at: sentAt,
        content: [
          {
            content_type: 'audio',
            body: `optimistic_audio:${sent.message_id}`,
            metadata: {
              duration_ms,
              media_type: effectiveMime,
              optimistic_audio_url: URL.createObjectURL(blob)
            }
          }
        ],
        metadata: quote && { reply_to: quote }
      });
      engine.markAgentReplyPending(sent.message_id, canSpeak());
    } catch (err) {
      notify('error', errorMessage(err));
    } finally {
      composingBusy = false;
    }
  }

  function pauseRecording() {
    if (mediaRecorderObj?.state !== 'recording' || !clock) return;
    mediaRecorderObj.pause();
    clock = pauseClock(clock, performance.now());
  }

  function resumeRecording() {
    if (mediaRecorderObj?.state !== 'paused' || !clock) return;
    mediaRecorderObj.resume();
    clock = resumeClock(clock, performance.now());
  }

  async function discardRecording() {
    if (!mediaRecorderObj || clock === null) return;
    const mr = mediaRecorderObj;
    clock = null;
    mediaRecorderObj = null;
    stopMeter();
    recordingChunks = [];
    await stopMediaRecorderAndDetach(mr);
  }

  /**
   * Stop capture without sending — e.g. user navigates away while recording (avoids orphaned
   * MediaStream tracks). Fire-and-forget from ``onMount`` cleanup is OK; we still await stop so
   * the browser can release the mic.
   */
  async function disposeActiveRecording() {
    const mr = mediaRecorderObj;
    clock = null;
    mediaRecorderObj = null;
    stopMeter();
    recordingChunks = [];
    if (!mr) return;
    await stopMediaRecorderAndDetach(mr);
  }

  return {
    submitDraftText,
    beginRecording,
    finalizeRecording,
    pauseRecording,
    resumeRecording,
    /** How long it is so far, its pauses left out. */
    recordedMs: () => (clock ? recordedMs(clock, performance.now()) : 0),
    /** How loud the microphone is now, 0 to 1. */
    recordingLevel: () => meter?.level() ?? 0,
    discardRecording,
    disposeActiveRecording,
    replyTo,
    cancelReply,

    /** What the open chat's next message replies to. */
    get replyingTo(): ReplyTo | null {
      return replyIn(getSelectedChannelId()) ?? null;
    },
    get micRefused() {
      return micRefused;
    },
    get draftMessage(): string {
      return draftMessage;
    },
    set draftMessage(v: string) {
      draftMessage = v;
    },
    get recordingStartedAt(): number | null {
      return clock?.startedAt ?? null;
    },
    get recordingPaused(): boolean {
      return clock?.pausedAt != null;
    },
    get composingBusy(): boolean {
      return composingBusy;
    }
  };
}
