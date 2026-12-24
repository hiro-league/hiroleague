/**
 * Declarative manifest for the Agent tab (manifest rollout). Replaces `AgentSection`'s two cards:
 * Chat Settings (name / window / citation toggles + chat instructions) and Agent memory (the master
 * enable toggle gating the recall/remember toggles + top-k). The tab's field order derives from this
 * manifest (`AGENT_FIELD_ORDER`).
 *
 * `chat.preferred_answering_language` is an editable agent-tab schema field the UI intentionally
 * doesn't surface (see the manifest test's UNEXPOSED set).
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import { switchedOff, switchedOffBanner } from '$lib/features/preferences/shared/feature-gates';
import type { WorkspacePreferences } from '$lib/api/preferences';
import {
  manifestFieldPaths,
  type PrefFieldSpec,
  type PrefTabManifest
} from '$lib/features/preferences/widgets/manifest/manifest-types';

const memoryOff = (d: WorkspacePreferences) => !d.memory.enabled;

const factsOff = (d: WorkspacePreferences) => !d.memory.person.enabled;

// Each field is its own grid cell, gated by the switch it belongs to: long-term memory's, or that of the facts Hiro
// remembers about people. Neither switch reaches the other's fields, nor the skills.
const gatedBy = (disabledWhen: (d: WorkspacePreferences) => boolean) => (field: PrefFieldSpec): PrefFieldSpec => ({
  kind: 'gated',
  disabledWhen,
  fields: [field]
});
const gatedMemoryField = gatedBy(memoryOff);
const gatedFactsField = gatedBy(factsOff);

export const AGENT_MANIFEST: PrefTabManifest = {
  cards: [
    {
      kind: 'card',
      id: 'agentChatSettings',
      title: 'Chat Settings',
      description: 'Conversation window and knowledge citations for chat replies.',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentChatSettings,
      collapsible: true,
      body: [
        {
          kind: 'grid',
          fields: [
            {
              kind: 'text',
              path: 'memory.user_name',
              maxlength: 120,
              placeholder: 'e.g. Alex',
              hint: 'Anchors your remembered facts to a named person in the memory graph (instead of a generic “User”). Set this once, early. Changing it later won’t rename existing memories — it starts a separate identity and fragments recall. Leave blank to use “User”.'
            },
            { kind: 'number', path: 'chat.max_messages' }
          ]
        },
        // The limits on one turn, and how old a message may be to be answered (advanced: shown with "Show advanced settings").
        {
          kind: 'grid',
          fields: [
            { kind: 'number', path: 'chat.max_tool_rounds' },
            { kind: 'number', path: 'chat.turn_time_limit_s' },
            { kind: 'number', path: 'chat.answer_window_min' }
          ]
        },
        // How long a message Hiro sends keeps trying to reach WhatsApp or the app (Ground B, phase 10)
        {
          kind: 'grid',
          fields: [{ kind: 'number', path: 'chat.trying_hours' }]
        },
        // Toggles stacked in the left column so the prompts fill the right column.
        {
          kind: 'grid',
          fields: [
            {
              kind: 'column',
              fields: [
                { kind: 'toggle', path: 'chat.cite_sources' },
              ]
            },
            {
              kind: 'column',
              fields: [
                {
                  kind: 'prompt',
                  path: 'chat.instructions',
                  hint: 'General answering guidance injected into the current user turn (ahead of the question), alongside any retrieved knowledge and memories. Authored in Markdown; sent to the model as text.',
                  ariaLabel: 'Chat answering instructions (markdown)',
                  editorLabel: 'Instructions markdown editor'
                },
                // Hiro's manners: one text, read by a reply and by a conversation Hiro starts
                {
                  kind: 'prompt',
                  path: 'chat.manners',
                  ariaLabel: 'Manners (markdown)',
                  editorLabel: 'Manners markdown editor'
                }
              ]
            }
          ]
        }
      ]
    },
    {
      kind: 'card',
      id: 'agentTools',
      title: 'Tools',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentTools,
      collapsible: true,
      body: [
        // Left: the main switch (dimmed while no tool needs it), then the tools it turns on. Right: the tools used
        // with agent tools on or off (App status). Each tool's switch writes chat.tools_off.
        {
          kind: 'grid',
          fields: [
            { kind: 'custom', component: 'agentTools', paths: ['chat.tools_enabled'] },
            { kind: 'custom', component: 'alwaysTools', paths: ['chat.tools_off'] }
          ]
        },
        { kind: 'custom', component: 'webSearchKey', paths: [] }
      ]
    },
    // Hiro's skills, beside the tools (What Hiro has in mind, phase 1): each one's switch, and its text to read
    {
      kind: 'card',
      id: 'agentSkills',
      title: 'Skills',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentSkills,
      collapsible: true,
      body: [{ kind: 'custom', component: 'skillSwitches', paths: ['chat.skills_off'] }]
    },
    // The reminder agent (Hiro Row 1 - Mind A): its AI profile and its prompt, beside Hiro's other jobs. The rest of
    // the reminders' settings are the Reminders and limits tab's.
    {
      kind: 'card',
      id: 'agentReminders',
      title: 'Reminders',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentReminders,
      collapsible: true,
      body: [
        // Dimmed while the owner has reminders switched off as a whole (General → Features)
        {
          kind: 'gated',
          disabledWhen: switchedOff('reminders'),
          banner: switchedOffBanner('reminders'),
          fields: [
            { kind: 'grid', fields: [{ kind: 'aiProfile', path: 'reminders.agent_profile' }] },
            // The prompt in three parts: every call sends the shared one, then its own case's
            {
              kind: 'prompt',
              path: 'reminders.agent_prompt',
              hint: 'Sent with every call: who the reminder agent is and how it writes a reminder. Authored in Markdown.',
              ariaLabel: 'Reminder agent shared prompt (markdown)',
              editorLabel: 'Reminder agent shared prompt editor'
            },
            {
              kind: 'prompt',
              path: 'reminders.note_prompt',
              hint: 'Added when Hiro sends a note: how the agent tells a new reminder from one the person already has. Authored in Markdown.',
              ariaLabel: 'Reminder agent note prompt (markdown)',
              editorLabel: 'Reminder agent note prompt editor'
            },
            {
              kind: 'prompt',
              path: 'reminders.look_prompt',
              hint: 'Added at a next look: how the agent reads a person’s reminders again. Authored in Markdown.',
              ariaLabel: 'Reminder agent next look prompt (markdown)',
              editorLabel: 'Reminder agent next look prompt editor'
            }
          ]
        }
      ]
    },
    // The initiation turn (Hiro Row 1 - Mind B): its AI profile and its prompt, beside Hiro's other jobs. How often
    // Hiro wakes is the Reminders and limits tab's.
    {
      kind: 'card',
      id: 'agentInitiation',
      title: 'Initiation',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentInitiation,
      collapsible: true,
      body: [
        // Dimmed while the owner has initiation switched off as a whole (General → Features)
        {
          kind: 'gated',
          disabledWhen: switchedOff('initiation'),
          banner: switchedOffBanner('initiation'),
          fields: [
            { kind: 'grid', fields: [{ kind: 'aiProfile', path: 'initiation.profile' }] },
            {
              kind: 'prompt',
              path: 'initiation.prompt',
              hint: 'Sent when Hiro wakes for a person: how it decides whether to start a conversation, and what it writes. Authored in Markdown.',
              ariaLabel: 'Initiation turn prompt (markdown)',
              editorLabel: 'Initiation turn prompt editor'
            }
          ]
        }
      ]
    },
    {
      kind: 'card',
      id: 'agentMemory',
      title: 'Agent memory',
      description:
        "Long-term conversation memory on the shared Graphiti graph engine — the agent remembers facts from the user's messages and recalls them on later turns. The models, embedder, and graph search it uses live in the Graph Engine tab.",
      bodyId: PREFERENCES_SECTION_BODY_IDS.memoryRetrieval,
      collapsible: true,
      body: [
        { kind: 'toggle', path: 'memory.enabled' },
        {
          kind: 'grid',
          fields: [
            gatedMemoryField({ kind: 'toggle', path: 'memory.extraction.enabled' }),
            gatedMemoryField({ kind: 'toggle', path: 'memory.search.enabled' })
          ]
        },
        // Windowed batch ingestion knobs (memory.extraction.*), gated by long-term memory's switch.
        // How many turns batch into one memory episode and when a batch is closed/flushed.
        {
          kind: 'grid',
          fields: [
            gatedMemoryField({ kind: 'number', path: 'memory.extraction.window_turns' }),
            // Never gated: a skill in use ends with it too
            { kind: 'number', path: 'memory.extraction.session_gap_minutes' },
            // Both long-term memory and the facts wait it out
            gatedBy((d) => memoryOff(d) && factsOff(d))({ kind: 'number', path: 'memory.extraction.idle_flush_hours' }),
            gatedMemoryField({ kind: 'number', path: 'memory.extraction.chunk_min_tokens' })
          ]
        },
        // Extraction-time guidance for chat memory (which facts enter the graph from a two-speaker
        // window) — NOT the answer-time chat instructions, and applied to memory only.
        gatedMemoryField({
          kind: 'prompt',
          path: 'memory.extraction.instructions',
          hint: 'Guidance appended to the graph fact-extractor when ingesting chat memory (a two-speaker window of user + assistant turns). By default it tells the extractor to record facts about the user only, using the assistant’s turns as context. This shapes WHICH facts are stored — it is separate from the answer-time chat instructions, and applies to conversation memory only (not knowledge documents).',
          ariaLabel: 'Memory extraction instructions',
          editorLabel: 'Memory extraction instructions editor'
        }),
        // Memory extraction (Hiro Row 1 - Mind B): what Hiro keeps of each person beside the graph, the facts and
        // short-term memory: its own turns, the size short-term memory is held to, its AI profile and its prompt.
        { kind: 'toggle', path: 'memory.person.enabled' },
        {
          kind: 'grid',
          fields: [
            gatedFactsField({ kind: 'number', path: 'memory.person.extraction_turns' }),
            gatedFactsField({ kind: 'number', path: 'memory.person.short_term_size' }),
            gatedFactsField({ kind: 'number', path: 'memory.person.over_kept_days' }),
            gatedFactsField({ kind: 'number', path: 'memory.person.new_items_per_run' }),
            gatedFactsField({ kind: 'aiProfile', path: 'memory.person.profile' })
          ]
        },
        gatedFactsField({
          kind: 'prompt',
          path: 'memory.person.prompt',
          hint: 'Sent with every memory extraction: how it keeps what Hiro knows about a person and what is on their mind, from the new exchanges of a conversation. Authored in Markdown.',
          ariaLabel: 'Memory extraction prompt (markdown)',
          editorLabel: 'Memory extraction prompt editor'
        })
      ]
    }
  ]
};

/** Agent-tab field order, derived from the manifest — spread into `PREFERENCE_FIELD_ORDER`. */
export const AGENT_FIELD_ORDER: readonly string[] = manifestFieldPaths(AGENT_MANIFEST);
