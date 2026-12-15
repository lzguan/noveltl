import { act, renderHook } from "@testing-library/react";
import { vi } from "vitest";
import { usePollEffect } from "./usePollEffect";

function deferred<T>() {
	let resolve!: (value: T) => void;
	let reject!: (reason?: unknown) => void;
	const promise = new Promise<T>((res, rej) => {
		resolve = res;
		reject = rej;
	});
	return { promise, resolve, reject };
}

beforeEach(() => {
	vi.useFakeTimers();
});

afterEach(() => {
	vi.useRealTimers();
});

describe("usePollEffect", () => {
	it("waits intervalMs before polling and schedules sequentially after each tick settles", async () => {
		const first = deferred<void>();
		const second = deferred<void>();
		let calls = 0;
		const poll = vi.fn(() => {
			calls += 1;
			return calls === 1 ? first.promise : second.promise;
		});

		renderHook(() => usePollEffect(poll, { enabled: true, intervalMs: 1000 }));

		expect(poll).not.toHaveBeenCalled();

		await act(async () => {
			await vi.advanceTimersByTimeAsync(999);
		});
		expect(poll).not.toHaveBeenCalled();

		await act(async () => {
			await vi.advanceTimersByTimeAsync(1);
		});
		expect(poll).toHaveBeenCalledTimes(1);

		// Does not overlap while the first tick is still in flight.
		await act(async () => {
			await vi.advanceTimersByTimeAsync(5000);
		});
		expect(poll).toHaveBeenCalledTimes(1);

		// Schedules the next tick intervalMs after the previous tick settles.
		await act(async () => {
			first.resolve();
			await first.promise;
		});
		await act(async () => {
			await vi.advanceTimersByTimeAsync(999);
		});
		expect(poll).toHaveBeenCalledTimes(1);

		await act(async () => {
			await vi.advanceTimersByTimeAsync(1);
		});
		expect(poll).toHaveBeenCalledTimes(2);
	});

	it("aborts an in-flight tick and stops scheduling when disabled or unmounted", async () => {
		const signals: AbortSignal[] = [];
		const poll = vi.fn(
			(signal: AbortSignal) =>
				new Promise<void>((_, reject) => {
					signals.push(signal);
					signal.addEventListener("abort", () =>
						reject(new DOMException("Aborted", "AbortError")),
					);
				}),
		);

		const { rerender, unmount } = renderHook(
			({ enabled }) => usePollEffect(poll, { enabled, intervalMs: 1000 }),
			{ initialProps: { enabled: true } },
		);

		await act(async () => {
			await vi.advanceTimersByTimeAsync(1000);
		});
		expect(signals).toHaveLength(1);
		expect(signals[0].aborted).toBe(false);

		rerender({ enabled: false });
		expect(signals[0].aborted).toBe(true);

		await act(async () => {
			await vi.advanceTimersByTimeAsync(5000);
		});
		expect(poll).toHaveBeenCalledTimes(1);

		rerender({ enabled: true });
		await act(async () => {
			await vi.advanceTimersByTimeAsync(1000);
		});
		expect(signals).toHaveLength(2);
		expect(signals[1].aborted).toBe(false);

		unmount();
		expect(signals[1].aborted).toBe(true);
	});

	it("reads the latest poll callback without resetting the timer on re-render", async () => {
		const seen: number[] = [];

		const { rerender } = renderHook(
			({ value }) =>
				usePollEffect(
					async () => {
						seen.push(value);
					},
					{ enabled: true, intervalMs: 1000 },
				),
			{ initialProps: { value: 1 } },
		);

		await act(async () => {
			await vi.advanceTimersByTimeAsync(600);
		});
		rerender({ value: 2 });

		await act(async () => {
			await vi.advanceTimersByTimeAsync(400);
		});
		expect(seen).toEqual([2]);
	});
});
