// @vitest-environment node

import { describe, expect, it } from "vitest";
import { Effect } from "effect";
import { buildRequestQueueDispatcher } from "./dmHelpers";

interface TestEvent {
	active: boolean;
	name: string;
}

describe("buildRequestQueueDispatcher", () => {
	it("accumulates multiple passive events until an active event flushes them", () => {
		const { decorate } = buildRequestQueueDispatcher<TestEvent>();

		const producePassive = decorate(() => Effect.succeed([{ active: false, name: "p" }]));
		const produceActive = decorate(() => Effect.succeed([{ active: true, name: "a" }]));

		Effect.runSync(producePassive());
		Effect.runSync(producePassive());
		Effect.runSync(producePassive());

		const result = Effect.runSync(produceActive());
		expect(result).toEqual([
			{ active: false, name: "p" },
			{ active: false, name: "p" },
			{ active: false, name: "p" },
			{ active: true, name: "a" },
		]);
	});

	it("flush() drains the passive queue", () => {
		const { decorate, flush } = buildRequestQueueDispatcher<TestEvent>();

		const producePassive = decorate(() =>
			Effect.succeed([
				{ active: false, name: "p1" },
				{ active: false, name: "p2" },
			]),
		);

		Effect.runSync(producePassive());

		const flushed = Effect.runSync(flush());
		expect(flushed).toEqual([
			{ active: false, name: "p1" },
			{ active: false, name: "p2" },
		]);

		const flushedAgain = Effect.runSync(flush());
		expect(flushedAgain).toEqual([]);
	});

	it("handles mixed active and passive events in a single result", () => {
		const { decorate } = buildRequestQueueDispatcher<TestEvent>();

		const produceMixed = decorate(() =>
			Effect.succeed([
				{ active: false, name: "p1" },
				{ active: true, name: "a1" },
				{ active: false, name: "p2" },
				{ active: true, name: "a2" },
			]),
		);

		const result = Effect.runSync(produceMixed());
		expect(result).toEqual([
			{ active: false, name: "p1" },
			{ active: true, name: "a1" },
			{ active: false, name: "p2" },
			{ active: true, name: "a2" },
		]);
	});
});
