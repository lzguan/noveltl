import type { FeedbackEmoji } from "./feedbackAnchor";

export type MascotBaseState = "idle" | "clicked";

export type MascotMotion =
	| "idle-still"
	| "idle-sleep"
	| "perk-up"
	| "listening-float"
	| "react-love"
	| "react-funny"
	| "react-shocked"
	| "react-sad"
	| "react-confused"
	| "react-slap";

export type MascotEffect =
	| "none"
	| "sleep-zzz"
	| "perk-bang"
	| "hearts"
	| "sweatdrop"
	| "slap-impact";

export type MascotFrame = {
	pose: string;
	motion: MascotMotion;
	effect?: MascotEffect;
	seq?: number;
};

export type MascotDirectorContext = {
	pastEmojis: readonly FeedbackEmoji[];
	signal: AbortSignal;
	show: (frame: Omit<MascotFrame, "seq">, durationMs?: number) => Promise<void>;
};

export type MascotConfig = {
	id: string;
	prompt?: string;
	sprites: Record<string, string>;
	idleFrame: MascotFrame;
	clickedFrame: MascotFrame;
	onOpen?: (ctx: MascotDirectorContext) => Promise<void>;
	onEmoji: (ctx: MascotDirectorContext, emoji: FeedbackEmoji) => Promise<void>;
	onNoteSent?: (ctx: MascotDirectorContext) => Promise<void>;
};

type GetMascotContext = {
	chapterKey: string;
	search: string;
};

type MascotModule = {
	getMascot?: unknown;
};

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null;
}

function isMascotFrameLike(value: unknown): value is MascotFrame {
	return isRecord(value) && typeof value.pose === "string" && typeof value.motion === "string";
}

function isSpriteMap(value: unknown): value is Record<string, string> {
	if (!isRecord(value)) return false;
	return Object.values(value).every((entry) => typeof entry === "string");
}

function isValidMascotConfig(value: unknown): value is MascotConfig {
	return (
		isRecord(value) &&
		typeof value.id === "string" &&
		value.id.length > 0 &&
		isSpriteMap(value.sprites) &&
		isMascotFrameLike(value.idleFrame) &&
		isMascotFrameLike(value.clickedFrame) &&
		typeof value.onEmoji === "function"
	);
}

const moduleCache = new Map<string, Promise<MascotModule>>();

function defaultImportModule(url: string): Promise<MascotModule> {
	return import(/* @vite-ignore */ url);
}

export async function loadExternalMascot(
	moduleUrl: string,
	ctx: GetMascotContext,
	importer: (url: string) => Promise<MascotModule> = defaultImportModule,
): Promise<MascotConfig | null> {
	try {
		let pending = moduleCache.get(moduleUrl);
		if (!pending) {
			pending = importer(moduleUrl);
			moduleCache.set(moduleUrl, pending);
		}
		const mod = await pending;
		if (typeof mod.getMascot !== "function") {
			return null;
		}
		const result: unknown = await mod.getMascot(ctx);
		if (!isValidMascotConfig(result)) {
			return null;
		}
		return { ...result, prompt: result.prompt ?? "Feedback" };
	} catch {
		moduleCache.delete(moduleUrl);
		return null;
	}
}

export function clearMascotModuleCache() {
	moduleCache.clear();
}
