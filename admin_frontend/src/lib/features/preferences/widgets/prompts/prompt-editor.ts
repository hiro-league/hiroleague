import type { PromptProfile } from '$lib/api/preferences';

/**
 * Shape the unified prompt-editor dialog edits. A `single` model edits one markdown string; a
 * `library` model edits a whole `dict[id → profile]` (the retrieval-agent prompt library),
 * which round-trips to the backend as one writeWhole path.
 */
export type PromptDialogModel =
  /** Without `defaultText` there is no built-in text to restore; `mayBeEmpty`: an empty text can be saved. */
  | { kind: 'single'; initialValue: string; defaultText?: string; mayBeEmpty?: boolean }
  | {
      kind: 'library';
      initialDict: Record<string, PromptProfile>;
      /** Id of the locked built-in profile (its prompt is the "Restore default" source). */
      defaultId: string;
      /** Version selected on the page when the dialog opened. */
      initialSelectedId: string;
      /**
       * Action to run immediately on open, so the page's New / Duplicate icons reuse the dialog's
       * own logic: 'create' opens into a fresh blank profile, 'duplicate' into a copy of
       * `initialSelectedId`. Omit to just open on the selected version (Edit).
       */
      initialAction?: 'create' | 'duplicate';
    };

/** What the dialog hands back to the parent on Save (parent maps it to a PATCH payload). */
export type PromptSavePayload =
  | { kind: 'single'; value: string }
  | { kind: 'library'; dict: Record<string, PromptProfile> };

export function slugifyPromptLabel(label: string): string {
  const base = label
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return base || 'profile';
}

/** First unused id derived from `base` against the existing keys (base, base_2, base_3, …). */
export function uniquePromptId(base: string, existing: Record<string, unknown>): string {
  let id = base;
  let n = 2;
  while (id in existing) {
    id = `${base}_${n}`;
    n += 1;
  }
  return id;
}
