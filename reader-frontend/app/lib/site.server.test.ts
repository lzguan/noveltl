import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { DEFAULT_MASCOT_MODULE_URL, DEFAULT_SITE_NAME } from "./site";
import { getSiteConfig } from "./site.server";

const ENV_KEYS = [
	"READER_SITE_NAME",
	"READER_INSTANCE_NAME",
	"READER_SITE_LOGO_URL",
	"READER_SITE_FAVICON_URL",
	"READER_MASCOT_MODULE_URL",
] as const;

const originalEnv = Object.fromEntries(ENV_KEYS.map((key) => [key, process.env[key]]));

beforeEach(() => {
	for (const key of ENV_KEYS) {
		delete process.env[key];
	}
});

afterEach(() => {
	for (const key of ENV_KEYS) {
		const prev = originalEnv[key];
		if (prev === undefined) {
			delete process.env[key];
		} else {
			process.env[key] = prev;
		}
	}
});

describe("getSiteConfig", () => {
	it("returns defaults when env vars are unset", () => {
		expect(getSiteConfig()).toEqual({
			name: DEFAULT_SITE_NAME,
			logoUrl: null,
			faviconUrl: null,
			mascotModuleUrl: DEFAULT_MASCOT_MODULE_URL,
		});
	});

	it("prefers READER_SITE_NAME over READER_INSTANCE_NAME and sanitizes asset URLs", () => {
		process.env.READER_INSTANCE_NAME = "Fallback Instance";
		process.env.READER_SITE_NAME = "Custom Reader";
		process.env.READER_SITE_LOGO_URL = "/brand/logo.png";
		process.env.READER_MASCOT_MODULE_URL = "/brand/mascot.mjs";

		expect(getSiteConfig()).toEqual({
			name: "Custom Reader",
			logoUrl: "/brand/logo.png",
			faviconUrl: "/brand/logo.png",
			mascotModuleUrl: "/brand/mascot.mjs",
		});

		process.env.READER_SITE_LOGO_URL = "javascript:alert(1)";
		process.env.READER_SITE_FAVICON_URL = "//evil.example/icon.png";
		process.env.READER_MASCOT_MODULE_URL = "/\\evil.example/mascot.mjs";
		expect(getSiteConfig()).toEqual({
			name: "Custom Reader",
			logoUrl: null,
			faviconUrl: null,
			mascotModuleUrl: DEFAULT_MASCOT_MODULE_URL,
		});
	});
});
