/**
 * Declarative manifest for the General (models) tab (manifest rollout). Replaces `ModelsSection`'s
 * two cards: Default models (Hiro's chat / default / reading-pictures AI profiles, Hiro's voice profile and the
 * workspace model picks, with inline embedder/reranker downloads) and Modalities (input/output toggle
 * panels). The tab's field order derives from this manifest (`MODELS_FIELD_ORDER`).
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import {
  manifestFieldPaths,
  type PrefTabManifest
} from '$lib/features/preferences/widgets/manifest/manifest-types';

export const MODELS_MANIFEST: PrefTabManifest = {
  cards: [
    // The features the owner switches on or off as a whole: off, a feature's pages hide, Hiro gets none of its tools
    // and its background work stops (the ledger's owner_switch; reminders first)
    {
      kind: 'card',
      id: 'features',
      title: 'Features',
      bodyId: PREFERENCES_SECTION_BODY_IDS.features,
      collapsible: true,
      body: [{ kind: 'custom', component: 'featureSwitches', paths: ['features.off'] }]
    },
    // Https on Hiro's names, off until the owner turns it on; it acts at once, outside the saved preferences
    {
      kind: 'card',
      id: 'https',
      title: 'Https',
      ownerOnly: true,
      bodyId: 'preferences-section-https',
      collapsible: true,
      body: [{ kind: 'custom', component: 'https', paths: [] }]
    },
    // Hiro Row 1 - Body: what draws Hiro's face (a mockup, kept in this browser until the real build), and how its
    // feeling is picked: the mind names it while writing, or a decision model picks it from the words (phase 5)
    {
      kind: 'card',
      id: 'face',
      title: "Hiro's face",
      bodyId: PREFERENCES_SECTION_BODY_IDS.face,
      collapsible: true,
      body: [
        { kind: 'custom', component: 'faceRenderer', paths: [] },
        {
          kind: 'select',
          path: 'feelings.way',
          options: { mind: 'Hiro names it while writing', model: 'A decision model picks it from the words' }
        },
        // Phase 6: how rare the strip's sign is (code keeps it to one message in this many)
        { kind: 'number', path: 'feelings.strip_every' },
        // How rare an action on the face is (laughing): code keeps it to one message in this many
        { kind: 'number', path: 'feelings.action_every' },
        // How strong a feeling must be for Hiro's face to follow its WhatsApp message (advanced: tuned on real chats)
        { kind: 'number', path: 'feelings.whatsapp_face_strength' },
        // Phase 10, an experiment: the reaction to the person's message and the reply's own feeling, each with its
        // action, switched on or off here and from the chat page's message options
        {
          kind: 'grid',
          cols: 2,
          fields: [
            { kind: 'toggle', path: 'feelings.react_feeling' },
            { kind: 'toggle', path: 'feelings.react_action' },
            { kind: 'toggle', path: 'feelings.reply_feeling' },
            { kind: 'toggle', path: 'feelings.reply_action' }
          ]
        },
        {
          kind: 'gated',
          // The reaction always asks the decision model, whichever way picks the reply's feeling
          disabledWhen: (d) =>
            d.feelings.way !== 'model' && !d.feelings.react_feeling && !d.feelings.react_action,
          banner: 'Used when a decision model picks the feeling, and for the reaction.',
          fields: [
            {
              kind: 'grid',
              cols: 2,
              fields: [
                { kind: 'searchProfile', profileKind: 'decision', path: 'feelings.profile' },
                { kind: 'number', path: 'feelings.time_limit_s' },
                { kind: 'number', path: 'feelings.min_probability' },
                { kind: 'number', path: 'feelings.min_probability_extras' }
              ]
            }
          ]
        }
      ]
    },
    {
      kind: 'card',
      id: 'modelsDefault',
      title: 'Default models',
      description:
        "What Hiro chats, reads pictures and speaks with when a character has no profile of its own that can answer, and what its background jobs use.",
      bodyId: PREFERENCES_SECTION_BODY_IDS.modelsChat,
      collapsible: true,
      // Each picker is its own titled cell so the 2-column grid packs (no half-empty rows).
      body: [
        {
          kind: 'grid',
          fields: [
            // Phase 7b step 5: Hiro's chat, reading pictures and Hiro's voice are profiles (Catalog →
            // Profiles), replacing the default chat / TTS models and the default tuning profile.
            { kind: 'aiProfile', path: 'llm.chat_profile' },
            // Beside chat: the profile every background job with none of its own runs on.
            { kind: 'aiProfile', path: 'llm.background_profile' },
            { kind: 'aiProfile', path: 'llm.vision_profile' },
            // The embedders and rerankers are profiles (Catalog → Profiles); each search picks one in
            // the Graph Engine and Knowledge tabs.
            { kind: 'voiceProfile', path: 'voice.hiro_profile' }
          ]
        },
        // Workspace-wide provider HTTP settings: connection keepalive, plus the response timeout and
        // retry count every cloud chat/STT/TTS call uses. Their own row below the model pickers —
        // shared settings, not per-model choices. Bounds/step come from the schema; all take effect
        // on server restart.
        {
          kind: 'grid',
          fields: [
            { kind: 'number', path: 'llm.http_keepalive_s' },
            { kind: 'number', path: 'llm.request_timeout_s' },
            { kind: 'number', path: 'llm.max_retries' }
          ]
        }
      ]
    },
    // Listening to voice messages: the model, its daily limit and what it is told to expect
    {
      kind: 'card',
      id: 'voiceMessages',
      title: 'Voice messages',
      bodyId: PREFERENCES_SECTION_BODY_IDS.modelsStt,
      collapsible: true,
      body: [
        {
          kind: 'grid',
          fields: [
            { kind: 'model', modelKind: 'stt', path: 'llm.default_stt', labelled: true },
            // Ground B, phase 5: listening to voice messages has a daily limit, as every profile has
            { kind: 'number', path: 'llm.stt_max_cost_day' },
          ]
        },
        // What the voice message model is told to expect, and exactly what it gets
        {
          kind: 'custom',
          component: 'voiceHints',
          paths: [
            'llm.voice_hints.languages',
            'llm.voice_hints.names_off',
            'llm.voice_hints.words',
            'llm.voice_hints.free_text'
          ]
        }
      ]
    },
    // Ground B, phase 4: whether the family's words stay in the logs, Graph Runs and the memory traces, and how big
    // the logs folder may grow (the oldest days go first past it)
    {
      kind: 'card',
      id: 'logs',
      title: 'Logs',
      bodyId: 'preferences-section-logs',
      collapsible: true,
      body: [
        { kind: 'toggle', path: 'logs.keep_conversation_text' },
        { kind: 'number', path: 'logs.folder_limit_mb' },
        { kind: 'custom', component: 'langSmith', paths: [] } // saves at once by its own route
      ]
    },
    // Phase 7b: the spoken-clip cache (from HomeHiro's TTS settings): its size, and what it holds and saved.
    {
      kind: 'card',
      id: 'spokenClips',
      title: 'Spoken clips',
      description: 'Clips the extensions had spoken (an alert, a Speak node), kept so the same words in the same voice are not paid for again.',
      bodyId: 'preferences-section-spoken-clips',
      collapsible: true,
      body: [
        { kind: 'number', path: 'voice.clip_cache_mb' },
        { kind: 'custom', component: 'spokenClipsStats', paths: [] }
      ]
    },
    {
      kind: 'card',
      id: 'modelsModalities',
      title: 'Modalities',
      descriptionOf: (ctrl) => ctrl.sectionDescription('media'),
      bodyId: PREFERENCES_SECTION_BODY_IDS.mediaInput,
      collapsible: true,
      body: [
        {
          kind: 'panel',
          title: 'Input Modalities',
          fields: [
            {
              kind: 'grid',
              fields: [
                { kind: 'toggle', path: 'media.input.voice' },
                { kind: 'toggle', path: 'media.input.image' },
                { kind: 'toggle', path: 'media.input.video' },
                { kind: 'toggle', path: 'media.input.file' }
              ]
            }
          ]
        },
        {
          kind: 'panel',
          title: 'Output Modalities',
          fields: [
            {
              kind: 'grid',
              fields: [
                { kind: 'toggle', path: 'media.output.voice' },
                { kind: 'toggle', path: 'media.output.image' },
                { kind: 'toggle', path: 'media.output.video' },
                { kind: 'toggle', path: 'media.output.file' }
              ]
            }
          ]
        }
      ]
    },
    // A part that fails restarts (Ground plan, phase 3): a reply's hand-over limit, and how a channel's program that
    // stopped on its own is started again. All advanced (Michel, Dec 3, 2026: the General tab, a Channels card).
    {
      kind: 'card',
      id: 'channels',
      title: 'Channels',
      description: "How a channel's program that stopped or hung is started again, when a part or the core counts as hung, and how long a reply's hand-over may take.",
      bodyId: 'preferences-section-channels',
      collapsible: true,
      body: [
        {
          kind: 'grid',
          fields: [
            { kind: 'number', path: 'channels.restart_first_s' },
            { kind: 'number', path: 'channels.restart_longest_s' },
            { kind: 'number', path: 'channels.slow_restart_first_s' },
            { kind: 'number', path: 'channels.slow_restart_longest_s' },
            { kind: 'number', path: 'channels.restarts_before_giving_up' },
            { kind: 'number', path: 'channels.send_time_limit_s' },
            // Ground B, phase 12: when a part that answers nothing counts as hung, and the core itself
            { kind: 'number', path: 'channels.silent_after_s' },
            { kind: 'number', path: 'channels.core_stuck_after_min' }
          ]
        }
      ]
    }
  ]
};

/** General-tab field order, derived from the manifest — spread into `PREFERENCE_FIELD_ORDER`. */
export const MODELS_FIELD_ORDER: readonly string[] = manifestFieldPaths(MODELS_MANIFEST);
