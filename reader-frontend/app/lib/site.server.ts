import path from "node:path";
import { DEFAULT_MASCOT_MODULE_URL, DEFAULT_SITE_NAME, type SiteConfig } from "./site";

function sanitizeAssetUrl(raw: string | undefined): string | null {
	const value = raw?.trim();
	if (!value) return null;
	if (value.startsWith("/") && !value.startsWith("//") && !value.includes("\\")) {
		return value;
	}
	try {
		const parsed = new URL(value);
		if (parsed.protocol === "http:" || parsed.protocol === "https:") {
			return parsed.toString();
		}
	} catch {
		return null;
	}
	return null;
}

export function getBrandDir(): string | null {
	const raw = process.env.READER_BRAND_DIR?.trim();
	if (!raw) return null;
	return path.resolve(process.cwd(), raw);
}

export function getSiteConfig(): SiteConfig {
	const name =
		process.env.READER_SITE_NAME?.trim() ||
		process.env.READER_INSTANCE_NAME?.trim() ||
		DEFAULT_SITE_NAME;
	const logoUrl = sanitizeAssetUrl(process.env.READER_SITE_LOGO_URL);
	const faviconUrl = sanitizeAssetUrl(process.env.READER_SITE_FAVICON_URL) ?? logoUrl;
	const mascotModuleUrl =
		sanitizeAssetUrl(process.env.READER_MASCOT_MODULE_URL) ?? DEFAULT_MASCOT_MODULE_URL;

	return {
		name,
		logoUrl,
		faviconUrl,
		mascotModuleUrl,
	};
}
