import { useEffect, useMemo, useState } from "react";
import { readAutolabelByIdAutoLabelsAutoLabelIdGet } from "@/api/endpoints/default/default";
import type { LabelBase } from "@/api/models";
import type { SelectedAutoLabelRun } from "@/autolabels/runs/autoLabelRunsState";
import { labelsToUtf16 } from "@/edit/utils/textPositions";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";

export type AutoLabelPreview = readonly LabelBase[];

export type AutoLabelPreviewTarget = {
	readonly chapterId: string;
	readonly chapterContentId: string;
	readonly text: string;
};

export function useAutoLabelPreview(
	selectedRun: SelectedAutoLabelRun,
	target: AutoLabelPreviewTarget | null,
) {
	const [cache, setCache] = useState<ReadonlyMap<string, readonly LabelBase[]>>(() => new Map());
	const [failedId, setFailedId] = useState<string | null>(null);
	const [prevRunId, setPrevRunId] = useState<string | null>(selectedRun.runId);
	const previewRequest = useLatestRequest();

	if (prevRunId !== selectedRun.runId) {
		setPrevRunId(selectedRun.runId);
		if (failedId !== null) setFailedId(null);
	}

	const matchingAutoLabelId = useMemo(() => {
		if (target === null || selectedRun.runId === null || selectedRun.status !== "ready") {
			return null;
		}
		const matching = selectedRun.autolabels.find(
			(al) =>
				al.chapterId === target.chapterId &&
				al.autoLabelMeta.chapterContentId === target.chapterContentId &&
				al.autoLabelMeta.autoLabelStatus === "done",
		);
		return matching?.autoLabelMeta.autoLabelId ?? null;
	}, [target, selectedRun]);

	const cachedLabels = matchingAutoLabelId !== null ? cache.get(matchingAutoLabelId) : undefined;
	const needsFetch =
		matchingAutoLabelId !== null &&
		cachedLabels === undefined &&
		failedId !== matchingAutoLabelId;

	useEffect(() => {
		if (!needsFetch || matchingAutoLabelId === null) return;
		const autoLabelId = matchingAutoLabelId;

		void previewRequest.run(async (signal) => {
			try {
				const resp = await readAutolabelByIdAutoLabelsAutoLabelIdGet(autoLabelId, {
					signal,
				});
				if (signal.aborted) return;
				if (resp.status !== 200) {
					setFailedId(autoLabelId);
					return;
				}
				const labels = resp.data.autoLabelData ? [...resp.data.autoLabelData] : [];
				setCache((prev) => {
					const next = new Map(prev);
					next.set(autoLabelId, labels);
					return next;
				});
			} catch (err: unknown) {
				if (signal.aborted) return;
				setFailedId(autoLabelId);
				console.error("Failed to load autolabel preview data:", err);
			}
		});

		return previewRequest.abort;
	}, [needsFetch, matchingAutoLabelId, previewRequest]);

	const preview = useMemo<AutoLabelPreview | null>(() => {
		if (target === null || cachedLabels === undefined) return null;
		return labelsToUtf16(target.text, cachedLabels);
	}, [target, cachedLabels]);

	const loading =
		(target !== null && selectedRun.runId !== null && selectedRun.status === "loading") ||
		needsFetch;

	return {
		loading,
		preview,
	};
}
