import { useCallback, useEffect, useMemo, useState } from "react";
import { Effect } from "effect";
import type { NovelGetters, TriggerEvent } from "../controller/types/controllerTypes";
import type { CCProvId, CProvId } from "../controller/types/idTypes";

export type ChapterSaveStatus = "saved" | "saving" | "error";

export function useSaveStatus() {
	const [statusByChapterId, setStatusByChapterId] = useState<
		ReadonlyMap<CProvId, ChapterSaveStatus>
	>(() => new Map());

	const setChapterStatus = useCallback((chapterId: CProvId, status: ChapterSaveStatus) => {
		setStatusByChapterId((prev) => {
			if (prev.get(chapterId) === status) return prev;
			const next = new Map(prev);
			next.set(chapterId, status);
			return next;
		});
	}, []);

	const removeChapter = useCallback((chapterId: CProvId) => {
		setStatusByChapterId((prev) => {
			if (!prev.has(chapterId)) return prev;
			const next = new Map(prev);
			next.delete(chapterId);
			return next;
		});
	}, []);

	const hasUnsavedChanges = useMemo(() => {
		for (const status of statusByChapterId.values()) {
			if (status === "saving" || status === "error") return true;
		}
		return false;
	}, [statusByChapterId]);

	useEffect(() => {
		if (!hasUnsavedChanges) return;
		const handleBeforeUnload = (event: BeforeUnloadEvent) => {
			event.preventDefault();
		};
		window.addEventListener("beforeunload", handleBeforeUnload);
		return () => window.removeEventListener("beforeunload", handleBeforeUnload);
	}, [hasUnsavedChanges]);

	return {
		statusByChapterId,
		setChapterStatus,
		removeChapter,
	};
}

export function createSaveStatusSubscriber({
	setChapterStatus,
	removeChapter,
}: Pick<ReturnType<typeof useSaveStatus>, "setChapterStatus" | "removeChapter">) {
	const contentIdToChapterId = new Map<CCProvId, CProvId>();
	const failedChapters = new Set<CProvId>();

	function trackChapterContentId(
		getters: NovelGetters,
		chapterId: CProvId,
	): Effect.Effect<boolean | null> {
		return Effect.gen(function* () {
			const slot = yield* getters
				.chapterGetterSlot(chapterId)
				.pipe(Effect.catch(() => Effect.succeed(null)));
			if (!slot || slot.status !== "ready") return null;
			const contentId = yield* slot.data.chapterGetters.chapterContentId();
			contentIdToChapterId.set(contentId, chapterId);
			return slot.data.chapterGetters.isTextSynced();
		});
	}

	return function handleControllerEvent(
		getters: NovelGetters,
		event: TriggerEvent,
	): Effect.Effect<void> {
		return Effect.gen(function* () {
			switch (event.eventType) {
				case "chapterOpened": {
					const synced = yield* trackChapterContentId(getters, event.chapterId);
					if (synced === null) break;
					if (synced) {
						failedChapters.delete(event.chapterId);
						setChapterStatus(event.chapterId, "saved");
					} else {
						setChapterStatus(
							event.chapterId,
							failedChapters.has(event.chapterId) ? "error" : "saving",
						);
					}
					break;
				}
				case "textChanged": {
					yield* trackChapterContentId(getters, event.chapterId);
					failedChapters.delete(event.chapterId);
					setChapterStatus(event.chapterId, "saving");
					break;
				}
				case "textSynced": {
					yield* trackChapterContentId(getters, event.chapterId);
					failedChapters.delete(event.chapterId);
					setChapterStatus(event.chapterId, "saved");
					break;
				}
				case "chapterClosed": {
					failedChapters.delete(event.chapterId);
					removeChapter(event.chapterId);
					for (const [contentId, trackedChapterId] of contentIdToChapterId.entries()) {
						if (trackedChapterId === event.chapterId) {
							contentIdToChapterId.delete(contentId);
						}
					}
					break;
				}
				case "errorOccured": {
					if (event.from !== "requestManager") break;
					for (const item of event.data) {
						if (item.request.variant !== "textOp") continue;
						const reservedContents = item.request.reservationRequest
							.reserveList()
							.chapterContent.map((reservation) => reservation.id);
						let matched = false;
						for (const contentId of reservedContents) {
							const chapterId = contentIdToChapterId.get(contentId);
							if (chapterId !== undefined) {
								failedChapters.add(chapterId);
								setChapterStatus(chapterId, "error");
								matched = true;
							}
						}
						if (!matched) {
							const chapterIds = yield* getters.chapterIds();
							for (const chapterId of chapterIds) {
								const synced = yield* trackChapterContentId(getters, chapterId);
								if (synced === false) {
									failedChapters.add(chapterId);
									setChapterStatus(chapterId, "error");
								}
							}
						}
					}
					break;
				}
			}
		});
	};
}
