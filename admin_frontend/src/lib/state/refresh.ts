// How often a page that shows a list reads it again by itself, with the kit's `poll` or a Resource's `every` (both rest
// while the browser tab is hidden, and run at once when it shows again).

/** A list the core answers from what it holds: people, devices, providers, reminders. They seldom change, and a page
 * shown again reads at once. */
export const LIST_EVERY_MS = 15_000;

/** What costs more to read: the model catalog, and the servers and plan tools the core has to ask. */
export const STATUS_EVERY_MS = 30_000;
