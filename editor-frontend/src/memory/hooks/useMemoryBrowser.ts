import {
	readMemoriesAtChapterMemoryGroupsMemoryGroupIdChaptersChapterIdMemoriesGet,
	readMemoriesMemoryGroupsMemoryGroupIdMemoriesGet,
} from "@/api/endpoints/default/default";
import type { Memory, MemoryType } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { pageFromOffset, type Loadable, type Page } from "@/lib/loadable";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useCallback, useRef, useState } from "react";

export const MEMORY_PAGE_SIZE = 20;

interface MemoryQuery {
	fromAllChapters: boolean;
	memoryType: MemoryType | null;
	skip: number;
}

const INITIAL_QUERY: MemoryQuery = {
	fromAllChapters: false,
	memoryType: null,
	skip: 0,
};

/** Owns filtering and pagination for the View all memories panel. */
export function useMemoryBrowser(memoryGroupId: string, chapterId: string | null) {
	const [query, setQuery] = useState<MemoryQuery>(INITIAL_QUERY);
	const [memories, setMemories] = useState<Loadable<Page<Memory>>>({ status: "idle" });
	const request = useLatestRequest();
	const latestQueryRef = useRef<MemoryQuery>(INITIAL_QUERY);
	const lastPageRef = useRef<{ itemsLength: number; hasPrevious: boolean } | null>(null);

	const runQuery = useCallback(
		(nextQuery: MemoryQuery): Promise<void> => {
			latestQueryRef.current = nextQuery;
			setQuery(nextQuery);

			const targetChapterId = chapterId;
			if (!nextQuery.fromAllChapters && targetChapterId === null) {
				request.abort();
				setMemories({ status: "idle" });
				return Promise.resolve();
			}

			return request.run(async (signal) => {
				const params = {
					skip: nextQuery.skip,
					limit: MEMORY_PAGE_SIZE,
					memoryTypes: nextQuery.memoryType === null ? undefined : [nextQuery.memoryType],
				};
				setMemories({ status: "loading" });

				try {
					const response = nextQuery.fromAllChapters
						? await readMemoriesMemoryGroupsMemoryGroupIdMemoriesGet(
								memoryGroupId,
								params,
								{ signal },
							)
						: await readMemoriesAtChapterMemoryGroupsMemoryGroupIdChaptersChapterIdMemoriesGet(
								memoryGroupId,
								targetChapterId ?? "",
								params,
								{ signal },
							);
					if (signal.aborted) return;
					if (response.status !== 200) {
						setMemories({
							status: "error",
							message: apiErrorMessage(response.data, "Could not load memories."),
						});
						return;
					}
					const data = pageFromOffset(response.data, nextQuery.skip, MEMORY_PAGE_SIZE);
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
		[chapterId, memoryGroupId, request],
	);

	const loadMemories = useCallback(() => runQuery(query), [query, runQuery]);

	const reloadMemories = useCallback(() => {
		void runQuery(query);
	}, [query, runQuery]);

	const setFromAllChapters = useCallback(
		(fromAllChapters: boolean) => {
			void runQuery({ ...query, fromAllChapters, skip: 0 });
		},
		[query, runQuery],
	);

	const setMemoryType = useCallback(
		(memoryType: MemoryType | null) => {
			void runQuery({ ...query, memoryType, skip: 0 });
		},
		[query, runQuery],
	);

	const loadPreviousPage = useCallback(() => {
		if (memories.status !== "ready" || !memories.data.hasPrevious) return;
		void runQuery({ ...query, skip: Math.max(0, query.skip - MEMORY_PAGE_SIZE) });
	}, [memories, query, runQuery]);

	const loadNextPage = useCallback(() => {
		if (memories.status !== "ready" || !memories.data.hasNext) return;
		void runQuery({ ...query, skip: query.skip + MEMORY_PAGE_SIZE });
	}, [memories, query, runQuery]);

	const reloadMemoriesAfterDelete = useCallback(() => {
		const latestQuery = latestQueryRef.current;
		const lastPage = lastPageRef.current;
		const nextSkip =
			lastPage !== null && lastPage.itemsLength === 1 && lastPage.hasPrevious
				? Math.max(0, latestQuery.skip - MEMORY_PAGE_SIZE)
				: latestQuery.skip;
		void runQuery({ ...latestQuery, skip: nextSkip });
	}, [runQuery]);

	return {
		fromAllChapters: query.fromAllChapters,
		memoryType: query.memoryType,
		memories,
		loadMemories,
		reloadMemories,
		reloadMemoriesAfterDelete,
		setFromAllChapters,
		setMemoryType,
		loadPreviousPage,
		loadNextPage,
	};
}
