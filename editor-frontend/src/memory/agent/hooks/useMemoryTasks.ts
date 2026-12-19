import { readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet } from "@/api/endpoints/default/default";
import type { JobStatus, MemoryChapterTask } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { pageFromOffset, type Loadable, type Page } from "@/lib/loadable";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useCallback, useRef, useState } from "react";

const MEMORY_TASK_PAGE_SIZE = 20;

interface MemoryTaskQuery {
	skip: number;
	statusFilter: JobStatus | null;
}

const INITIAL_QUERY: MemoryTaskQuery = {
	skip: 0,
	statusFilter: null,
};

export function useMemoryTasks(memoryJobId: string) {
	const [query, setQuery] = useState<MemoryTaskQuery>(INITIAL_QUERY);
	const [tasks, setTasks] = useState<Loadable<Page<MemoryChapterTask>>>({ status: "idle" });
	const [refreshing, setRefreshing] = useState(false);
	const request = useLatestRequest();
	const latestQueryRef = useRef<MemoryTaskQuery>(INITIAL_QUERY);
	const lastPageRef = useRef<{ itemsLength: number; hasPrevious: boolean } | null>(null);

	const runQuery = useCallback(
		(nextQuery: MemoryTaskQuery, preserveData: boolean) => {
			latestQueryRef.current = nextQuery;
			setQuery(nextQuery);
			return request.run(async (signal, isLatest) => {
				const keepCurrentData = preserveData && tasks.status === "ready";
				if (keepCurrentData) setRefreshing(true);
				else {
					setRefreshing(false);
					setTasks({ status: "loading" });
				}

				try {
					const response = await readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet(
						memoryJobId,
						{
							skip: nextQuery.skip,
							limit: MEMORY_TASK_PAGE_SIZE,
							...(nextQuery.statusFilter === null
								? {}
								: { status: nextQuery.statusFilter }),
						},
						{ signal },
					);
					if (signal.aborted) return false;
					if (response.status !== 200) {
						setTasks({
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load chapter tasks.",
							),
						});
						return false;
					}

					const page = pageFromOffset(
						response.data,
						nextQuery.skip,
						MEMORY_TASK_PAGE_SIZE,
					);
					lastPageRef.current = {
						itemsLength: page.items.length,
						hasPrevious: page.hasPrevious,
					};
					setTasks({ status: "ready", data: page });
					return true;
				} catch (error) {
					if (!signal.aborted) {
						setTasks({ status: "error", message: requestErrorMessage(error) });
					}
					return false;
				} finally {
					if (isLatest()) {
						setRefreshing(false);
					}
				}
			});
		},
		[memoryJobId, request, tasks.status],
	);

	const loadTasks = useCallback(() => {
		return runQuery(latestQueryRef.current, false);
	}, [runQuery]);

	const reloadTasks = useCallback(() => {
		return runQuery(latestQueryRef.current, true);
	}, [runQuery]);

	const setStatusFilter = useCallback(
		(statusFilter: JobStatus | null) => {
			lastPageRef.current = null;
			return runQuery({ skip: 0, statusFilter }, false);
		},
		[runQuery],
	);

	const loadPreviousPage = useCallback(() => {
		const current = latestQueryRef.current;
		if (tasks.status !== "ready" || !tasks.data.hasPrevious) return;
		void runQuery(
			{ ...current, skip: Math.max(0, current.skip - MEMORY_TASK_PAGE_SIZE) },
			false,
		);
	}, [runQuery, tasks]);

	const loadNextPage = useCallback(() => {
		const current = latestQueryRef.current;
		if (tasks.status !== "ready" || !tasks.data.hasNext) return;
		void runQuery({ ...current, skip: current.skip + MEMORY_TASK_PAGE_SIZE }, false);
	}, [runQuery, tasks]);

	const reloadTasksAfterDelete = useCallback(() => {
		const current = latestQueryRef.current;
		const lastPage = lastPageRef.current;
		const nextSkip =
			lastPage !== null && lastPage.itemsLength === 1 && lastPage.hasPrevious
				? Math.max(0, current.skip - MEMORY_TASK_PAGE_SIZE)
				: current.skip;
		return runQuery({ ...current, skip: nextSkip }, true);
	}, [runQuery]);

	return {
		statusFilter: query.statusFilter,
		tasks,
		refreshing,
		loadTasks,
		reloadTasks,
		setStatusFilter,
		reloadTasksAfterDelete,
		loadPreviousPage,
		loadNextPage,
	};
}
