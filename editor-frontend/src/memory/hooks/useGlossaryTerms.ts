import { readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet } from "@/api/endpoints/default/default";
import type { GlossaryTermSummary, TermTranslationRead } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { pageFromOffset, type Loadable, type Page } from "@/lib/loadable";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useCallback, useRef, useState } from "react";

export const GLOSSARY_TERM_PAGE_SIZE = 20;

interface GlossaryTermQuery {
	search: string;
	skip: number;
}

const INITIAL_QUERY: GlossaryTermQuery = {
	search: "",
	skip: 0,
};

export function useGlossaryTerms(
	memoryGroupId: string,
	chapterId: string | null,
	{
		allChapters = false,
	}: {
		allChapters?: boolean;
	} = {},
) {
	const [query, setQuery] = useState<GlossaryTermQuery>(INITIAL_QUERY);
	const [terms, setTerms] = useState<Loadable<Page<GlossaryTermSummary>>>({ status: "idle" });
	const request = useLatestRequest();
	const latestQueryRef = useRef<GlossaryTermQuery>(INITIAL_QUERY);
	const lastPageRef = useRef<{ itemsLength: number; hasPrevious: boolean } | null>(null);

	const runQuery = useCallback(
		(nextQuery: GlossaryTermQuery): Promise<void> => {
			latestQueryRef.current = nextQuery;
			setQuery(nextQuery);

			if (!allChapters && chapterId === null) {
				request.abort();
				setTerms({ status: "idle" });
				return Promise.resolve();
			}

			return request.run(async (signal) => {
				setTerms({ status: "loading" });

				try {
					const response =
						await readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet(
							memoryGroupId,
							{
								skip: nextQuery.skip,
								limit: GLOSSARY_TERM_PAGE_SIZE,
								chapterId: allChapters ? undefined : chapterId,
								search: nextQuery.search === "" ? undefined : nextQuery.search,
							},
							{ signal },
						);
					if (signal.aborted) return;
					if (response.status !== 200) {
						setTerms({
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load glossary terms.",
							),
						});
						return;
					}
					const data = pageFromOffset(
						response.data,
						nextQuery.skip,
						GLOSSARY_TERM_PAGE_SIZE,
					);
					lastPageRef.current = {
						itemsLength: data.items.length,
						hasPrevious: data.hasPrevious,
					};
					setTerms({ status: "ready", data });
				} catch (error: unknown) {
					if (!signal.aborted) {
						setTerms({ status: "error", message: requestErrorMessage(error) });
					}
				}
			});
		},
		[allChapters, chapterId, memoryGroupId, request],
	);

	const loadTerms = useCallback(() => runQuery(query), [query, runQuery]);

	const reloadTerms = useCallback(() => {
		void runQuery(query);
	}, [query, runQuery]);

	const setSearch = useCallback(
		(search: string) => {
			void runQuery({ ...query, search, skip: 0 });
		},
		[query, runQuery],
	);

	const loadPreviousPage = useCallback(() => {
		if (terms.status !== "ready" || !terms.data.hasPrevious) return;
		void runQuery({ ...query, skip: Math.max(0, query.skip - GLOSSARY_TERM_PAGE_SIZE) });
	}, [query, runQuery, terms]);

	const loadNextPage = useCallback(() => {
		if (terms.status !== "ready" || !terms.data.hasNext) return;
		void runQuery({ ...query, skip: query.skip + GLOSSARY_TERM_PAGE_SIZE });
	}, [query, runQuery, terms]);

	const reloadTermsAfterDelete = useCallback(() => {
		const latestQuery = latestQueryRef.current;
		const lastPage = lastPageRef.current;
		const nextSkip =
			lastPage !== null && lastPage.itemsLength === 1 && lastPage.hasPrevious
				? Math.max(0, latestQuery.skip - GLOSSARY_TERM_PAGE_SIZE)
				: latestQuery.skip;
		void runQuery({ ...latestQuery, skip: nextSkip });
	}, [runQuery]);

	const translationSaved = useCallback((translation: TermTranslationRead) => {
		setTerms((current) =>
			current.status === "ready"
				? {
						status: "ready",
						data: {
							...current.data,
							items: current.data.items.map((item) =>
								item.termId === translation.termId
									? { ...item, translation }
									: item,
							),
						},
					}
				: current,
		);
	}, []);

	const translationDeleted = useCallback((termId: string) => {
		setTerms((current) =>
			current.status === "ready"
				? {
						status: "ready",
						data: {
							...current.data,
							items: current.data.items.map((item) =>
								item.termId === termId ? { ...item, translation: null } : item,
							),
						},
					}
				: current,
		);
	}, []);

	return {
		search: query.search,
		terms,
		translationSaved,
		translationDeleted,
		loadTerms,
		reloadTerms,
		reloadTermsAfterDelete,
		setSearch,
		loadPreviousPage,
		loadNextPage,
	};
}
