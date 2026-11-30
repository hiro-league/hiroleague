// What a failed first chat turn means to the person, from the error code its run record keeps (the core's
// `_error_slug`: the provider's error class in small letters, e.g. `anthropicauthentication`, `ratelimit`). Pure,
// tested next to it.

export interface TurnFailure {
  words: string;
  /** The provider refused the key: the AI providers screen is where to fix it. */
  keyRefused: boolean;
}

export function turnFailure(code: string): TurnFailure {
  const c = code.toLowerCase();
  if (c.includes('authentication') || c.includes('permissiondenied') || c.includes('unauthorized')) {
    return { words: "Hiro couldn't answer: the AI provider refused the key. Go back and add the right one.", keyRefused: true };
  }
  if (c.includes('ratelimit') || c.includes('quota') || c.includes('insufficient')) {
    return { words: "Hiro couldn't answer: the key is over its limit or has no credit left. Check your provider's account.", keyRefused: true };
  }
  if (c.includes('notfound')) {
    return { words: "Hiro couldn't answer: the provider doesn't offer that model to this key. Go back and pick another.", keyRefused: false };
  }
  if (c.includes('timeout') || c.includes('connection')) {
    return { words: "Hiro couldn't answer: the AI provider couldn't be reached. Check this computer's internet, then try again.", keyRefused: false };
  }
  return { words: "Hiro couldn't answer this time. Try again, or open the Chats page.", keyRefused: false };
}
