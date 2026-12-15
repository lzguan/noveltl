import {
	readGroupingFiltersGroupingsGroupingIdGet,
	readWorkflowFiltersWorkflowsWorkflowIdGet,
	readWorkflowGroupingsFiltersWorkflowsWorkflowIdGroupingsGet,
	readWorkflowsFiltersWorkflowsGet,
} from "@/api/endpoints/filters/filters";
import type { GroupingResponse, WorkflowResponse, WorkflowSummary } from "@/api/models";
import { useCallback, useState } from "react";
import type { Loadable } from "../../lib/loadable";
import { useLatestRequest } from "../../lib/hooks/useLatestRequest";
import { useLoadEffect } from "../../lib/hooks/useLoadEffect";
import { errorMessage, requestError } from "./workflowViewerUtils";

export interface WorkflowSelectionState {
	workflows: Loadable<readonly WorkflowSummary[]>;
	searchText: string;
	activeWorkflowId: string | null;
	activeWorkflow: Loadable<WorkflowResponse>;
	availableGroupings: Loadable<readonly GroupingResponse[]>;
	setWorkflowSearchText: (searchText: string) => void;
	selectWorkflow: (workflowId: string) => void;
	refreshWorkflowList: () => void;
}

export function useWorkflowSelection(novelId: string): WorkflowSelectionState {
	const [workflows, setWorkflows] = useState<Loadable<readonly WorkflowSummary[]>>({
		status: "loading",
	});
	const [searchText, setSearchText] = useState("");
	const [activeWorkflowId, setActiveWorkflowId] = useState<string | null>(null);
	const [activeWorkflow, setActiveWorkflow] = useState<Loadable<WorkflowResponse>>({
		status: "idle",
	});
	const [availableGroupings, setAvailableGroupings] = useState<
		Loadable<readonly GroupingResponse[]>
	>({ status: "idle" });
	const listRequest = useLatestRequest();
	const workflowRequest = useLatestRequest();

	const loadWorkflowList = useCallback(
		() =>
			listRequest.run(async (signal) => {
				setWorkflows({ status: "loading" });

				try {
					const response = await readWorkflowsFiltersWorkflowsGet(
						{ novelId, limit: 100 },
						{ signal },
					);
					if (signal.aborted) return;
					if (response.status === 200) {
						setWorkflows({ status: "ready", data: response.data });
					} else {
						setWorkflows({
							status: "error",
							message: requestError("Loading workflows", response.status),
						});
					}
				} catch (error: unknown) {
					if (!signal.aborted) {
						setWorkflows({ status: "error", message: errorMessage(error) });
					}
				}
			}),
		[listRequest, novelId],
	);

	useLoadEffect(loadWorkflowList);

	const refreshWorkflowList = useCallback(() => {
		void loadWorkflowList();
	}, [loadWorkflowList]);

	const selectWorkflow = useCallback(
		(workflowId: string) => {
			setActiveWorkflowId(workflowId);
			setActiveWorkflow({ status: "loading" });
			setAvailableGroupings({ status: "loading" });

			void workflowRequest.run(async (signal) => {
				try {
					const workflowResponse = await readWorkflowFiltersWorkflowsWorkflowIdGet(
						workflowId,
						{ signal },
					);
					if (workflowResponse.status !== 200)
						throw new Error(requestError("Loading workflow", workflowResponse.status));
					if (!signal.aborted)
						setActiveWorkflow({ status: "ready", data: workflowResponse.data });

					const groupingList =
						await readWorkflowGroupingsFiltersWorkflowsWorkflowIdGroupingsGet(
							workflowId,
							{ limit: 100 },
							{ signal },
						);
					if (groupingList.status !== 200)
						throw new Error(requestError("Loading groupings", groupingList.status));
					const groupingResponses = await Promise.all(
						groupingList.data.map((grouping) =>
							readGroupingFiltersGroupingsGroupingIdGet(grouping.groupingId, {
								signal,
							}),
						),
					);
					const groupings: GroupingResponse[] = [];
					for (const response of groupingResponses) {
						if (response.status !== 200)
							throw new Error(requestError("Loading a grouping", response.status));
						groupings.push(response.data);
					}
					if (!signal.aborted)
						setAvailableGroupings({ status: "ready", data: groupings });
				} catch (error: unknown) {
					if (signal.aborted) return;
					const message = errorMessage(error);
					setActiveWorkflow((current) =>
						current.status === "loading" ? { status: "error", message } : current,
					);
					setAvailableGroupings({ status: "error", message });
				}
			});
		},
		[workflowRequest],
	);

	return {
		workflows,
		searchText,
		activeWorkflowId,
		activeWorkflow,
		availableGroupings,
		setWorkflowSearchText: setSearchText,
		selectWorkflow,
		refreshWorkflowList,
	};
}
