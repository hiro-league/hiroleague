/**
 * The preferences on Settings, Hiro: the AI profile Hiro chats with, the voice it speaks with, and its face. The rest
 * of the tab is its character's (HiroTab.svelte, hiro-editor.svelte.ts), which no preference holds.
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import { EMOJI_WAY_LABELS, REPLY_WAY_LABELS } from '$lib/format/reply-ways';
import type { PrefTabManifest } from '$lib/features/preferences/widgets/manifest/manifest-types';

export const HIRO_MANIFEST: PrefTabManifest = {
  cards: [
    {
      kind: 'card',
      id: 'hiroModels',
      title: 'Model and voice',
      bodyId: PREFERENCES_SECTION_BODY_IDS.hiroModels,
      collapsible: true,
      body: [
        {
          kind: 'grid',
          fields: [
            { kind: 'aiProfile', path: 'llm.chat_profile' },
            { kind: 'voiceProfile', path: 'voice.hiro_profile' },
            // How Hiro replies to whoever chose nothing of their own on People, and its voice's emojis (the Chats
            // page's options hold them too)
            { kind: 'select', path: 'voice.replies_with', options: REPLY_WAY_LABELS },
            { kind: 'select', path: 'voice.emoji', options: EMOJI_WAY_LABELS }
          ]
        }
      ]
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
    }
  ]
};
