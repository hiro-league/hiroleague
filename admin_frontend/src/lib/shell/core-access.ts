/**
 * Permissions phase 2: the core's own features, by id, so each admin page and tab can say which one opens it.
 *
 * A permission is `feature.action`, or `area.feature.action` when an area groups several features (`ai.providers`):
 * a feature's id carries its area. The core declares the features and their actions (source `hiroleague`,
 * domain/core_features.py) and works out each one's level for a person (`/auth/me`'s `levels`): only a grant that
 * reaches everyone's opens a page. This file holds no rule of its own.
 */
export const CORE_FEATURES = [
  'assistant',
  'assistant.characters',
  'conversations',
  'memories',
  'reminders',
  'knowledge',
  'ai.providers',
  'ai.profiles',
  'ai.images',
  'extensions',
  'devices',
  'logs',
  'logs.runs',
  'logs.usage',
  'server',
  'settings'
] as const;

export type CoreFeature = (typeof CORE_FEATURES)[number];

/** Every feature that opens a page of the admin: all but talking to Hiro, which is a chat channel's or a device's. */
export const ADMIN_FEATURES: CoreFeature[] = CORE_FEATURES.filter((f) => f !== 'assistant');
