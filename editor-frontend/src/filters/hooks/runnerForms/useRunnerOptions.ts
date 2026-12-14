import { readLabelGroupsLabelGroupsGet } from "@/api/endpoints/default/default";
import {
	readFunctionsFiltersFunctionsGet,
	readWorkflowsFiltersWorkflowsGet,
} from "@/api/endpoints/filters/filters";
import type { FunctionDefinitionMeta, LabelGroup, WorkflowSummary } from "@/api/models";
import { useState } from "react";
import { apiErrorMessage, requestErrorMessage } from "../../../lib/apiErrors";
import type { Loadable } from "../../../lib/loadable";
import { useLatestRequest } from "../../../lib/hooks/useLatestRequest";
import { useLoadEffect } from "../../../lib/hooks/useLoadEffect";

export async function fetchCompletedWorkflowOptions(
	novelId: string,
	keyword: string,
	signal: AbortSignal,
): Promise<readonly WorkflowSummary[]> {
	const response = await readWorkflowsFiltersWorkflowsGet(
		{ novelId, status: "complete", search: keyword || undefined, limit: 100 },
		{ signal },
	);
	if (response.status !== 200) {
		throw new Error(apiErrorMessage(response.data, "Could not load completed workflows."));
	}
	return response.data;
}

export async function fetchFunctionDefinitionOptions(
	keyword: string,
	signal: AbortSignal,
): Promise<readonly FunctionDefinitionMeta[]> {
	const response = await readFunctionsFiltersFunctionsGet(
		{ search: keyword || undefined, limit: 100 },
		{ signal },
	);
	if (response.status !== 200) {
		throw new Error(apiErrorMessage(response.data, "Could not load function definitions."));
	}
	return response.data;
}

export function useLabelGroupOptions(novelId: string) {
	const [labelGroups, setLabelGroups] = useState<Loadable<readonly LabelGroup[]>>({
		status: "idle",
	});
	const request = useLatestRequest();

	useLoadEffect(() =>
		request.run(async (signal) => {
			setLabelGroups({ status: "loading" });
			try {
				const response = await readLabelGroupsLabelGroupsGet({ novelId }, { signal });
				if (signal.aborted) return;
				if (response.status === 200) {
					setLabelGroups({ status: "ready", data: response.data });
				} else {
					setLabelGroups({
						status: "error",
						message: apiErrorMessage(response.data, "Could not load label groups."),
					});
				}
			} catch (error: unknown) {
				if (!signal.aborted)
					setLabelGroups({ status: "error", message: requestErrorMessage(error) });
			}
		}),
	);

	return labelGroups;
}
