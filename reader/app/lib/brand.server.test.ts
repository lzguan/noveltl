import { mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { serveBrandAsset } from "./brand.server";

const tempDirs: string[] = [];

afterEach(async () => {
	while (tempDirs.length > 0) {
		const dir = tempDirs.pop();
		if (dir) {
			await rm(dir, { recursive: true, force: true });
		}
	}
});

describe("serveBrandAsset", () => {
	it("returns 404 when brandDir is unset", async () => {
		const res = await serveBrandAsset(null, "mascot.mjs", true);
		expect(res.status).toBe(404);
	});

	it("serves allowed brand assets and rejects traversal or disallowed extensions", async () => {
		const dir = await mkdtemp(path.join(os.tmpdir(), "reader-brand-"));
		tempDirs.push(dir);
		await writeFile(
			path.join(dir, "mascot.mjs"),
			"export function getMascot() { return null; }",
		);
		await writeFile(path.join(dir, "secret.env"), "SECRET=1");

		const ok = await serveBrandAsset(dir, "mascot.mjs", true);
		expect(ok.status).toBe(200);
		expect(ok.headers.get("content-type")).toBe("text/javascript; charset=utf-8");
		expect(await ok.text()).toContain("getMascot");

		const disallowed = await serveBrandAsset(dir, "secret.env", true);
		expect(disallowed.status).toBe(404);

		const traversal = await serveBrandAsset(dir, "../etc/passwd", true);
		expect(traversal.status).toBe(404);
	});
});
