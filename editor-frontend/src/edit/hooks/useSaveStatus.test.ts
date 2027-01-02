import { act, renderHook } from "@testing-library/react";
import { Effect } from "effect";
import { describe, expect, it } from "vitest";
import type {
	ChapterGetters,
	NovelGetters,
	TriggerEvent,
} from "../controller/types/controllerTypes";
import { ConnectionException } from "../controller/types/errors";
import { IdempotentCallable, Prov } from "../controller/types/helperTypes";
import { CCProvId, CProvId } from "../controller/types/idTypes";
import {
	generateRequestKey,
	type KeyedRequestEvent,
	type ReserveList,
} from "../controller/types/requestTypes";
import { createSaveStatusSubscriber, useSaveStatus } from "./useSaveStatus";

const CHAPTER_A = CProvId("chapter-a");
const CHAPTER_B = CProvId("chapter-b");
const CC_A = CCProvId("cc-a");
const CC_B = CCProvId("cc-b");

function makeTextOpRequest(chapterContentId: CCProvId): KeyedRequestEvent {
	const reserveList: ReserveList = {
		chapter: [],
		chapterContent: [
			{ id: chapterContentId, kind: "chapterContent", desiredState: "updating" },
		],
		label: [],
		labelData: [],
		labelGroup: [],
	};
	return {
		cached: true,
		variant: "textOp",
		active: true,
		retries: 0,
		requestKey: generateRequestKey(),
		reservationRequest: {
			reserveList: IdempotentCallable(() => reserveList),
			skip: () => false,
			wait: () => Effect.succeed(false),
		},
		onFailure: () => Effect.succeed(void 0),
		onFatalError: () => Effect.succeed(void 0),
		preSend: () => Effect.succeed(void 0),
		send: () => Effect.succeed(void 0),
		postSend: () => Effect.succeed(void 0),
	};
}

describe("useSaveStatus", () => {
	it("tracks saved, saving, and per-chapter error states across open chapters", () => {
		const contentByChapter = new Map<CProvId, { contentId: CCProvId; synced: boolean }>([
			[CHAPTER_A, { contentId: CC_A, synced: true }],
			[CHAPTER_B, { contentId: CC_B, synced: true }],
		]);

		const unusedGetter = () => Effect.die("unused getter");
		const getters: NovelGetters = {
			novel: unusedGetter,
			role: unusedGetter,
			labelGroupIds: unusedGetter,
			chapterIds: () => Effect.succeed([CHAPTER_A, CHAPTER_B]),
			chapterIdFromServerId: unusedGetter,
			chapterServerId: unusedGetter,
			chapterContentServerId: unusedGetter,
			chapterContentIdFromServerId: unusedGetter,
			labelIdFromServerId: unusedGetter,
			labelGroupIdFromServerId: unusedGetter,
			labelGroupServerId: unusedGetter,
			labelGroupSlot: unusedGetter,
			chapterGetterSlot: (chapterId) => {
				const entry = contentByChapter.get(chapterId);
				if (!entry) return Effect.die("missing");
				const chapterGetters: ChapterGetters = {
					text: () => Effect.succeed(""),
					chapterContentId: () => Effect.succeed(entry.contentId),
					labelDataSlot: unusedGetter,
					isDestroyed: () => false,
					isTextSynced: () => entry.synced,
				};
				return Effect.succeed({
					status: "ready",
					inFlight: 0,
					data: { chapterGetters },
					meta: {
						chapter: Prov({
							chapterId,
							chapterNum: 1,
							chapterTitle: "Ch 1",
							novelId: "novel-1",
						}),
					},
				});
			},
		};

		const { result } = renderHook(() => useSaveStatus());
		const handleEvent = createSaveStatusSubscriber(result.current);
		const send = (event: TriggerEvent) => {
			act(() => {
				Effect.runSync(handleEvent(getters, event));
			});
		};

		send({
			eventType: "chapterOpened",
			chapterId: CHAPTER_A,
			flags: { forEditor: true },
		});
		send({
			eventType: "chapterOpened",
			chapterId: CHAPTER_B,
			flags: { forEditor: true },
		});
		expect(result.current.statusByChapterId.get(CHAPTER_A)).toBe("saved");
		expect(result.current.statusByChapterId.get(CHAPTER_B)).toBe("saved");

		contentByChapter.set(CHAPTER_A, { contentId: CC_A, synced: false });
		send({
			eventType: "textChanged",
			chapterId: CHAPTER_A,
			op: { op: "insert", start: 0, text: "hi" },
		});
		expect(result.current.statusByChapterId.get(CHAPTER_A)).toBe("saving");

		send({
			eventType: "errorOccured",
			from: "requestManager",
			data: [
				{
					request: makeTextOpRequest(CC_A),
					error: new ConnectionException({ orig: new Error("offline") }),
				},
			],
		});
		expect(result.current.statusByChapterId.get(CHAPTER_A)).toBe("error");
		expect(result.current.statusByChapterId.get(CHAPTER_B)).toBe("saved");

		// Re-opening a chapter with an unresolved save error keeps its error status.
		send({
			eventType: "chapterOpened",
			chapterId: CHAPTER_A,
			flags: { forEditor: true },
		});
		expect(result.current.statusByChapterId.get(CHAPTER_A)).toBe("error");

		// A subsequent textSynced clears the error back to saved.
		contentByChapter.set(CHAPTER_A, { contentId: CC_A, synced: true });
		send({ eventType: "textSynced", chapterId: CHAPTER_A });
		expect(result.current.statusByChapterId.get(CHAPTER_A)).toBe("saved");

		send({ eventType: "chapterClosed", chapterId: CHAPTER_A });
		expect(result.current.statusByChapterId.has(CHAPTER_A)).toBe(false);
	});

	it("prevents beforeunload only while a chapter is saving or has a save error", () => {
		const { result, unmount } = renderHook(() => useSaveStatus());

		const dispatchBeforeUnload = () => {
			const event = new Event("beforeunload", { cancelable: true });
			window.dispatchEvent(event);
			return event.defaultPrevented;
		};

		expect(dispatchBeforeUnload()).toBe(false);

		act(() => result.current.setChapterStatus(CHAPTER_A, "saved"));
		expect(dispatchBeforeUnload()).toBe(false);

		act(() => result.current.setChapterStatus(CHAPTER_A, "saving"));
		expect(dispatchBeforeUnload()).toBe(true);

		act(() => result.current.setChapterStatus(CHAPTER_A, "error"));
		expect(dispatchBeforeUnload()).toBe(true);

		act(() => result.current.setChapterStatus(CHAPTER_A, "saved"));
		expect(dispatchBeforeUnload()).toBe(false);

		act(() => result.current.setChapterStatus(CHAPTER_A, "saving"));
		expect(dispatchBeforeUnload()).toBe(true);

		unmount();
		expect(dispatchBeforeUnload()).toBe(false);
	});
});
