import { useEffect, useEffectEvent, useRef } from "react";

export function useLoadEffect<T>(load: () => Promise<T>) {
	const completedRef = useRef(false);
	const runLoad = useEffectEvent(load);

	useEffect(() => {
		if (completedRef.current) return;
		let cancelled = false;
		async function run() {
			try {
				await runLoad();
				if (!cancelled) {
					completedRef.current = true;
				}
			} catch (error) {
				if (!cancelled) throw error;
			}
		}
		void run();
		return () => {
			cancelled = true;
		};
	}, []);
}
