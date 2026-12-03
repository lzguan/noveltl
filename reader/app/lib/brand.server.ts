import { readFile, realpath, stat } from "node:fs/promises";
import path from "node:path";

const MIME_TYPES: Record<string, string> = {
	".mjs": "text/javascript; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".json": "application/json; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".webp": "image/webp",
	".png": "image/png",
	".jpg": "image/jpeg",
	".jpeg": "image/jpeg",
	".gif": "image/gif",
	".svg": "image/svg+xml",
	".ico": "image/x-icon",
};

export function mimeTypeForPath(filePath: string): string | null {
	const ext = path.extname(filePath).toLowerCase();
	return MIME_TYPES[ext] ?? null;
}

export async function resolveBrandAssetPath(
	brandDir: string,
	splat: string | undefined,
): Promise<string | null> {
	if (!splat || splat.includes("\0") || splat.includes("\\")) {
		return null;
	}
	const normalized = splat.replace(/^\/+/, "");
	if (!normalized) return null;

	const segments = normalized.split("/");
	if (segments.some((segment) => segment === "" || segment === "." || segment === "..")) {
		return null;
	}

	const candidate = path.resolve(brandDir, normalized);
	const rel = path.relative(brandDir, candidate);
	if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) {
		return null;
	}

	try {
		const [realBase, realTarget] = await Promise.all([realpath(brandDir), realpath(candidate)]);
		const realRel = path.relative(realBase, realTarget);
		if (!realRel || realRel.startsWith("..") || path.isAbsolute(realRel)) {
			return null;
		}
		const info = await stat(realTarget);
		if (!info.isFile()) return null;
		return realTarget;
	} catch {
		return null;
	}
}

export async function serveBrandAsset(
	brandDir: string | null,
	splat: string | undefined,
	isDev: boolean,
): Promise<Response> {
	if (!brandDir) {
		return new Response("Not Found", { status: 404 });
	}
	const resolved = await resolveBrandAssetPath(brandDir, splat);
	if (!resolved) {
		return new Response("Not Found", { status: 404 });
	}
	const contentType = mimeTypeForPath(resolved);
	if (!contentType) {
		return new Response("Not Found", { status: 404 });
	}

	const body = await readFile(resolved);
	return new Response(body, {
		status: 200,
		headers: {
			"Content-Type": contentType,
			"Cache-Control": isDev ? "no-cache" : "public, max-age=300",
			"X-Content-Type-Options": "nosniff",
		},
	});
}
