/**
 * Declarative manifest for the "Reminders and limits" tab (Hiro Row 1 - Mind A, phase 6), as Michel approved its
 * mockup: the permission gate's limits on the messages Hiro starts (with where they are sent), when each part of the
 * day starts, and, under "show advanced", the wording of due reminders and how many open reminders a note is compared
 * with. The reminder agent's AI profile and prompt stay on the Agent tab, beside Hiro's other jobs.
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import { switchedOff, switchedOffBanner } from '$lib/features/preferences/shared/feature-gates';
import type { PrefTabManifest } from '$lib/features/preferences/widgets/manifest/manifest-types';

export const REMINDERS_MANIFEST: PrefTabManifest = {
  cards: [
    {
      kind: 'card',
      id: 'remindersLimits',
      title: 'Limits on messages Hiro starts',
      description:
        'What the permission gate holds a reminder check-in to. Your messages and due reminders always pass, and so does a check-in about a reminder you asked for whose importance is strong.',
      bodyId: PREFERENCES_SECTION_BODY_IDS.remindersLimits,
      collapsible: true,
      body: [
        { kind: 'toggle', path: 'limits.starts_nothing' },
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
    // Initiation (Hiro Row 1 - Mind B): how often Hiro wakes and how long its wakes are kept, dimmed while the owner
    // has it switched off; whom he may write to first is still a mockup
    {
      kind: 'card',
      id: 'remindersInitiation',
      title: 'Initiation',
      bodyId: PREFERENCES_SECTION_BODY_IDS.remindersInitiation,
      collapsible: true,
      body: [
        {
          kind: 'gated',
          disabledWhen: switchedOff('initiation'),
          banner: switchedOffBanner('initiation'),
          fields: [
            { kind: 'custom', component: 'initiationSettings', paths: ['initiation.wake_every_min'] },
            { kind: 'grid', fields: [{ kind: 'number', path: 'initiation.wakes_kept_days' }] }
          ]
        }
      ]
    },
    {
      kind: 'card',
      id: 'remindersPartsOfDay',
      title: 'Parts of the day',
      description:
        'What "in the morning" and the other parts of the day mean for a reminder: each starts at its time and ends when the next starts. A reminder with a day and no time comes when the morning starts.',
      bodyId: PREFERENCES_SECTION_BODY_IDS.remindersPartsOfDay,
      collapsible: true,
      body: [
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
    {
      kind: 'card',
      id: 'remindersWording',
      title: 'Reminders',
      description: 'How the reminder system words a due reminder and spots a reminder you already have.',
      bodyId: PREFERENCES_SECTION_BODY_IDS.remindersWording,
      collapsible: true,
      body: [
        // Dimmed while the owner has reminders switched off as a whole (General → Features)
        {
          kind: 'gated',
          disabledWhen: switchedOff('reminders'),
          banner: switchedOffBanner('reminders'),
          fields: [
            { kind: 'toggle', path: 'reminders.wording' },
            { kind: 'grid', fields: [{ kind: 'number', path: 'reminders.compare_count' }] }
          ]
        }
      ]
    }
  ]
};
