import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// A stand-in for the browser's EventSource: records every stream opened, and lets a test send
// messages, pings and errors into it.
class FakeSource {
	static readonly CLOSED = 2;
	static all: FakeSource[] = [];
	onmessage: ((e: { data: string }) => void) | null = null;
	onerror: (() => void) | null = null;
	readyState = 1;
	closed = false;
	private pings: (() => void)[] = [];
	constructor(public url: string) {
		FakeSource.all.push(this);
	}
	addEventListener(type: string, fn: () => void) {
		if (type === 'ping') this.pings.push(fn);
	}
	close() {
		this.closed = true;
		this.readyState = FakeSource.CLOSED;
	}
	send(data: unknown) {
		this.onmessage?.({ data: typeof data === 'string' ? data : JSON.stringify(data) });
	}
	ping() {
		for (const fn of this.pings) fn();
	}
	/** A drop the browser reconnects from by itself (a network error). */
	fail() {
		this.readyState = 0;
		this.onerror?.();
	}
	/** An error the browser does not retry (an HTTP error, e.g. a proxy's 502 while the backend is down). */
	giveUp() {
		this.readyState = FakeSource.CLOSED;
		this.onerror?.();
	}
}

const hello = { type: 'hello', live: { connected: true, since: null, last_event: null, error: null } };

// What the browser tells a page: another tab in front of it, or it in front again; left, and come back to with Back.
let hidden = false;
function setHidden(now: boolean) {
	hidden = now;
	document.dispatchEvent(new Event('visibilitychange'));
}
const leave = () => window.dispatchEvent(new Event('pagehide'));
const comeBack = () => window.dispatchEvent(new Event('pageshow'));

// live.ts keeps its one stream in module state: every test starts from a fresh copy. The copies before it still hear
// the page, so a test's listeners stop with it: a copy nobody listens to opens nothing.
let stops: (() => void)[] = [];
async function freshLive() {
	vi.resetModules();
	const live = await import('./live');
	const listen: typeof live.listen = (onNotice) => {
		const stop = live.listen(onNotice);
		stops.push(stop);
		return stop;
	};
	const onNotices: typeof live.onNotices = (...args) => {
		const stop = live.onNotices(...args);
		stops.push(stop);
		return stop;
	};
	return { listen, onNotices };
}

