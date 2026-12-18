// @ts-nocheck -- Hiro Row 1 - Body: typed when the face becomes its package.
// The feelings Hiro's body has a pose for: every expression in expressions.json, in its order, with the family the
// expression editor groups it in. A page that shows the face reads them here, so it keeps no list of its own: a
// feeling made in the editor shows on the chat page with no change to the page.
import EXPRESSIONS from './expressions.json';
import { expressionsOf } from './expression.js';

/** Every feeling the body has, neutral first, as expressions.json lists them. */
export const FEELINGS = expressionsOf(EXPRESSIONS).map((e) => e.name);

/** Each feeling's family (At rest, Bright, Warm...), as the expression editor groups them. */
export const FAMILY = Object.fromEntries(expressionsOf(EXPRESSIONS).map((e) => [e.name, e.family ?? '']));
