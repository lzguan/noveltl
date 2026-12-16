import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { readAllLanguagesLanguagesGet } from "@/api/endpoints/default/default";
import type { Language } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import type { Loadable } from "@/lib/loadable";

type LanguagesContextValue = {
	languages: Loadable<readonly Language[]>;
	reloadLanguages: () => Promise<void>;
};

const LanguagesContext = createContext<LanguagesContextValue | null>(null);

export function LanguagesProvider({ children }: { children: ReactNode }) {
	const [languages, setLanguages] = useState<Loadable<readonly Language[]>>({
		status: "loading",
	});
	const request = useLatestRequest();

	const reloadLanguages = useCallback(
		() =>
			request.run(async (signal) => {
				setLanguages({ status: "loading" });
				try {
					const response = await readAllLanguagesLanguagesGet({ signal });
					if (signal.aborted) return;
					if (response.status === 200) {
						setLanguages({ status: "ready", data: response.data });
					} else {
						setLanguages({
							status: "error",
							message: apiErrorMessage(response.data, "Could not load languages."),
						});
					}
				} catch (error: unknown) {
					if (!signal.aborted) {
						setLanguages({ status: "error", message: requestErrorMessage(error) });
					}
				}
			}),
		[request],
	);

	useLoadEffect(reloadLanguages);

	const value = useMemo(() => ({ languages, reloadLanguages }), [languages, reloadLanguages]);

	return <LanguagesContext.Provider value={value}>{children}</LanguagesContext.Provider>;
}

export function useLanguages() {
	const context = useContext(LanguagesContext);
	if (context === null) {
		throw new Error("useLanguages must be used inside LanguagesProvider.");
	}
	return context;
}