beforeEach(() => {
	FakeSource.all = [];
	vi.stubGlobal('EventSource', FakeSource);
	vi.useFakeTimers();
	hidden = false;
	vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
});
afterEach(() => {
	for (const stop of stops) stop();
	stops = [];
	vi.restoreAllMocks();
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('listen', () => {
	it('shares one stream between all listeners', async () => {
		const { listen } = await freshLive();
		const a = vi.fn();
		const b = vi.fn();
		listen(a);
		listen(b);
		expect(FakeSource.all).toHaveLength(1);
		FakeSource.all[0].send({ type: 'devices' });
		expect(a).toHaveBeenCalledWith({ type: 'devices' });
		expect(b).toHaveBeenCalledWith({ type: 'devices' });
	});

	it('closes the stream a moment after the last listener leaves', async () => {
		const { listen } = await freshLive();
		const stopA = listen(() => {});
		const stopB = listen(() => {});
		stopA();
		vi.advanceTimersByTime(5000);
		expect(FakeSource.all[0].closed).toBe(false); // B still listens
		stopB();
		vi.advanceTimersByTime(1000);
		expect(FakeSource.all[0].closed).toBe(false);
		vi.advanceTimersByTime(1500);
		expect(FakeSource.all[0].closed).toBe(true);
	});

	it('keeps the stream when a new listener comes before it closes (moving between pages)', async () => {
		const { listen } = await freshLive();
		const stop = listen(() => {});
		stop();
		vi.advanceTimersByTime(500);
		listen(() => {});
		vi.advanceTimersByTime(5000);
		expect(FakeSource.all).toHaveLength(1);
		expect(FakeSource.all[0].closed).toBe(false);
	});

	it('opens a new stream after the old one closed', async () => {
		const { listen } = await freshLive();
		listen(() => {})();
		vi.advanceTimersByTime(3000);
		listen(() => {});
		expect(FakeSource.all).toHaveLength(2);
	});

	it('does not pass on the first hello, but does after a drop', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		const es = FakeSource.all[0];
		es.send(hello);
		expect(heard).not.toHaveBeenCalled();
		es.fail(); // the backend restarted; EventSource reconnects by itself
		es.send(hello);
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('passes on a first hello that came after failed tries (the backend was down at first)', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		FakeSource.all[0].fail();
		FakeSource.all[0].send(hello);
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('opens a new stream when the browser gives one up, and passes on its first hello', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		const lost = FakeSource.all[0];
		lost.send(hello);
		lost.giveUp();
		vi.advanceTimersByTime(4999);
		expect(FakeSource.all).toHaveLength(1);
		vi.advanceTimersByTime(1);
		expect(FakeSource.all).toHaveLength(2);
		expect(lost.closed).toBe(true);
		FakeSource.all[1].send(hello); // the next backend: notices may have been missed, so pages reload
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('leaves reconnecting to the browser after a network error', async () => {
		const { listen } = await freshLive();
		listen(() => {});
		FakeSource.all[0].fail();
		vi.advanceTimersByTime(10_000);
		expect(FakeSource.all).toHaveLength(1);
	});

	it('replaces a stream that stays silent (dead without saying so), but not one that pings', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		const es = FakeSource.all[0];
		for (let i = 0; i < 5; i++) {
			vi.advanceTimersByTime(15_000);
			es.ping();
		}
		expect(FakeSource.all).toHaveLength(1);
		vi.advanceTimersByTime(45_000);
		expect(FakeSource.all).toHaveLength(2);
		expect(es.closed).toBe(true);
		FakeSource.all[1].send(hello);
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('opens nothing more once the last listener has left', async () => {
		const { listen } = await freshLive();
		const stop = listen(() => {});
		FakeSource.all[0].giveUp();
		stop();
		vi.advanceTimersByTime(60_000);
		expect(FakeSource.all).toHaveLength(1);
	});

	it('ignores malformed and unknown notices', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		FakeSource.all[0].send('not json');
		FakeSource.all[0].send({ type: 'something-new' });
		FakeSource.all[0].send(42);
		expect(heard).not.toHaveBeenCalled();
	});
});

describe('a hidden page', () => {
	it('lets go of its stream, and opens a new one when it shows again', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		listen(heard);
		FakeSource.all[0].send(hello);
		setHidden(true);
		expect(FakeSource.all[0].closed).toBe(true);
		vi.advanceTimersByTime(60_000); // no timer of the closed stream opens another meanwhile
		expect(FakeSource.all).toHaveLength(1);
		setHidden(false);
		expect(FakeSource.all).toHaveLength(2);
		FakeSource.all[1].send(hello); // notices may have been missed, so pages reload
		expect(heard).toHaveBeenCalledTimes(1);
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('lets go of its stream when it is left, and opens one new one when Back shows it', async () => {
		const { listen } = await freshLive();
		listen(() => {});
		leave();
		setHidden(true);
		expect(FakeSource.all[0].closed).toBe(true);
		setHidden(false);
		comeBack();
		expect(FakeSource.all).toHaveLength(2);
		expect(FakeSource.all[1].closed).toBe(false);
	});

	it('does so too in a browser that only says it was left', async () => {
		const { listen } = await freshLive();
		listen(() => {});
		leave();
		expect(FakeSource.all[0].closed).toBe(true);
		comeBack();
		expect(FakeSource.all).toHaveLength(2);
	});

	it('opens no stream until it shows (a link opened in a new tab behind)', async () => {
		const { listen } = await freshLive();
		const heard = vi.fn();
		setHidden(true);
		listen(heard);
		expect(FakeSource.all).toHaveLength(0);
		setHidden(false);
		expect(FakeSource.all).toHaveLength(1);
		FakeSource.all[0].send(hello); // it loaded a while ago
		expect(heard).toHaveBeenCalledWith(hello);
	});

	it('opens nothing when it shows and nobody listens', async () => {
		const { listen } = await freshLive();
		const stop = listen(() => {});
		setHidden(true);
		stop();
		setHidden(false);
		expect(FakeSource.all).toHaveLength(1);
	});

	it('keeps its one stream when a page is shown for the first time', async () => {
		const { listen } = await freshLive();
		listen(() => {});
		comeBack(); // every page gets a pageshow when it has loaded
		expect(FakeSource.all).toHaveLength(1);
		expect(FakeSource.all[0].closed).toBe(false);
	});
});

describe('onNotices', () => {
	it('runs once per burst of the chosen types', async () => {
		const { onNotices } = await freshLive();
		const run = vi.fn();
		onNotices(['devices', 'sync'], run, 250);
		const es = FakeSource.all[0];
		es.send({ type: 'devices' });
		es.send({ type: 'states' }); // not chosen
		es.send({ type: 'sync' });
		vi.advanceTimersByTime(249);
		expect(run).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(run).toHaveBeenCalledTimes(1);
	});

	it('ignores other types', async () => {
		const { onNotices } = await freshLive();
		const run = vi.fn();
		onNotices(['streams'], run);
		FakeSource.all[0].send({ type: 'states' });
		vi.advanceTimersByTime(1000);
		expect(run).not.toHaveBeenCalled();
	});

	it('runs when the stream comes back, whatever its types: one of them may have been missed', async () => {
		const { onNotices } = await freshLive();
		const run = vi.fn();
		onNotices(['streams'], run);
		FakeSource.all[0].send(hello); // the first: the page has just loaded
		vi.advanceTimersByTime(1000);
		expect(run).not.toHaveBeenCalled();
		setHidden(true);
		setHidden(false);
		FakeSource.all[1].send(hello);
		vi.advanceTimersByTime(1000);
		expect(run).toHaveBeenCalledTimes(1);
	});

	it('stopping also drops a run still waiting', async () => {
		const { onNotices } = await freshLive();
		const run = vi.fn();
		const stop = onNotices(['streams'], run);
		FakeSource.all[0].send({ type: 'streams' });
		stop();
		vi.advanceTimersByTime(1000);
		expect(run).not.toHaveBeenCalled();
	});
});
