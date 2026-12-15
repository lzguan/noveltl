import { act, renderHook } from "@testing-library/react";
import { useLatestRequest, useLatestRequestMap } from "./useLatestRequest";

function deferred<T>() {
	let resolve!: (value: T) => void;
	const promise = new Promise<T>((res) => {
		resolve = res;
	});
	return { promise, resolve };
}

describe("useLatestRequest", () => {
	it("aborts the previous request when a new one starts and tracks isLatest", async () => {
		const { result } = renderHook(() => useLatestRequest());
		const first = deferred<void>();
		const second = deferred<void>();
		const signals: AbortSignal[] = [];
		const latestFlags: boolean[] = [];

		let p1!: Promise<void>;
		let p2!: Promise<void>;
		act(() => {
			p1 = result.current.run(async (signal, isLatest) => {
				signals.push(signal);
				await first.promise;
				latestFlags.push(isLatest());
			});
			p2 = result.current.run(async (signal, isLatest) => {
				signals.push(signal);
				await second.promise;
				latestFlags.push(isLatest());
			});
		});

		expect(signals[0].aborted).toBe(true);
		expect(signals[1].aborted).toBe(false);

		first.resolve();
		second.resolve();
		await Promise.all([p1, p2]);
		expect(latestFlags).toEqual([false, true]);
	});

	it("aborts an in-flight request on explicit abort or unmount", () => {
		const { result, unmount } = renderHook(() => useLatestRequest());
		const signals: AbortSignal[] = [];

		act(() => {
			void result.current.run(async (signal) => {
				signals.push(signal);
				await new Promise(() => {});
			});
		});
		expect(signals[0].aborted).toBe(false);
		act(() => result.current.abort());
		expect(signals[0].aborted).toBe(true);

		act(() => {
			void result.current.run(async (signal) => {
				signals.push(signal);
				await new Promise(() => {});
			});
		});
		expect(signals[1].aborted).toBe(false);
		unmount();
		expect(signals[1].aborted).toBe(true);
	});
});

describe("useLatestRequestMap", () => {
	it("aborts per key independently and aborts all on unmount", async () => {
		const { result, unmount } = renderHook(() => useLatestRequestMap<string>());
		const firstA = deferred<void>();
		const secondA = deferred<void>();
		const signals: Record<string, AbortSignal> = {};
		const latestFlags: boolean[] = [];

		let p1!: Promise<void>;
		let p2!: Promise<void>;
		act(() => {
			p1 = result.current.run("a", async (signal, isLatest) => {
				signals.a1 = signal;
				await firstA.promise;
				latestFlags.push(isLatest());
			});
			void result.current.run("b", async (signal) => {
				signals.b1 = signal;
				await new Promise(() => {});
			});
			p2 = result.current.run("a", async (signal, isLatest) => {
				signals.a2 = signal;
				await secondA.promise;
				latestFlags.push(isLatest());
			});
		});

		expect(signals.a1.aborted).toBe(true);
		expect(signals.b1.aborted).toBe(false);
		expect(signals.a2.aborted).toBe(false);

		firstA.resolve();
		secondA.resolve();
		await Promise.all([p1, p2]);
		expect(latestFlags).toEqual([false, true]);

		unmount();
		expect(signals.b1.aborted).toBe(true);
	});
});
