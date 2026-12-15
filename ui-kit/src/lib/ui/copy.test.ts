// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toClipboard } from './copy';

/** What the older way copied: the text selected in the field when the page said "copy". */
let copied: string[];
let allowed: boolean;

function clipboard(writeText: ((text: string) => Promise<void>) | null) {
	Object.defineProperty(navigator, 'clipboard', { value: writeText ? { writeText } : undefined, configurable: true });
}

beforeEach(() => {
	copied = [];
	allowed = true;
	document.execCommand = vi.fn((command: string) => {
		const field = document.activeElement;
		if (command === 'copy' && field instanceof HTMLTextAreaElement) copied.push(field.value);
		return allowed;
	});
});
afterEach(() => {
	document.body.innerHTML = '';
});

describe('toClipboard', () => {
	it('uses the clipboard where the page has one', async () => {
		const writeText = vi.fn(() => Promise.resolve());
		clipboard(writeText);
		await toClipboard('the message');
		expect(writeText).toHaveBeenCalledWith('the message');
		expect(copied).toEqual([]);
	});

	it('copies from a field on a plain http page, which has no clipboard, and leaves nothing behind', async () => {
		clipboard(null);
		const button = document.body.appendChild(document.createElement('button'));
		button.focus();
		await toClipboard('line one\nline two');
		expect(copied).toEqual(['line one\nline two']);
		expect(document.querySelector('textarea')).toBeNull();
		expect(document.activeElement).toBe(button);
	});

	it('copies from a field when the clipboard refuses', async () => {
		clipboard(() => Promise.reject(new Error('denied')));
		await toClipboard('the key');
		expect(copied).toEqual(['the key']);
	});

	it('puts the field inside the open dialog the button is in', async () => {
		clipboard(null);
		const dialog = document.body.appendChild(document.createElement('div'));
		dialog.setAttribute('role', 'dialog');
		const button = dialog.appendChild(document.createElement('button'));
		button.focus();
		let inDialog = false;
		document.execCommand = vi.fn(() => {
			inDialog = dialog.contains(document.activeElement);
			return true;
		});
		await toClipboard('an id');
		expect(inDialog).toBe(true);
	});

	it('rejects when the browser allows neither way', async () => {
		clipboard(null);
		allowed = false;
		await expect(toClipboard('x')).rejects.toThrow("The browser didn't allow the copy.");
	});
});
