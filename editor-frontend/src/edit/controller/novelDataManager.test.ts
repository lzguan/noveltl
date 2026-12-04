// @vitest-environment node

import { describe, expect, it } from "vitest";
import { Effect } from "effect";
import { Visibility, type Novel } from "@/api/models";
import type { Role } from "@/api/models/role";
import type { readEditChapterDataEditChapterDataChapterIdPostResponse } from "@/api/endpoints/default/default";
import { buildIdRepository } from "./idRepository";
import { buildNovelDataManager, type NovelData } from "./novelDataManager";
import type { TriggerEvent } from "./types/controllerTypes";
import { CCServId } from "./types/idTypes";

const UUID1 = "00000000-0000-0000-0000-000000000001";
const UUID2 = "00000000-0000-0000-0000-000000000002";
const NOVEL_ID = "00000000-0000-0000-0000-00000000000a";
const SOURCE_WORK_ID = "00000000-0000-0000-0000-00000000000b";

const mockNovel: Novel = {
	novelId: NOVEL_ID,
	novelTitle: "Test Novel",
	novelType: "original",
	novelVisibility: Visibility.NUMBER_0,
	languageCode: "en",
	sourceWorkId: SOURCE_WORK_ID,
};
const mockRole: Role = "owner";

function makeNovelDataWithoutLabelGroups(): NovelData {
	return {
		novel: mockNovel,
		chapters: [
			{
				chapterId: UUID1,
				chapterNum: 1,
				chapterTitle: "Chapter 1",
				chapterIsPublic: false,
				novelId: NOVEL_ID,
			},
		],
		labelGroups: [],
		novelRole: mockRole,
	};
}

function makeOpenChapterResponse(): readEditChapterDataEditChapterDataChapterIdPostResponse {
	return {
		status: 200,
		data: {
			chapterContent: {
				chapterContentId: UUID2,
				chapterContentText: "Alice met Bob at the park.",
				chapterContentVersion: 1,
			},
			eagerLabelData: [],
			lazyLabelData: [],
			noLabelData: [],
		},
		headers: new Headers(),
	};
}

