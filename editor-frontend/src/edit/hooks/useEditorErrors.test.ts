import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EditorError } from "../managers/errorManager";
import { RECOVERABLE_AUTO_DISMISS_MS, useEditorErrors } from "./useEditorErrors";

function makeError(
	dedupeKey: string,
	severity: EditorError["severity"],
	title = dedupeKey,
): EditorError {
	return {
		dedupeKey,
		severity,
		title,
		description: `Detail for ${title}`,
	};
}

describe("useEditorErrors", () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("auto-dismisses recoverable errors after the timeout while keeping unrecoverable errors", () => {
		const { result } = renderHook(() => useEditorErrors());

		act(() => {
			result.current.push(makeError("save-failed", "unrecoverable"));
			result.current.push(makeError("overlap", "recoverable"));
		});

		expect(result.current.errors.map((e) => e.dedupeKey)).toEqual(["save-failed", "overlap"]);

		act(() => {
			vi.advanceTimersByTime(RECOVERABLE_AUTO_DISMISS_MS);
		});

		expect(result.current.errors.map((e) => e.dedupeKey)).toEqual(["save-failed"]);
	});

	it("deduplicates synchronous bursts by dedupeKey and refreshes recoverable timers", () => {
		const { result } = renderHook(() => useEditorErrors());

		act(() => {
			result.current.push(makeError("overlap", "recoverable", "First"));
			result.current.push(makeError("overlap", "recoverable", "Second"));
		});

		expect(result.current.errors).toHaveLength(1);
		expect(result.current.errors[0].title).toBe("Second");
		const originalId = result.current.errors[0].id;

		act(() => {
			vi.advanceTimersByTime(RECOVERABLE_AUTO_DISMISS_MS - 1_000);
			result.current.push(makeError("overlap", "recoverable", "Third"));
		});

		expect(result.current.errors).toHaveLength(1);
		expect(result.current.errors[0].id).toBe(originalId);

		act(() => {
			vi.advanceTimersByTime(2_000);
		});
		expect(result.current.errors).toHaveLength(1);

		act(() => {
			vi.advanceTimersByTime(RECOVERABLE_AUTO_DISMISS_MS);
		});
		expect(result.current.errors).toHaveLength(0);
	});

	it("caps recoverable errors at 3 by evicting the oldest without touching unrecoverable errors", () => {
		const { result } = renderHook(() => useEditorErrors());

		act(() => {
			result.current.push(makeError("save-failed", "unrecoverable"));
			result.current.push(makeError("r1", "recoverable"));
			result.current.push(makeError("r2", "recoverable"));
			result.current.push(makeError("r3", "recoverable"));
			result.current.push(makeError("r4", "recoverable"));
		});

		expect(result.current.errors.map((e) => e.dedupeKey)).toEqual([
			"save-failed",
			"r2",
			"r3",
			"r4",
		]);
	});

	it("supports manual dismiss and clears timers on unmount", () => {
		const { result, unmount } = renderHook(() => useEditorErrors());

		act(() => {
			result.current.push(makeError("save-failed", "unrecoverable"));
			result.current.push(makeError("r1", "recoverable"));
		});

		const saveId = result.current.errors[0].id;
		act(() => {
			result.current.dismiss(saveId);
		});
		expect(result.current.errors.map((e) => e.dedupeKey)).toEqual(["r1"]);

		unmount();
		expect(vi.getTimerCount()).toBe(0);
	});
});
