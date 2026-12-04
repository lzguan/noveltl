// @vitest-environment node

import { describe, expect, it } from "vitest";
import { Effect } from "effect";
import { buildIdRepository } from "../idRepository";
import { isAllReserveable } from "./helperTypes";
import { CServId, LGServId } from "./idTypes";
import type { ReserveList } from "./requestTypes";

const CHAPTER_UUID = "00000000-0000-0000-0000-000000000001";
const LABEL_GROUP_UUID = "00000000-0000-0000-0000-000000000002";

describe("isAllReserveable", () => {
	it("returns true when all entries are reserveable", () => {
		const idRepo = buildIdRepository();
		const chapterId = Effect.runSync(
			idRepo.newIdAndBindId({ kind: "chapter", servId: CServId(CHAPTER_UUID) }),
		);
		const labelGroupId = Effect.runSync(
			idRepo.newIdAndBindId({ kind: "labelGroup", servId: LGServId(LABEL_GROUP_UUID) }),
		);

		const list: ReserveList = {
			autoLabel: [],
			autoLabelRun: [],
			chapter: [{ id: chapterId, kind: "chapter", desiredState: "locked" }],
			chapterContent: [],
			label: [],
			labelData: [],
			labelGroup: [{ id: labelGroupId, kind: "labelGroup", desiredState: "locked" }],
		};

		expect(Effect.runSync(isAllReserveable(idRepo, list))).toBe(true);
	});

	it("returns false when any entry is not reserveable", () => {
		const idRepo = buildIdRepository();
		const chapterId = Effect.runSync(
			idRepo.newIdAndBindId({ kind: "chapter", servId: CServId(CHAPTER_UUID) }),
		);
		const labelGroupId = Effect.runSync(
			idRepo.newIdAndBindId({ kind: "labelGroup", servId: LGServId(LABEL_GROUP_UUID) }),
		);
		Effect.runSync(
			idRepo.reserveIdObjState({
				kind: "labelGroup",
				id: labelGroupId,
				desiredState: "updating",
			}),
		);

		const list: ReserveList = {
			autoLabel: [],
			autoLabelRun: [],
			chapter: [{ id: chapterId, kind: "chapter", desiredState: "locked" }],
			chapterContent: [],
			label: [],
			labelData: [],
			labelGroup: [{ id: labelGroupId, kind: "labelGroup", desiredState: "locked" }],
		};

		expect(Effect.runSync(isAllReserveable(idRepo, list))).toBe(false);
	});

	it("returns true for empty reserve list", () => {
		const idRepo = buildIdRepository();
		const list: ReserveList = {
			autoLabel: [],
			autoLabelRun: [],
			chapter: [],
			chapterContent: [],
			label: [],
			labelData: [],
			labelGroup: [],
		};

		expect(Effect.runSync(isAllReserveable(idRepo, list))).toBe(true);
	});
});