describe("buildNovelDataManager chapter eviction", () => {
	it("rejects a cached server highlight after unsaved local text changes", async () => {
		const idRepo = buildIdRepository();
		const events: TriggerEvent[] = [];
		const novelDM = Effect.runSync(
			buildNovelDataManager(
				() => Effect.succeed(makeNovelDataWithoutLabelGroups()),
				(_getters, event) =>
					Effect.sync(() => {
						events.push(event);
					}),
				idRepo,
			),
		);
		const chapterId = Effect.runSync(novelDM.getters.chapterIds())[0];
		const requests = Effect.runSync(
			novelDM.openChapter(chapterId, [], { now: true, forEditor: true, fromCached: false }),
		);
		await Effect.runPromise(requests[0].postSend(makeOpenChapterResponse().data));
		const chapterDM = novelDM.getChapterDM(chapterId);
		if (!chapterDM) throw new Error("Chapter was not loaded");
		Effect.runSync(chapterDM.insertTextAt(0, "😀"));
		Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: true,
				highlight: { start: 0, end: 5, desiredCCId: CCServId(UUID2) },
			}),
		);
		expect(events.filter((event) => event.eventType === "chapterOpened").at(-1)).toMatchObject({
			flags: { forEditor: true, highlight: { validCCId: false } },
		});
	});

	it("exposes server ids for a tracked chapter and its active saved content", async () => {
		const novelDM = Effect.runSync(
			buildNovelDataManager(
				() => Effect.succeed(makeNovelDataWithoutLabelGroups()),
				() => Effect.succeed(void 0),
				buildIdRepository(),
			),
		);
		const chapterId = Effect.runSync(novelDM.getters.chapterIds())[0];

		expect(Effect.runSync(novelDM.getters.chapterServerId(chapterId))).toBe(UUID1);
		expect(Effect.runSync(novelDM.getters.chapterContentServerId(chapterId))).toBeNull();

		const openEvents = Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: false,
			}),
		);
		await Effect.runPromise(openEvents[0].postSend(makeOpenChapterResponse().data));

		expect(Effect.runSync(novelDM.getters.chapterContentServerId(chapterId))).toBe(UUID2);
	});

	it("evicts a ready chapter and allows a fresh reopen", async () => {
		const triggerEvents: TriggerEvent[] = [];
		const novelDM = Effect.runSync(
			buildNovelDataManager(
				() => Effect.succeed(makeNovelDataWithoutLabelGroups()),
				(_getters, event) =>
					Effect.sync(() => {
						triggerEvents.push(event);
					}),
				buildIdRepository(),
			),
		);
		const chapterId = Effect.runSync(novelDM.getters.chapterIds())[0];
		const openEvents = Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: false,
			}),
		);
		await Effect.runPromise(openEvents[0].postSend(makeOpenChapterResponse().data));
		expect(novelDM.getChapterDM(chapterId)).not.toBeNull();

		const closeEvents = Effect.runSync(novelDM.closeChapter(chapterId));

		expect(closeEvents).toHaveLength(1);
		expect(closeEvents[0].variant).toBe("closeChapter");
		expect(closeEvents[0].reservationRequest.reserveList().chapter).toEqual([
			{ id: chapterId, kind: "chapter", desiredState: "updating" },
		]);
		expect(novelDM.getChapterDM(chapterId)).toBeNull();
		expect(Effect.runSync(novelDM.getters.chapterGetterSlot(chapterId)).status).toBe("loading");
		expect(Effect.runSync(novelDM.closeChapter(chapterId))).toEqual([]);
		expect(
			Effect.runSync(
				novelDM
					.openChapter(chapterId, [], {
						now: true,
						forEditor: true,
						fromCached: true,
					})
					.pipe(Effect.result),
			)._tag,
		).toBe("Failure");
		expect(triggerEvents).not.toContainEqual({ eventType: "chapterClosed", chapterId });

		Effect.runSync(closeEvents[0].preSend());

		expect(Effect.runSync(novelDM.getters.chapterGetterSlot(chapterId)).status).toBe("idle");
		expect(triggerEvents).toContainEqual({ eventType: "chapterClosed", chapterId });

		const reopenEvents = Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: true,
			}),
		);
		expect(reopenEvents).toHaveLength(1);
	});

	it("orders eviction after requests flushed by destroy", async () => {
		const idRepo = buildIdRepository();
		const novelDM = Effect.runSync(
			buildNovelDataManager(
				() => Effect.succeed(makeNovelDataWithoutLabelGroups()),
				() => Effect.succeed(void 0),
				idRepo,
			),
		);
		const chapterId = Effect.runSync(novelDM.getters.chapterIds())[0];
		const openEvents = Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: false,
			}),
		);
		await Effect.runPromise(openEvents[0].postSend(makeOpenChapterResponse().data));
		const chapterDM = novelDM.getChapterDM(chapterId);
		if (chapterDM === null) throw new Error("Expected an open chapter data manager");

		Effect.runSync(chapterDM.insertTextAt(0, "Hello "));
		const closeEvents = Effect.runSync(novelDM.closeChapter(chapterId));
		expect(closeEvents.map((event) => event.variant)).toEqual(["textOp", "closeChapter"]);

		const editRequest = closeEvents[0];
		const closeRequest = closeEvents[1];
		const chapterLock = editRequest.reservationRequest.reserveList().chapter[0];
		if (chapterLock === undefined || closeRequest === undefined) {
			throw new Error("Expected an edit request followed by a close request");
		}

		Effect.runSync(idRepo.reserveIdObjState(chapterLock));
		expect(Effect.runSync(closeRequest.reservationRequest.wait())).toBe(true);
		Effect.runSync(idRepo.releaseIdObjStateOnSuccess(chapterLock));
		expect(Effect.runSync(closeRequest.reservationRequest.wait())).toBe(false);
	});

	it("disposes a chapter load that is closed before sending", () => {
		const triggerEvents: TriggerEvent[] = [];
		const novelDM = Effect.runSync(
			buildNovelDataManager(
				() => Effect.succeed(makeNovelDataWithoutLabelGroups()),
				(_getters, event) =>
					Effect.sync(() => {
						triggerEvents.push(event);
					}),
				buildIdRepository(),
			),
		);
		const chapterId = Effect.runSync(novelDM.getters.chapterIds())[0];
		const openEvents = Effect.runSync(
			novelDM.openChapter(chapterId, [], {
				now: true,
				forEditor: true,
				fromCached: false,
			}),
		);

		const closeEvents = Effect.runSync(novelDM.closeChapter(chapterId));
		expect(closeEvents).toHaveLength(1);
		expect(openEvents[0].reservationRequest.skip()).toBe(false);
		expect(openEvents[0].reservationRequest.reserveList().chapter).toEqual([
			{ id: chapterId, kind: "chapter", desiredState: "locked" },
		]);
		expect(closeEvents[0].reservationRequest.reserveList().chapter).toEqual([
			{ id: chapterId, kind: "chapter", desiredState: "updating" },
		]);

		Effect.runSync(openEvents[0].postSend(makeOpenChapterResponse().data));
		expect(closeEvents[0].reservationRequest.skip()).toBe(false);
		Effect.runSync(closeEvents[0].preSend());

		expect(Effect.runSync(novelDM.getters.chapterGetterSlot(chapterId)).status).toBe("idle");
		expect(triggerEvents).toContainEqual({ eventType: "chapterClosed", chapterId });
	});
});
