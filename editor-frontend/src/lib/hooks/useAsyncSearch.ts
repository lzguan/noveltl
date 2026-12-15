import { useEffect, useState } from "react";
import type { Loadable } from "../loadable";
import { requestErrorMessage } from "../apiErrors";
import { useLatestRequest } from "./useLatestRequest";

export const ASYNC_SEARCH_DEBOUNCE_MS = 250;

export type AsyncSearchFetcher<T> = (keyword: string, signal: AbortSignal) => Promise<readonly T[]>;

export interface AsyncSearchState<T> {
	keyword: string;
	results: Loadable<readonly T[]>;
	setSearchKeyword: (keyword: string) => void;
}

export function useAsyncSearch<T>(
	fetchResults: AsyncSearchFetcher<T>,
	enabled = true,
): AsyncSearchState<T> {
	const [keyword, setKeyword] = useState("");
	const normalizedKeyword = keyword.trim();
	const [completedSearch, setCompletedSearch] = useState<{
		fetchResults: AsyncSearchFetcher<T>;
		keyword: string;
		result: { status: "ready"; data: readonly T[] } | { status: "error"; message: string };
	} | null>(null);

	const isCompleted =
		completedSearch?.fetchResults === fetchResults &&
		completedSearch.keyword === normalizedKeyword;

	const request = useLatestRequest();

	useEffect(() => {
		if (!enabled || isCompleted) return;

		const timeout = window.setTimeout(() => {
			void request.run(async (signal) => {
				try {
					const items = await fetchResults(normalizedKeyword, signal);
					if (!signal.aborted) {
						setCompletedSearch({
							fetchResults,
							keyword: normalizedKeyword,
							result: { status: "ready", data: items },
						});
					}
				} catch (error: unknown) {
					if (!signal.aborted) {
						setCompletedSearch({
							fetchResults,
							keyword: normalizedKeyword,
							result: { status: "error", message: requestErrorMessage(error) },
						});
					}
				}
			});
		}, ASYNC_SEARCH_DEBOUNCE_MS);

		return () => {
			window.clearTimeout(timeout);
			request.abort();
		};
	}, [enabled, fetchResults, isCompleted, normalizedKeyword, request]);

	const results: Loadable<readonly T[]> = !enabled
		? { status: "idle" }
		: isCompleted
			? completedSearch.result
			: { status: "loading" };

	return { keyword, results, setSearchKeyword: setKeyword };
}
