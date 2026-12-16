// @vitest-environment node

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Effect, Fiber, Scheduler } from "effect";
import { buildRequestManager } from "./requestmanager";
import { buildIdRepository } from "./idRepository";
import { IdempotentCallable } from "./types/helperTypes";
import { CacheConflictException, ConnectionException, FatalException } from "./types/errors";
import type { TriggerEvent } from "./types/controllerTypes";
import type { RequestEvent, RequestKey, ReserveList } from "./types/requestTypes";
import { CCServId } from "./types/idTypes";
import { getCachedResultCachedCachedIdGet } from "@/api/endpoints/default/default";

vi.mock("@/api/endpoints/default/default", () => ({
	getCachedResultCachedCachedIdGet: vi.fn(),
}));

const emptyReserveList: ReserveList = {
	chapter: [],
	chapterContent: [],
	label: [],
	labelData: [],
	labelGroup: [],
};

describe("buildRequestManager", () => {
	beforeEach(() => {
		vi.clearAllMocks();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("retries cached requests with a new key after a cache conflict", async () => {
		const getCachedResultMock = vi.mocked(getCachedResultCachedCachedIdGet);
		const sentKeys: RequestKey[] = [];
		const postSendResults: unknown[] = [];
		const errors: TriggerEvent[] = [];
		let sendAttempts = 0;
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), (event) =>
				Effect.sync(() => {
					errors.push(event);
				}),
			),
		);
		const request: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: (requestKey) =>
				Effect.sync(() => {
					sendAttempts += 1;
					sentKeys.push(requestKey);
				}).pipe(
					Effect.andThen(() =>
						sendAttempts === 1
							? Effect.fail(new CacheConflictException({ requestKey }))
							: Effect.succeed({ ok: true }),
					),
				),
			postSend: (data) =>
				Effect.sync(() => {
					postSendResults.push(data);
				}).pipe(Effect.mapError((err) => new FatalException({ orig: err }))),
		};

		requestManager.enqueueRequest(request);
		await Effect.runPromise(requestManager.waitFlush());

		expect(errors).toEqual([]);
		expect(sentKeys).toHaveLength(2);
		expect(sentKeys[1]).not.toBe(sentKeys[0]);
		expect(getCachedResultMock).not.toHaveBeenCalled();
		expect(postSendResults).toEqual([{ ok: true }]);
	});

	it("regenerates the request key for each cache conflict retry", async () => {
		const getCachedResultMock = vi.mocked(getCachedResultCachedCachedIdGet);
		const sentKeys: RequestKey[] = [];
		const postSendResults: unknown[] = [];
		let sendAttempts = 0;
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), () => Effect.succeed(void 0)),
		);
		const request: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: (requestKey) =>
				Effect.sync(() => {
					sendAttempts += 1;
					sentKeys.push(requestKey);
				}).pipe(
					Effect.andThen(() =>
						sendAttempts <= 2
							? Effect.fail(new CacheConflictException({ requestKey }))
							: Effect.succeed({ ok: true }),
					),
				),
			postSend: (data) =>
				Effect.sync(() => {
					postSendResults.push(data);
				}).pipe(Effect.mapError((err) => new FatalException({ orig: err }))),
		};

		requestManager.enqueueRequest(request);
		await Effect.runPromise(requestManager.waitFlush());

		expect(sentKeys).toHaveLength(3);
		expect(new Set(sentKeys).size).toBe(3);
		expect(getCachedResultMock).not.toHaveBeenCalled();
		expect(postSendResults).toEqual([{ ok: true }]);
	});

	it("releases reserved entries after a successful request", async () => {
		const idRepo = buildIdRepository();
		const ccId = Effect.runSync(
			idRepo.newIdAndBindId({
				kind: "chapterContent",
				servId: CCServId("00000000-0000-0000-0000-000000000007"),
			}),
		);
		const reserveList: ReserveList = {
			chapter: [],
			chapterContent: [{ id: ccId, kind: "chapterContent", desiredState: "locked" }],
			label: [],
			labelData: [],
			labelGroup: [],
		};

		const requestManager = Effect.runSync(
			buildRequestManager(idRepo, () => Effect.succeed(void 0)),
		);
		const request: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => reserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () => Effect.succeed({ ok: true }),
			postSend: () => Effect.succeed(void 0),
		};

		requestManager.enqueueRequest(request);
		await Effect.runPromise(requestManager.waitFlush());

		expect(Effect.runSync(idRepo.idObjState({ kind: "chapterContent", id: ccId }))).toBe(
			"clean",
		);
	});

	it("does not consume retries while a cached request is pending", async () => {
		vi.useFakeTimers();
		const getCachedResultMock = vi.mocked(getCachedResultCachedCachedIdGet);
		const postSendResults: unknown[] = [];
		const statusQueryTimes: number[] = [];
		let statusQueries = 0;
		getCachedResultMock.mockImplementation(async () => {
			statusQueries += 1;
			statusQueryTimes.push(Date.now());
			return {
				status: 200,
				headers: new Headers(),
				data:
					statusQueries <= 6
						? {
								status: "pending",
								status_code: null,
								response: null,
								error: null,
							}
						: {
								status: "success",
								status_code: 200,
								response: { ok: true },
								error: null,
							},
			};
		});
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), () => Effect.succeed(void 0)),
		);
		const request: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () => Effect.never,
			postSend: (data) =>
				Effect.sync(() => {
					postSendResults.push(data);
				}),
		};

		requestManager.enqueueRequest(request);
		const startedAt = Date.now();
		const flush = Effect.runPromise(requestManager.waitFlush());
		await vi.advanceTimersByTimeAsync(37_001);
		await flush;

		expect(statusQueries).toBe(7);
		expect(statusQueryTimes.map((time) => time - startedAt)).toEqual([
			11_000, 13_000, 17_000, 22_000, 27_000, 32_000, 37_000,
		]);
		expect(postSendResults).toEqual([{ ok: true }]);
		expect(requestManager.isQueueEmpty()).toBe(true);
	});

	it("continues sending queued work while a pending status query is backed off", async () => {
		vi.useFakeTimers();
		const getCachedResultMock = vi.mocked(getCachedResultCachedCachedIdGet);
		getCachedResultMock.mockResolvedValue({
			status: 200,
			headers: new Headers(),
			data: {
				status: "pending",
				status_code: null,
				response: null,
				error: null,
			},
		});
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), () => Effect.succeed(void 0)),
		);
		const pendingRequest: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () => Effect.never,
			postSend: () => Effect.succeed(void 0),
		};
		let queuedRequestSent = false;
		const queuedRequest: RequestEvent = {
			cached: false,
			variant: "textOp",
			active: true,
			retries: 3,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () =>
				Effect.sync(() => {
					queuedRequestSent = true;
				}),
			postSend: () => Effect.succeed(void 0),
		};

		requestManager.enqueueRequest(pendingRequest);
		const managerFiber = Effect.runFork(
			Effect.gen(function* () {
				yield* requestManager.start();
				yield* Effect.never;
			}),
			// Keep fiber dispatch on microtasks while fake timers control polling deadlines.
			{ scheduler: new Scheduler.MixedScheduler("sync") },
		);
		await vi.advanceTimersByTimeAsync(11_001);
		expect(getCachedResultMock).toHaveBeenCalledTimes(1);

		requestManager.enqueueRequest(queuedRequest);
		await vi.advanceTimersByTimeAsync(500);

		expect(queuedRequestSent).toBe(true);
		expect(getCachedResultMock).toHaveBeenCalledTimes(1);
		await Effect.runPromise(Fiber.interrupt(managerFiber));
	});

	it("removes an exhausted request before running its failure handler and emits errorOccured", async () => {
		let failureCalls = 0;
		const events: TriggerEvent[] = [];
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), (event) =>
				Effect.sync(() => {
					events.push(event);
				}),
			),
		);
		const request: RequestEvent = {
			cached: true,
			variant: "textOp",
			active: true,
			retries: 0,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () =>
				Effect.sync(() => {
					failureCalls += 1;
				}),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: (requestKey) => Effect.fail(new CacheConflictException({ requestKey })),
			postSend: () => Effect.succeed(void 0),
		};

		requestManager.enqueueRequest(request);
		await expect(Effect.runPromise(requestManager.waitFlush())).rejects.toBeDefined();

		expect(failureCalls).toBe(1);
		expect(requestManager.isQueueEmpty()).toBe(true);
		expect(events).toHaveLength(1);
		expect(events[0]).toMatchObject({
			eventType: "errorOccured",
			from: "requestManager",
		});
		if (events[0].eventType === "errorOccured" && events[0].from === "requestManager") {
			expect(events[0].data).toHaveLength(1);
			expect(events[0].data[0].request.variant).toBe("textOp");
			expect(events[0].data[0].error).toBeInstanceOf(CacheConflictException);
		}
		await Effect.runPromise(requestManager.waitFlush());
		expect(failureCalls).toBe(1);
	});

	it("emits errorOccured with the last error when connection retries or status polls exhaust", async () => {
		vi.useFakeTimers();
		const events: TriggerEvent[] = [];
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), (event) =>
				Effect.sync(() => {
					events.push(event);
				}),
			),
		);
		const connectionFailure = new ConnectionException({ orig: new Error("offline") });
		const connRequest: RequestEvent = {
			cached: false,
			variant: "openChapter",
			active: false,
			retries: 0,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () => Effect.fail(connectionFailure),
			postSend: () => Effect.succeed(void 0),
		};
		const timeoutRequest: RequestEvent = {
			cached: true,
			variant: "labelOp",
			active: true,
			retries: 0,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => false,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () => Effect.never,
			postSend: () => Effect.succeed(void 0),
		};

		requestManager.enqueueRequest(connRequest);
		requestManager.enqueueRequest(timeoutRequest);
		const managerFiber = Effect.runFork(
			Effect.gen(function* () {
				yield* requestManager.start();
				yield* Effect.never;
			}),
			{ scheduler: new Scheduler.MixedScheduler("sync") },
		);

		await vi.advanceTimersByTimeAsync(11_001);
		await vi.advanceTimersByTimeAsync(1_000);

		expect(requestManager.isQueueEmpty()).toBe(true);
		const emitted = events.flatMap((event) =>
			event.eventType === "errorOccured" && event.from === "requestManager" ? event.data : [],
		);
		expect(emitted).toHaveLength(2);
		expect(emitted.find((item) => item.request.variant === "openChapter")?.error).toBe(
			connectionFailure,
		);
		expect(emitted.find((item) => item.request.variant === "labelOp")?.error.name).toBe(
			"TimeoutError",
		);
		await Effect.runPromise(Fiber.interrupt(managerFiber));
	});

	it("skips a request without sending it", async () => {
		let sendCalls = 0;
		const requestManager = Effect.runSync(
			buildRequestManager(buildIdRepository(), () => Effect.succeed(void 0)),
		);
		const request: RequestEvent = {
			cached: false,
			variant: "reloadGroup",
			active: false,
			retries: 1,
			reservationRequest: {
				reserveList: IdempotentCallable(() => emptyReserveList),
				skip: () => true,
				wait: () => Effect.succeed(false),
			},
			onFailure: () => Effect.succeed(void 0),
			onFatalError: () => Effect.succeed(void 0),
			preSend: () => Effect.succeed(void 0),
			send: () =>
				Effect.sync(() => {
					sendCalls += 1;
				}),
			postSend: () => Effect.succeed(void 0),
		};

		requestManager.enqueueRequest(request);
		await Effect.runPromise(requestManager.waitFlush());

		expect(sendCalls).toBe(0);
	});
});
