import { Effect } from "effect";
import type { NovelGetters, SubscriberFn, TriggerEvent } from "../controller/types/controllerTypes";
import type { KeyedRequestEvent } from "../controller/types/requestTypes";

export type EditorErrorSeverity = "recoverable" | "unrecoverable";

export type EditorError = {
	dedupeKey: string;
	severity: EditorErrorSeverity;
	title: string;
	description: string;
};

export interface ErrorManager {
	handleTriggerEvent: SubscriberFn<NovelGetters, TriggerEvent>;
	logError: (error: unknown) => void;
}

const SUPPRESSED_ERROR_TAGS = new Set(["LoadingException", "AlreadyOpenException"]);

const REQUEST_TITLES: Record<KeyedRequestEvent["variant"], string> = {
	textOp: "Failed to save chapter text",
	labelOp: "Failed to save label changes",
	addLabelData: "Failed to save label changes",
	addChapter: "Failed to create chapter",
	addLabelGroup: "Failed to create label group",
	openChapter: "Failed to open chapter",
	reloadGroup: "Failed to reload labels",
	closeChapter: "Failed to close chapter",
};

function getErrorTag(error: unknown): string | null {
	if (typeof error !== "object" || error === null || !("_tag" in error)) return null;
	return typeof error._tag === "string" ? error._tag : null;
}

function getFatalHttpStatus(error: unknown): number | null {
	if (typeof error !== "object" || error === null || !("orig" in error)) return null;
	const orig = error.orig;
	if (
		typeof orig === "object" &&
		orig !== null &&
		"status" in orig &&
		typeof orig.status === "number"
	) {
		return orig.status;
	}
	return null;
}

function getErrorDetailMessage(error: unknown): string | null {
	if (typeof error === "object" && error !== null && "cause" in error) {
		const cause = error.cause;
		if (
			typeof cause === "object" &&
			cause !== null &&
			"message" in cause &&
			typeof cause.message === "string" &&
			cause.message.trim().length > 0
		) {
			return cause.message.trim();
		}
	}
	if (
		error instanceof Error &&
		typeof error.message === "string" &&
		error.message.trim().length > 0 &&
		error.message !== "An unknown error occurred"
	) {
		return error.message.trim();
	}
	return null;
}

function formatRequestDescription(severity: EditorErrorSeverity, error: unknown): string {
	const tag = getErrorTag(error);
	const status = getFatalHttpStatus(error);

	if (severity === "unrecoverable") {
		if (tag === "ConnectionException") {
			return "Could not reach the server. Your recent changes may not be saved — reload once reconnected to resync.";
		}
		if (tag === "TimeoutError") {
			return "The server took too long to respond, so it is unclear whether your changes were saved. Reload to resync.";
		}
		if (status === 401) {
			return "Your session may have expired. Sign in again and reload to avoid losing work.";
		}
		if (status === 403) {
			return "You don't have permission to edit this novel. Reload to discard unsaved local changes.";
		}
		return "Your local copy may be out of sync with the server. Reload before continuing.";
	}

	if (tag === "ConnectionException") {
		return "Could not reach the server. Check your connection and try again.";
	}
	if (tag === "TimeoutError") {
		return "The request timed out. Please try again.";
	}
	if (status === 401) {
		return "Your session may have expired. Please sign in again.";
	}
	if (status === 403) {
		return "You don't have permission to access this content.";
	}
	return "Something went wrong on the server. Please try again.";
}

function classifyRequestError(request: KeyedRequestEvent, error: unknown): EditorError | null {
	if (request.variant === "closeChapter") return null;

	const tag = getErrorTag(error);
	if (tag !== null && SUPPRESSED_ERROR_TAGS.has(tag)) return null;

	const severity: EditorErrorSeverity = request.active ? "unrecoverable" : "recoverable";
	return {
		dedupeKey: `request:${request.variant}:${tag ?? "unknown"}`,
		severity,
		title: REQUEST_TITLES[request.variant],
		description: formatRequestDescription(severity, error),
	};
}

function classifyDataManagerError(error: unknown): EditorError | null {
	const tag = getErrorTag(error);
	if (tag !== null && SUPPRESSED_ERROR_TAGS.has(tag)) return null;

	if (tag === "DuplicateChapterNumException") {
		return {
			dedupeKey: "dm:DuplicateChapterNumException",
			severity: "recoverable",
			title: "Chapter number already exists",
			description: "Choose a different chapter number and try again.",
		};
	}

	if (tag === "FatalException") {
		return {
			dedupeKey: "dm:FatalException",
			severity: "unrecoverable",
			title: "Editor sync error",
			description:
				"The editor encountered an unrecoverable error. Reload the page to resync.",
		};
	}

	if (tag === "NotFoundException") {
		return {
			dedupeKey: "dm:NotFoundException",
			severity: "recoverable",
			title: "Item not found",
			description: "The requested chapter or label could not be found.",
		};
	}

	const detail = getErrorDetailMessage(error);
	if (detail !== null) {
		if (/^Chapter .+ is not loaded$/i.test(detail) || detail === "Chapter is destroyed") {
			return {
				dedupeKey: "dm:chapterNotLoaded",
				severity: "recoverable",
				title: "Chapter is not open",
				description: "Reopen the chapter and try again.",
			};
		}
		return {
			dedupeKey: `dm:${detail}`,
			severity: "recoverable",
			title: "Action could not be completed",
			description: detail,
		};
	}

	return {
		dedupeKey: `dm:${tag ?? "unknown"}`,
		severity: "recoverable",
		title: "Action could not be completed",
		description: "Please try again.",
	};
}

function classifyUnhandledError(error: unknown): EditorError | null {
	const tag = getErrorTag(error);
	if (tag !== null && SUPPRESSED_ERROR_TAGS.has(tag)) return null;

	return {
		dedupeKey: `unhandled:${tag ?? "error"}`,
		severity: "unrecoverable",
		title: "Unexpected editor error",
		description: "An unexpected error occurred in the editor. Reload the page to resync.",
	};
}

function logToConsole(error: unknown) {
	const message = getErrorDetailMessage(error) ?? String(error);
	console.error("[errorManager]", message);
	console.dir(error);
}

export function createErrorManager({
	onError,
}: {
	onError: (error: EditorError) => void;
}): ErrorManager {
	const emit = (notification: EditorError | null) => {
		if (notification !== null) {
			onError(notification);
		}
	};

	const logError = (error: unknown) => {
		logToConsole(error);
		emit(classifyUnhandledError(error));
	};

	const handleTriggerEvent: SubscriberFn<NovelGetters, TriggerEvent> = (_getters, event) =>
		Effect.sync(() => {
			if (event.eventType !== "errorOccured") return;
			if (event.from === "dataManager") {
				logToConsole(event.error);
				emit(classifyDataManagerError(event.error));
			} else {
				for (const entry of event.data) {
					logToConsole(entry.error);
					emit(classifyRequestError(entry.request, entry.error));
				}
			}
		});

	return {
		handleTriggerEvent,
		logError,
	};
}
