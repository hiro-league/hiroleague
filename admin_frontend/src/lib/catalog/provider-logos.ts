// The AI providers' logos, by provider id. Where each comes from and its licence: provider-logos/README.md.
import anthropic from './provider-logos/anthropic.svg';
import claudeCode from './provider-logos/claude_code.svg';
import cloudflare from './provider-logos/cloudflare.svg';
import codex from './provider-logos/codex.svg';
import cohere from './provider-logos/cohere.svg';
import deepseek from './provider-logos/deepseek.svg';
import google from './provider-logos/google.svg';
import jan from './provider-logos/jan.webp';
import lmStudio from './provider-logos/lm_studio.svg';
import ollama from './provider-logos/ollama.svg';
import openai from './provider-logos/openai.svg';
import openrouter from './provider-logos/openrouter.svg';
import voyage from './provider-logos/voyage.svg';

/** `mono`: a logo of one colour, drawn in the text's colour so it shows in light and in dark. */
export type ProviderLogo = { src: string; mono?: boolean };

const LOGOS = new Map<string, ProviderLogo>([
  ['anthropic', { src: anthropic, mono: true }],
  ['claude_code', { src: claudeCode }],
  ['cloudflare', { src: cloudflare }],
  ['codex', { src: codex }],
  ['cohere', { src: cohere }],
  ['deepseek', { src: deepseek }],
  ['google', { src: google }],
  ['jan', { src: jan }],
  ['lm_studio', { src: lmStudio, mono: true }],
  ['ollama', { src: ollama, mono: true }],
  ['openai', { src: openai, mono: true }],
  ['openrouter', { src: openrouter }],
  ['voyage', { src: voyage, mono: true }]
]);

/** A provider's logo, or null when it has none (the built-in local models, a provider added since). */
export const providerLogo = (id: string): ProviderLogo | null => LOGOS.get(id) ?? null;
