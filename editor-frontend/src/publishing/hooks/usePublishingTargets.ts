import { useCallback, useState } from "react";
import { readPublishingTargetsPublishingTargetsGet } from "@/api/endpoints/publishing/publishing";
import type { PublishingTargetRead } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";

export function usePublishingTargets() {
	const [targets, setTargets] = useState<PublishingTargetRead[]>([]);
	const [error, setError] = useState<string | null>(null);
	const [loading, setLoading] = useState(true);
	const request = useLatestRequest();

	const loadTargets = useCallback(
		() =>
			request.run(async (signal, isLatest) => {
				setLoading(true);
				try {
					const resp = await readPublishingTargetsPublishingTargetsGet({ signal });
					if (signal.aborted) return;
					if (resp.status !== 200) {
						setError(apiErrorMessage(resp.data, "Could not load publishing targets."));
						return;
					}
					setTargets(resp.data);
					setError(null);
				} catch (err: unknown) {
					if (!signal.aborted) {
						setError(requestErrorMessage(err));
					}
				} finally {
					if (isLatest()) {
						setLoading(false);
					}
				}
			}),
		[request],
	);

	useLoadEffect(loadTargets);

	const retry = useCallback(() => {
		void loadTargets();
	}, [loadTargets]);

	return {
		targets,
		setTargets,
		error,
		setError,
		loading,
		retry,
	};
}
