/**
 * Declarative manifest for the "Skills and tools" tab: what Hiro can do. Each skill's switch and text, then the switches
 * of its tools and the key of the owner's own web search.
 */
import { PREFERENCES_SECTION_BODY_IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
import type { PrefTabManifest } from '$lib/features/preferences/widgets/manifest/manifest-types';

export const SKILLS_TOOLS_MANIFEST: PrefTabManifest = {
  cards: [
    // Hiro's skills (What Hiro has in mind, phase 1): each one's switch, and its text to read
    {
      kind: 'card',
      id: 'agentSkills',
      title: 'Skills',
      bodyId: PREFERENCES_SECTION_BODY_IDS.agentSkills,
      collapsible: true,
      body: [{ kind: 'custom', component: 'skillSwitches', paths: ['chat.skills_off'] }]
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
    }
  ]
};
