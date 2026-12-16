// @vitest-environment node

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Effect } from "effect";
import { TimeoutError, UnknownError } from "effect/Cause";
import type { NovelGetters, TriggerEvent } from "../controller/types/controllerTypes";
import { IdempotentCallable } from "../controller/types/helperTypes";
import { CProvId } from "../controller/types/idTypes";
import {
	AlreadyOpenException,
	ConnectionException,
	DuplicateChapterNumException,
	FatalException,
	LoadingException,
	NotFoundException,
} from "../controller/types/errors";
import {
	generateRequestKey,
	type KeyedRequestEvent,
	type ReserveList,
} from "../controller/types/requestTypes";
import { createErrorManager, type EditorError } from "./errorManager";

const unusedGetter = () => Effect.die("unused getter");
const getters: NovelGetters = {
	novel: unusedGetter,
	role: unusedGetter,
	labelGroupIds: unusedGetter,
	chapterIds: unusedGetter,
	chapterIdFromServerId: unusedGetter,
	chapterServerId: unusedGetter,
	chapterContentServerId: unusedGetter,
	chapterContentIdFromServerId: unusedGetter,
	labelIdFromServerId: unusedGetter,
	labelGroupIdFromServerId: unusedGetter,
	labelGroupServerId: unusedGetter,
	chapterGetterSlot: unusedGetter,
	labelGroupSlot: unusedGetter,
};

const emptyReserveList: ReserveList = {
	chapter: [],
	chapterContent: [],
	label: [],
	labelData: [],
	labelGroup: [],
};

function makeRequest(variant: KeyedRequestEvent["variant"], active: boolean): KeyedRequestEvent {
	return {
		cached: false,
		variant,
		active,
		retries: 0,
		requestKey: generateRequestKey(),
		reservationRequest: {
			reserveList: IdempotentCallable(() => emptyReserveList),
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

describe("createErrorManager", () => {
	beforeEach(() => {
		vi.spyOn(console, "error").mockImplementation(() => {});
		vi.spyOn(console, "dir").mockImplementation(() => {});
	});

	afterEach(() => {
		vi.restoreAllMocks();
	});

	function dispatch(events: TriggerEvent[]): EditorError[] {
		const emitted: EditorError[] = [];
		const manager = createErrorManager({
			onError: (err) => {
				emitted.push(err);
			},
		});
		for (const event of events) {
			Effect.runSync(manager.handleTriggerEvent(getters, event));
		}
		return emitted;
	}

	it("classifies mutating request failures as unrecoverable with context-specific copy", () => {
		const emitted = dispatch([
			{
				eventType: "errorOccured",
				from: "requestManager",
				data: [
					{
						request: makeRequest("textOp", true),
						error: new ConnectionException({ orig: new Error("offline") }),
					},
					{
						request: makeRequest("labelOp", true),
						error: new TimeoutError(),
					},
					{
						request: makeRequest("addChapter", true),
						error: new FatalException({ orig: { status: 403 } }),
					},
					{
						request: makeRequest("addLabelGroup", true),
						error: new FatalException({ orig: { status: 401 } }),
					},
				],
			},
		]);

		expect(emitted).toHaveLength(4);
		expect(emitted.every((entry) => entry.severity === "unrecoverable")).toBe(true);
		expect(emitted[0].title).toBe("Failed to save chapter text");
		expect(emitted[0].description).toContain("Could not reach the server");
		expect(emitted[1].title).toBe("Failed to save label changes");
		expect(emitted[1].description).toContain("too long to respond");
		expect(emitted[2].title).toBe("Failed to create chapter");
		expect(emitted[2].description).toContain("permission");
		expect(emitted[3].title).toBe("Failed to create label group");
		expect(emitted[3].description).toContain("session may have expired");
	});

	it("classifies read-only request failures as recoverable and suppresses closeChapter", () => {
		const emitted = dispatch([
			{
				eventType: "errorOccured",
				from: "requestManager",
				data: [
					{
						request: makeRequest("openChapter", false),
						error: new ConnectionException({ orig: new Error("offline") }),
					},
					{
						request: makeRequest("reloadGroup", false),
						error: new FatalException({ orig: new Error("500") }),
					},
					{
						request: makeRequest("closeChapter", true),
						error: new FatalException({ orig: new Error("ignored") }),
					},
				],
			},
		]);

		expect(emitted).toHaveLength(2);
		expect(emitted[0]).toMatchObject({
			severity: "recoverable",
			title: "Failed to open chapter",
		});
		expect(emitted[1]).toMatchObject({
			severity: "recoverable",
			title: "Failed to reload labels",
		});
	});

	it("classifies dataManager validation and sync errors and unwraps UnknownError causes", () => {
		const emitted = dispatch([
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new DuplicateChapterNumException(),
			},
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new UnknownError({ message: "Label overlaps with existing label" }),
			},
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new Error("Chapter 550e8400-e29b-41d4-a716-446655440000 is not loaded"),
			},
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new NotFoundException(),
			},
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new FatalException({ orig: new Error("corrupt") }),
			},
		]);

		expect(emitted).toHaveLength(5);
		expect(emitted[0]).toMatchObject({
			severity: "recoverable",
			title: "Chapter number already exists",
		});
		expect(emitted[1]).toMatchObject({
			severity: "recoverable",
			description: "Label overlaps with existing label",
		});
		expect(emitted[2]).toMatchObject({
			severity: "recoverable",
			title: "Chapter is not open",
		});
		expect(emitted[2].description).not.toContain("550e8400");
		expect(emitted[3]).toMatchObject({
			severity: "recoverable",
			title: "Item not found",
		});
		expect(emitted[4]).toMatchObject({
			severity: "unrecoverable",
			title: "Editor sync error",
		});
	});

	it("suppresses benign UI race errors from notifications while still logging them", () => {
		const emitted = dispatch([
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new LoadingException({ id: CProvId("ch-1") }),
			},
			{
				eventType: "errorOccured",
				from: "dataManager",
				error: new AlreadyOpenException({ id: CProvId("ch-1") }),
			},
		]);

		expect(emitted).toHaveLength(0);
		expect(console.error).toHaveBeenCalledTimes(2);
	});

	it("emits an unrecoverable error for unhandled logError calls and ignores non-error trigger events", () => {
		const emitted: EditorError[] = [];
		const manager = createErrorManager({
			onError: (err) => {
				emitted.push(err);
			},
		});

		Effect.runSync(
			manager.handleTriggerEvent(getters, {
				eventType: "chapterClosed",
				chapterId: CProvId("ch-1"),
			}),
		);
		expect(emitted).toHaveLength(0);

		manager.logError(new Error("boom"));
		expect(emitted).toHaveLength(1);
		expect(emitted[0]).toMatchObject({
			severity: "unrecoverable",
			title: "Unexpected editor error",
		});
	});
});
