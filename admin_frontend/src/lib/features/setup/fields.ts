// How a setup item's fields are read before they are drawn: the same rules the SDK applies when it checks the values
// (hiro_channel_sdk/offers.py: options_for, recommended), so a page asks exactly what a save will take. Pure, tested
// next to it.
import type { PickOption } from '$kit/ui/pick';
import type { SetupChoice, SetupField, SetupValues } from '$lib/api/setup';

/** The options of `field` that apply to the values given so far: all of them, or, for a field that depends on another,
 * those that go with that field's value. */
export function optionsFor(field: SetupField, values: SetupValues): SetupChoice[] {
  if (!field.depends_on) return field.options;
  const on = values[field.depends_on] ?? '';
  return field.options.filter((o) => o.when === '' || o.when === on);
}

/** The option taken when the person picks none: the one marked recommended for the values so far ('' = none). */
export function recommendedFor(field: SetupField, values: SetupValues): string {
  return optionsFor(field, values).find((o) => o.recommended)?.value ?? '';
}

/** Whether `field` is asked now: a depending field waits for the field it depends on, and one with no option for that
 * value is not asked at all. */
export function asked(field: SetupField, values: SetupValues): boolean {
  if (!field.depends_on) return true;
  return !!values[field.depends_on] && optionsFor(field, values).length > 0;
}

/** What `field` holds now: what the person picked, else the recommended option, so nothing is picked unseen. */
export function valueOf(field: SetupField, values: SetupValues): string {
  return values[field.key] || recommendedFor(field, values);
}

/** The options as a dropdown's choices, the recommended one saying so. */
export function pickOptions(field: SetupField, values: SetupValues): PickOption[] {
  return optionsFor(field, values).map((o) => ({ value: o.value, label: o.recommended ? `${o.label} (recommended)` : o.label }));
}

/** The sign-in name taken from a person's name: its first word, in small letters, with only what a sign-in name may
 * hold (letters, digits, dots, dashes, @ and _). "Michel Habib" signs in as "michel". */
export function signInFrom(name: string): string {
  const first = name.trim().split(/\s+/)[0] ?? '';
  return first.toLowerCase().replace(/[^\p{L}\p{N}_.@-]/gu, '');
}
