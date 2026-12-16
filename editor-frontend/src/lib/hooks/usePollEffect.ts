import { useEffect, useEffectEvent } from "react";
import { useLatestRequest } from "./useLatestRequest";

export function usePollEffect(
	poll: (signal: AbortSignal) => Promise<unknown>,
	{ enabled, intervalMs }: { enabled: boolean; intervalMs: number },
) {
	const runPoll = useEffectEvent(poll);
	const request = useLatestRequest();

	useEffect(() => {
		if (!enabled) return;

		let active = true;
		let timeoutId: ReturnType<typeof setTimeout> | null = null;

		const schedule = () => {
			timeoutId = setTimeout(() => {
				timeoutId = null;
				void tick();
			}, intervalMs);
		};

		const tick = async () => {
			try {
				await request.run((signal) => runPoll(signal));
			} catch (error) {
				if (active) throw error;
			} finally {
				if (active) {
					schedule();
				}
			}
		};

		schedule();

		return () => {
			active = false;
			request.abort();
			if (timeoutId !== null) clearTimeout(timeoutId);
		};
	}, [enabled, intervalMs, request]);
}
