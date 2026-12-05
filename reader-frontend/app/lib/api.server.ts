import { data } from "react-router";
import { BackendError, BackendUnavailableError } from "../api/backend-fetch";
export {
	getNovel,
	getNovelChapter as getChapter,
	listNovelChapters as listChapters,
	listNovels,
} from "../api/endpoints/public/public";

export function notFound(message = "Not found"): never {
	throw data(message, { status: 404 });
}

export function toRouteError(error: unknown): never {
	if (error instanceof BackendError) {
		if (error.status === 404 || error.status === 422 || error.status === 401) {
			notFound();
		}
		console.error(error);
		throw data("The server rejected the request.", { status: 502 });
	}
	if (error instanceof BackendUnavailableError) {
		console.error(error);
		throw data("The server is unavailable. Please try again shortly.", {
			status: 503,
		});
	}
	throw error;
}
