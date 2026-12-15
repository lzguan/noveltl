import { useCallback, useEffect, useState } from "react";
import { requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { usePollEffect } from "@/lib/hooks/usePollEffect";
import { useRightPanelTabActive } from "../rightPanelTabActive";

const POLL_INTERVAL_MS = 5000;

/** Poll sequentially; abort stale pages and retain the last snapshot on refresh errors. */
export function useTranslationRead<T>(load: (signal: AbortSignal) => Promise<T>, invalidation = 0) {
	const [data, setData] = useState<T>();
	const [error, setError] = useState<string>();
	const [refreshing, setRefreshing] = useState(true);
	const request = useLatestRequest();
	const active = useRightPanelTabActive();

	const read = useCallback(
		() =>
			request.run(async (signal, isLatest) => {
				setRefreshing(true);
				try {
					const next = await load(signal);
					if (!signal.aborted) {
						setData(next);
						setError(undefined);
					}
				} catch (error: unknown) {
					if (!signal.aborted) setError(requestErrorMessage(error));
				} finally {
					if (isLatest()) {
						setRefreshing(false);
					}
				}
			}),
		[load, request],
	);

	useEffect(() => {
		if (!active) return;
		void read();
		return request.abort;
	}, [active, invalidation, read, request]);

	usePollEffect(read, { enabled: active && !refreshing, intervalMs: POLL_INTERVAL_MS });

	const refresh = useCallback(() => {
		void read();
	}, [read]);

	return { data, error, refreshing, refresh };
}
