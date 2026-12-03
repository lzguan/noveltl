export const APP_NAME = import.meta.env.VITE_APP_NAME?.trim() || "NovelTL";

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

export const APP_LOGO_URL = sanitizeAssetUrl(import.meta.env.VITE_APP_LOGO_URL);
export const APP_FAVICON_URL =
	sanitizeAssetUrl(import.meta.env.VITE_APP_FAVICON_URL) ?? APP_LOGO_URL;
