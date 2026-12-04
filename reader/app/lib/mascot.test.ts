import { pathToFileURL } from "node:url";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
	clearMascotModuleCache,
	loadExternalMascot,
	type MascotConfig,
	type MascotDirectorContext,
	type MascotFrame,
} from "./mascot";

afterEach(() => {
	clearMascotModuleCache();
});

function createCustomMascot(id = "custom"): MascotConfig {
	return {
		id,
		sprites: { idle: "/brand/idle.webp", listening: "/brand/listening.webp" },
		idleFrame: { pose: "idle", motion: "idle-still" },
		clickedFrame: { pose: "listening", motion: "listening-float" },
		async onEmoji(ctx) {
			await ctx.show({ pose: "listening", motion: "perk-up" }, 100);
		},
	};
}

describe("sample inky mascot module", () => {
	it("loads via loadExternalMascot and handles slap reactions", async () => {
		const inkyUrl = pathToFileURL(path.resolve(process.cwd(), "public/mascot/inky.mjs")).href;
		const mascot = await loadExternalMascot(inkyUrl, { chapterKey: "n:1", search: "" });
		expect(mascot).not.toBeNull();
		expect(mascot?.id).toBe("inky");
		expect(mascot?.sprites.idle).toMatch(/^data:image\/svg\+xml;/);

		const frames: MascotFrame[] = [];
		const ctx: MascotDirectorContext = {
			pastEmojis: [],
			signal: new AbortController().signal,
			async show(frame) {
				frames.push(frame);
			},
			async sleep() {},
			setEndState() {},
		};
		await mascot?.onEmoji(ctx, "slap");
		expect(frames).toEqual([{ pose: "slap", motion: "react-slap", effect: "slap-impact" }]);
	});
});

describe("loadExternalMascot", () => {
	it("loads, caches, and normalizes mascots from a module exporting getMascot", async () => {
		const getMascot = vi.fn(({ chapterKey }: { chapterKey: string }) =>
			createCustomMascot(`m-${chapterKey}`),
		);
		const importer = vi.fn(async () => ({ getMascot }));

		const first = await loadExternalMascot(
			"/brand/mascot.mjs",
			{ chapterKey: "n:1", search: "" },
			importer,
		);
		const second = await loadExternalMascot(
			"/brand/mascot.mjs",
			{ chapterKey: "n:2", search: "?mascot=a" },
			importer,
		);

		expect(importer).toHaveBeenCalledTimes(1);
		expect(getMascot).toHaveBeenCalledTimes(2);
		expect(first?.id).toBe("m-n:1");
		expect(first?.prompt).toBe("Feedback");
		expect(second?.id).toBe("m-n:2");
	});

	it("returns null when module is missing getMascot, returns invalid data, or throws", async () => {
		const missing = await loadExternalMascot(
			"/brand/empty.mjs",
			{ chapterKey: "n:1", search: "" },
			async () => ({}),
		);
		expect(missing).toBeNull();

		const invalid = await loadExternalMascot(
			"/brand/bad.mjs",
			{ chapterKey: "n:1", search: "" },
			async () => ({ getMascot: () => ({ id: "broken" }) }),
		);
		expect(invalid).toBeNull();

		const failing = await loadExternalMascot(
			"/brand/fail.mjs",
			{ chapterKey: "n:1", search: "" },
			async () => {
				throw new Error("boom");
			},
		);
		expect(failing).toBeNull();
	});
});
