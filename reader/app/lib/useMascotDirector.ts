import { useEffect, useRef, useState } from "react";
import type { FeedbackEmoji } from "./feedbackAnchor";
import type { MascotBaseState, MascotConfig, MascotDirectorContext, MascotFrame } from "./mascot";

class MascotAbortError extends Error {
	constructor() {
		super("Mascot animation aborted");
	}
}

function waitWithSignal(ms: number, signal: AbortSignal): Promise<void> {
	if (signal.aborted) {
		return Promise.reject(new MascotAbortError());
	}
	return new Promise((resolve, reject) => {
		const timer = setTimeout(() => {
			signal.removeEventListener("abort", onAbort);
			resolve();
		}, ms);
		function onAbort() {
			clearTimeout(timer);
			reject(new MascotAbortError());
		}
		signal.addEventListener("abort", onAbort, { once: true });
	});
}

function baseFrameFor(mascot: MascotConfig | null, state: MascotBaseState): MascotFrame | null {
	if (!mascot) return null;
	return state === "clicked" ? mascot.clickedFrame : mascot.idleFrame;
}

export function useMascotDirector(
	mascot: MascotConfig | null,
	initialState: MascotBaseState = "idle",
) {
	const [frame, setFrame] = useState<MascotFrame | null>(() =>
		baseFrameFor(mascot, initialState),
	);
	const [busy, setBusy] = useState(false);

	const abortRef = useRef<AbortController | null>(null);
	const busyRef = useRef(false);
	const seqRef = useRef(0);
	const historyRef = useRef<FeedbackEmoji[]>([]);

	useEffect(() => {
		return () => {
			abortRef.current?.abort();
		};
	}, []);

	function abortCurrent() {
		abortRef.current?.abort();
		abortRef.current = null;
		busyRef.current = false;
		setBusy(false);
	}

	function nextFrame(next: Omit<MascotFrame, "seq">): MascotFrame {
		seqRef.current += 1;
		return { ...next, seq: seqRef.current };
	}

	function runSequence(
		activeMascot: MascotConfig,
		defaultEndState: MascotBaseState,
		pastEmojis: readonly FeedbackEmoji[],
		script: (ctx: MascotDirectorContext) => Promise<void>,
	) {
		abortRef.current?.abort();
		const controller = new AbortController();
		abortRef.current = controller;
		busyRef.current = true;
		setBusy(true);

		let endState: MascotBaseState = defaultEndState;

		const ctx: MascotDirectorContext = {
			pastEmojis,
			signal: controller.signal,
			async show(next, durationMs) {
				if (controller.signal.aborted) {
					throw new MascotAbortError();
				}
				setFrame(nextFrame(next));
				if (durationMs !== undefined && durationMs > 0) {
					await waitWithSignal(durationMs, controller.signal);
				}
			},
			sleep(ms) {
				return waitWithSignal(ms, controller.signal);
			},
			setEndState(state) {
				endState = state;
			},
		};

		void script(ctx)
			.then(() => {
				if (controller.signal.aborted) return;
				const settled = baseFrameFor(activeMascot, endState);
				if (settled) {
					setFrame(nextFrame(settled));
				}
			})
			.catch((error: unknown) => {
				if (error instanceof MascotAbortError) return;
				throw error;
			})
			.finally(() => {
				if (abortRef.current !== controller) return;
				abortRef.current = null;
				busyRef.current = false;
				setBusy(false);
			});
	}

	function open() {
		if (!mascot) return;
		if (mascot.onOpen) {
			runSequence(mascot, "clicked", [...historyRef.current], mascot.onOpen);
			return;
		}
		abortCurrent();
		setFrame(nextFrame(mascot.clickedFrame));
	}

	function close() {
		abortCurrent();
		if (!mascot) return;
		setFrame(nextFrame(mascot.idleFrame));
	}

	function triggerEmoji(emoji: FeedbackEmoji): boolean {
		if (busyRef.current) return false;
		const pastEmojis = [...historyRef.current];
		historyRef.current = [...pastEmojis, emoji];
		if (mascot) {
			runSequence(mascot, "clicked", pastEmojis, (ctx) => mascot.onEmoji(ctx, emoji));
		}
		return true;
	}

	function triggerNoteSent() {
		if (!mascot?.onNoteSent) return;
		runSequence(mascot, "clicked", [...historyRef.current], mascot.onNoteSent);
	}

	return {
		frame,
		busy,
		open,
		close,
		triggerEmoji,
		triggerNoteSent,
	};
}
