// Copying text to the clipboard, from any page. A browser gives a page `navigator.clipboard` only on https or on
// 127.0.0.1, and an app at its LAN name (http://code.hiro.local) is neither, so there the text is copied the older
// way: selected in a field nobody sees, then copied as the person's own Ctrl+C would.

/** Copies `text` to the clipboard. Rejects, with words for the person, when the browser allowed neither way. */
export async function toClipboard(text: string): Promise<void> {
	// `clipboard` is typed as always there; on a plain http page it is undefined
	const clipboard = navigator.clipboard as Clipboard | undefined;
	if (clipboard) {
		try {
			await clipboard.writeText(text);
			return;
		} catch {
			// refused (no permission, the page isn't focused): the older way may still be allowed
		}
	}
	if (!copyFromField(text)) throw new Error("The browser didn't allow the copy.");
}

function copyFromField(text: string): boolean {
	const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
	const field = document.createElement('textarea');
	field.value = text;
	field.readOnly = true; // no keyboard on a phone
	field.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;opacity:0;';
	// Inside an open dialog the field goes in the dialog: the rest of the page takes no focus while it is open,
	// and a field that can't take focus copies nothing.
	(before?.closest('[role="dialog"]') ?? document.body).appendChild(field);
	field.focus({ preventScroll: true });
	field.select();
	try {
		// eslint-disable-next-line @typescript-eslint/no-deprecated -- the one way to copy on a plain http page
		return document.execCommand('copy');
	} catch {
		return false;
	} finally {
		field.remove();
		before?.focus();
	}
}
