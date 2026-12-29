/**
 * Declarative manifest for the "Features" tab: a card for each feature the owner switches on or off as a whole (the
 * ledger's `owner_switch`), holding its switch and everything it is set up with, and the permission gate's limits, beside
 * Initiation, whose messages they hold first. A card dims its settings while its feature is off.
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import { switchedOff } from '$lib/features/preferences/shared/feature-gates';
import type { PrefTabManifest } from '$lib/features/preferences/widgets/manifest/manifest-types';

export const FEATURES_MANIFEST: PrefTabManifest = {
  cards: [
    // Initiation (Hiro Row 1 - Mind B): how often Hiro wakes and for whom, then the turn that decides and writes
    {
      kind: 'card',
      id: 'initiation',
      title: 'Initiation',
      bodyId: PREFERENCES_SECTION_BODY_IDS.featuresInitiation,
      collapsible: true,
      body: [
        // Both switches write features.off, so one of them holds its path for the search and the order
        { kind: 'custom', component: 'initiationSwitch', paths: ['features.off'] },
        {
          kind: 'gated',
          disabledWhen: switchedOff('initiation'),
          fields: [
            { kind: 'custom', component: 'initiationSettings', paths: ['initiation.wake_every_min'] },
            {
              kind: 'grid',
              fields: [
                { kind: 'aiProfile', path: 'initiation.profile' },
                { kind: 'number', path: 'initiation.wakes_kept_days' }
              ]
            },
            {
              kind: 'grid',
              fields: [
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
        }
      ]
    },
    // What the gate holds every one of them to: first the conversations Initiation starts, then the check-ins
    {
      kind: 'card',
      id: 'limits',
      title: 'Limits on messages Hiro starts',
      description:
        'What the permission gate holds the conversations Hiro starts and its reminder check-ins to. Your messages and due reminders always pass, and so does a check-in about a reminder you asked for whose importance is strong.',
      bodyId: PREFERENCES_SECTION_BODY_IDS.featuresLimits,
      collapsible: true,
      body: [
        // Kept as "starts nothing"; the switch shows it the right way up
        {
          kind: 'toggle',
          path: 'limits.starts_nothing',
          inverted: true,
          label: 'Hiro can start conversations',
          hint: 'Off: Hiro starts nothing by itself, neither from Initiation nor a reminder check-in. Due reminders still arrive at their time.'
        },
        {
          kind: 'grid',
          fields: [
            { kind: 'time', path: 'limits.quiet_from', endPath: 'limits.quiet_to', label: 'Quiet hours' },
            { kind: 'number', path: 'limits.gap_hours' },
            { kind: 'number', path: 'limits.most_per_day' },
            { kind: 'number', path: 'limits.most_unanswered' },
            { kind: 'number', path: 'limits.most_spent' }
          ]
        }
      ]
    },
    // Reminders (Hiro Row 1 - Mind A): when each part of the day starts, then the reminder agent
    {
      kind: 'card',
      id: 'reminders',
      title: 'Reminders',
      bodyId: PREFERENCES_SECTION_BODY_IDS.featuresReminders,
      collapsible: true,
      body: [
        { kind: 'custom', component: 'remindersSwitch', paths: [] },
        {
          kind: 'gated',
          disabledWhen: switchedOff('reminders'),
          fields: [
            {
              kind: 'panel',
              title: 'Parts of the day',
              hint: 'What "in the morning" and the other parts of the day mean for a reminder: each starts at its time and ends when the next starts. A reminder with a day and no time comes when the morning starts.',
              fields: [
                {
                  kind: 'grid',
                  fields: [
                    { kind: 'time', path: 'reminders.parts_of_day.morning' },
                    { kind: 'time', path: 'reminders.parts_of_day.afternoon' },
                    { kind: 'time', path: 'reminders.parts_of_day.evening' },
                    { kind: 'time', path: 'reminders.parts_of_day.night' }
                  ]
                }
              ]
            },
            { kind: 'toggle', path: 'reminders.wording' },
            {
              kind: 'grid',
              fields: [
                { kind: 'aiProfile', path: 'reminders.agent_profile' },
                { kind: 'number', path: 'reminders.compare_count' }
              ]
            },
            // The prompt in three parts: every call sends the shared one, then its own case's
            {
              kind: 'grid',
              fields: [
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
        }
      ]
    }
  ]
};
