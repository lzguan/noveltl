import { readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet } from "@/api/endpoints/default/default";
import type { GlossaryMemory, TermTranslationRead } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { pageFromOffset, type Loadable, type Page } from "@/lib/loadable";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useCallback, useRef, useState } from "react";

export const TERM_MEMORY_PAGE_SIZE = 10;

export function useTermMemories(memoryGroupId: string, termId: string, chapterId: string | null) {
	const [skip, setSkip] = useState(0);
	const [memories, setMemories] = useState<Loadable<Page<GlossaryMemory>>>({ status: "idle" });
	const request = useLatestRequest();
	const skipRef = useRef(0);
	const lastPageRef = useRef<{ itemsLength: number; hasPrevious: boolean } | null>(null);

	const loadPage = useCallback(
		(nextSkip: number) => {
			skipRef.current = nextSkip;
			setSkip(nextSkip);

			return request.run(async (signal) => {
				setMemories({ status: "loading" });

				try {
					const response =
						await readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet(
							memoryGroupId,
							termId,
							{
								skip: nextSkip,
								limit: TERM_MEMORY_PAGE_SIZE,
								chapterId: chapterId ?? undefined,
							},
							{ signal },
						);
					if (signal.aborted) return;
					if (response.status !== 200) {
						setMemories({
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load term memories.",
							),
						});
						return;
					}
					const data = pageFromOffset(response.data, nextSkip, TERM_MEMORY_PAGE_SIZE);
					lastPageRef.current = {
						itemsLength: data.items.length,
						hasPrevious: data.hasPrevious,
					};
					setMemories({ status: "ready", data });
				} catch (error: unknown) {
					if (!signal.aborted) {
						setMemories({ status: "error", message: requestErrorMessage(error) });
					}
				}
			});
		},
		[chapterId, memoryGroupId, request, termId],
	);

	const loadMemories = useCallback(() => loadPage(skip), [loadPage, skip]);

	const loadPreviousPage = useCallback(() => {
		if (memories.status !== "ready" || !memories.data.hasPrevious) return;
		void loadPage(Math.max(0, skip - TERM_MEMORY_PAGE_SIZE));
	}, [loadPage, memories, skip]);

	const loadNextPage = useCallback(() => {
		if (memories.status !== "ready" || !memories.data.hasNext) return;
		void loadPage(skip + TERM_MEMORY_PAGE_SIZE);
	}, [loadPage, memories, skip]);

	const reloadMemoriesAfterDelete = useCallback(() => {
		const lastPage = lastPageRef.current;
		const currentSkip = skipRef.current;
		const nextSkip =
			lastPage !== null && lastPage.itemsLength === 1 && lastPage.hasPrevious
				? Math.max(0, currentSkip - TERM_MEMORY_PAGE_SIZE)
				: currentSkip;
		void loadPage(nextSkip);
	}, [loadPage]);

	const updateTermTranslation = useCallback(
		(targetTermId: string, translation: TermTranslationRead | null) => {
			setMemories((current) =>
				current.status === "ready"
					? {
							status: "ready",
							data: {
								...current.data,
								items: current.data.items.map((item) => ({
									...item,
									terms: item.terms.map((linkedTerm) =>
										linkedTerm.termId === targetTermId
											? { ...linkedTerm, translation }
											: linkedTerm,
									),
								})),
							},
						}
					: current,
			);
		},
		[],
	);

	return {
		memories,
		loadMemories,
		reloadMemories: loadMemories,
		reloadMemoriesAfterDelete,
		loadPreviousPage,
		loadNextPage,
		updateTermTranslation,
	};
}
