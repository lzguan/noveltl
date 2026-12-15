import { useCallback, useState } from "react";
import { readAutolabelModelsAutoLabelModelsGet } from "@/api/endpoints/default/default";
import type { NerCatalogAvailabilityReason, NerModelCatalogEntry } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";

export type AutoLabelModelsState =
	| { readonly status: "idle" }
	| { readonly status: "loading" }
	| { readonly status: "ready"; readonly models: readonly NerModelCatalogEntry[] }
	| { readonly status: "unavailable"; readonly reason: NerCatalogAvailabilityReason }
	| { readonly status: "error"; readonly message: string };

export function useAutoLabelModels() {
	const [state, setState] = useState<AutoLabelModelsState>({ status: "idle" });
	const request = useLatestRequest();

	const load = useCallback(
		() =>
			request.run(async (signal) => {
				setState({ status: "loading" });

				try {
					const resp = await readAutolabelModelsAutoLabelModelsGet({ signal });
					if (signal.aborted) return;
					if (resp.status !== 200) {
						setState({
							status: "error",
							message: apiErrorMessage(resp.data, "Could not load autolabel models."),
						});
						return;
					}
					if (!resp.data.available) {
						setState({
							status: "unavailable",
							reason: resp.data.reason ?? "unreachable",
						});
						return;
					}
					setState({
						status: "ready",
						models: resp.data.models ?? [],
					});
				} catch (error) {
					if (signal.aborted) return;
					setState({
						status: "error",
						message: requestErrorMessage(error),
					});
				}
			}),
		[request],
	);

	return { state, load };
}
