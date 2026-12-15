import { useCallback, useEffect, useMemo, useRef } from "react";

export function useLatestRequest() {
	const activeRef = useRef<AbortController | null>(null);

	const abort = useCallback(() => {
		activeRef.current?.abort();
	}, []);

	useEffect(() => abort, [abort]);

	const run = useCallback(
		async <T>(fn: (signal: AbortSignal, isLatest: () => boolean) => Promise<T>): Promise<T> => {
			activeRef.current?.abort();
			const controller = new AbortController();
			activeRef.current = controller;
			const isLatest = () => activeRef.current === controller;
			try {
				return await fn(controller.signal, isLatest);
			} finally {
				if (activeRef.current === controller) {
					activeRef.current = null;
				}
			}
		},
		[],
	);

	return useMemo(() => ({ run, abort }), [run, abort]);
}

export function useLatestRequestMap<K = string>() {
	const activeRef = useRef(new Map<K, AbortController>());

	const abort = useCallback((key: K) => {
		activeRef.current.get(key)?.abort();
	}, []);

	const abortAll = useCallback(() => {
		for (const controller of activeRef.current.values()) controller.abort();
	}, []);

	useEffect(() => abortAll, [abortAll]);

	const run = useCallback(
		async <T>(
			key: K,
			fn: (signal: AbortSignal, isLatest: () => boolean) => Promise<T>,
		): Promise<T> => {
			activeRef.current.get(key)?.abort();
			const controller = new AbortController();
			activeRef.current.set(key, controller);
			const isLatest = () => activeRef.current.get(key) === controller;
			try {
				return await fn(controller.signal, isLatest);
			} finally {
				if (activeRef.current.get(key) === controller) {
					activeRef.current.delete(key);
				}
			}
		},
		[],
	);

	return useMemo(() => ({ run, abort, abortAll }), [run, abort, abortAll]);
}
