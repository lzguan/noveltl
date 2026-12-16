import { useCallback, useEffect, useState } from "react";

export type ThemePreference = "light" | "dark" | "system";

const THEME_STORAGE_KEY = "noveltl-editor-theme";

function isThemePreference(value: string | null): value is ThemePreference {
	return value === "light" || value === "dark" || value === "system";
}

function readThemePreference(): ThemePreference {
	try {
		const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
		return isThemePreference(stored) ? stored : "system";
	} catch {
		return "system";
	}
}

function applyThemePreference(preference: ThemePreference) {
	const prefersDark =
		typeof window.matchMedia === "function" &&
		window.matchMedia("(prefers-color-scheme: dark)").matches;
	const isDark = preference === "dark" || (preference === "system" && prefersDark);
	document.documentElement.classList.toggle("dark", isDark);
	document.documentElement.style.colorScheme = isDark ? "dark" : "light";
}

export function useTheme() {
	const [theme, setThemeState] = useState<ThemePreference>(readThemePreference);

	const setTheme = useCallback((next: ThemePreference) => {
		setThemeState(next);
		try {
			window.localStorage.setItem(THEME_STORAGE_KEY, next);
		} catch {
			// Ignore storage errors (e.g. private browsing).
		}
		applyThemePreference(next);
	}, []);

	useEffect(() => {
		applyThemePreference(theme);
		if (theme !== "system" || typeof window.matchMedia !== "function") return;

		const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
		const handleChange = () => applyThemePreference("system");
		mediaQuery.addEventListener("change", handleChange);
		return () => mediaQuery.removeEventListener("change", handleChange);
	}, [theme]);

	return { theme, setTheme };
}
