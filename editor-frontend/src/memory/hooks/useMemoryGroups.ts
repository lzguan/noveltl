import { readMemoryGroupsMemoryGroupsGet } from "@/api/endpoints/default/default";
import type { MemoryGroup } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import type { Loadable } from "@/lib/loadable";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useCallback, useMemo, useState } from "react";

/** Owns lazy loading, selection, and insertion for a novel's memory groups. */
export function useMemoryGroups(novelId: string) {
	const [groups, setGroups] = useState<Loadable<readonly MemoryGroup[]>>({ status: "idle" });
	const [selectedGroupId, setSelectedGroupId] = useState<string | null>(null);
	const request = useLatestRequest();

	const loadGroups = useCallback(
		() =>
			request.run(async (signal) => {
				setGroups({ status: "loading" });

				try {
					const response = await readMemoryGroupsMemoryGroupsGet({ novelId }, { signal });
					if (signal.aborted) return;
					if (response.status !== 200) {
						setGroups({
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load memory groups.",
							),
						});
						return;
					}

					setGroups({ status: "ready", data: response.data });
					setSelectedGroupId((current) =>
						current !== null &&
						response.data.some((group) => group.memoryGroupId === current)
							? current
							: (response.data[0]?.memoryGroupId ?? null),
					);
				} catch (error: unknown) {
					if (!signal.aborted) {
						setGroups({ status: "error", message: requestErrorMessage(error) });
					}
				}
			}),
		[novelId, request],
	);

	const reloadGroups = useCallback(() => {
		void loadGroups();
	}, [loadGroups]);

	const selectGroup = useCallback((memoryGroupId: string) => {
		setSelectedGroupId(memoryGroupId);
	}, []);

	const addAndSelectGroup = useCallback((group: MemoryGroup) => {
		setGroups((current) => ({
			status: "ready",
			data:
				current.status === "ready"
					? [
							...current.data.filter(
								(existing) => existing.memoryGroupId !== group.memoryGroupId,
							),
							group,
						]
					: [group],
		}));
		setSelectedGroupId(group.memoryGroupId);
	}, []);

	return useMemo(
		() => ({
			groups,
			selectedGroupId,
			loadGroups,
			reloadGroups,
			selectGroup,
			addAndSelectGroup,
		}),
		[groups, selectedGroupId, loadGroups, reloadGroups, selectGroup, addAndSelectGroup],
	);
}
