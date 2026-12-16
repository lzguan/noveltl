import { useCallback, useEffect, useRef } from "react";
import type { EditorError } from "../managers/errorManager";
import { copy, useSyncState } from "../utils/useSyncState";

export type EditorErrorEntry = EditorError & {
	id: string;
};

const MAX_RECOVERABLE_ERRORS = 3;
export const RECOVERABLE_AUTO_DISMISS_MS = 6_000;

export function useEditorErrors() {
	const [errors, errorsRef, commitErrors] = useSyncState<EditorErrorEntry[]>([], copy);
	const nextIdRef = useRef(0);
	const timersRef = useRef(new Map<string, ReturnType<typeof setTimeout>>());

	const clearTimer = useCallback((id: string) => {
		const timer = timersRef.current.get(id);
		if (timer !== undefined) {
			clearTimeout(timer);
			timersRef.current.delete(id);
		}
	}, []);

	const dismiss = useCallback(
		(id: string) => {
			clearTimer(id);
			const idx = errorsRef.current.findIndex((entry) => entry.id === id);
			if (idx === -1) return;
			errorsRef.current.splice(idx, 1);
			commitErrors();
		},
		[clearTimer, errorsRef, commitErrors],
	);

	const scheduleAutoDismiss = useCallback(
		(id: string) => {
			clearTimer(id);
			const timer = setTimeout(() => {
				dismiss(id);
			}, RECOVERABLE_AUTO_DISMISS_MS);
			timersRef.current.set(id, timer);
		},
		[clearTimer, dismiss],
	);

	const push = useCallback(
		(error: EditorError) => {
			const existingIdx = errorsRef.current.findIndex(
				(entry) => entry.dedupeKey === error.dedupeKey,
			);
			if (existingIdx !== -1) {
				const existing = errorsRef.current[existingIdx];
				errorsRef.current[existingIdx] = { ...error, id: existing.id };
				if (error.severity === "recoverable") {
					scheduleAutoDismiss(existing.id);
				} else {
					clearTimer(existing.id);
				}
				commitErrors();
				return;
			}

			const id = `editor-error-${++nextIdRef.current}`;
			errorsRef.current.push({ ...error, id });

			if (error.severity === "recoverable") {
				let recoverableCount = errorsRef.current.filter(
					(entry) => entry.severity === "recoverable",
				).length;
				while (recoverableCount > MAX_RECOVERABLE_ERRORS) {
					const oldestIdx = errorsRef.current.findIndex(
						(entry) => entry.severity === "recoverable",
					);
					if (oldestIdx === -1) break;
					clearTimer(errorsRef.current[oldestIdx].id);
					errorsRef.current.splice(oldestIdx, 1);
					recoverableCount -= 1;
				}
				scheduleAutoDismiss(id);
			}

			commitErrors();
		},
		[clearTimer, commitErrors, errorsRef, scheduleAutoDismiss],
	);

	useEffect(() => {
		const timers = timersRef.current;
		return () => {
			for (const timer of timers.values()) {
				clearTimeout(timer);
			}
			timers.clear();
		};
	}, []);

	return {
		errors,
		push,
		dismiss,
	};
}
