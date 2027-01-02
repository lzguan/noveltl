import type { ReactNode } from "react";
import {
	isRouteErrorResponse,
	Link,
	Links,
	Meta,
	Outlet,
	Scripts,
	ScrollRestoration,
	useRouteLoaderData,
} from "react-router";
import { useReaderSettings } from "./components/SettingsBar";
import { parseSettings } from "./lib/settings";
import { DEFAULT_MASCOT_MODULE_URL, DEFAULT_SITE_NAME, type SiteConfig } from "./lib/site";
import { getSiteConfig } from "./lib/site.server";
import type { Route } from "./+types/root";
import "./app.css";

export function loader({ request }: Route.LoaderArgs) {
	return {
		settings: parseSettings(request.headers.get("Cookie")),
		site: getSiteConfig(),
	};
}

export function useSiteConfig(): SiteConfig {
	const rootData = useRouteLoaderData<typeof loader>("root");
	return (
		rootData?.site ?? {
			name: DEFAULT_SITE_NAME,
			logoUrl: null,
			faviconUrl: null,
			mascotModuleUrl: DEFAULT_MASCOT_MODULE_URL,
		}
	);
}

export function Layout({ children }: { children: ReactNode }) {
	const settings = useReaderSettings();
	const site = useSiteConfig();
	return (
		<html
			lang="en"
			data-theme={settings.theme}
			data-font={settings.fontFamily}
			style={{
				colorScheme: settings.theme,
				"--reader-font-size": `${settings.fontSize}px`,
				"--reader-line-height": String(settings.lineHeight),
			}}
		>
			<head>
				<meta charSet="utf-8" />
				<meta name="viewport" content="width=device-width, initial-scale=1" />
				{site.faviconUrl ? <link rel="icon" href={site.faviconUrl} /> : null}
				<Meta />
				<Links />
			</head>
			<body>
				{children}
				<ScrollRestoration />
				<Scripts />
			</body>
		</html>
	);
}

export default function App() {
	return <Outlet />;
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
	const site = useSiteConfig();
	let title = "Something went wrong";
	let message = "An unexpected error occurred while loading this page.";

	if (isRouteErrorResponse(error)) {
		if (error.status === 404) {
			title = "Not found";
			message = "This page does not exist, or it is not available to read.";
		} else if (error.status === 503 || error.status === 502) {
			title = "Service unavailable";
			message = "The server could not be reached. Please try again in a moment.";
		}
	} else if (import.meta.env.DEV && error instanceof Error) {
		message = error.message;
	}

	return (
		<main className="mx-auto max-w-prose px-4 py-16 text-center">
			<title>{`${title} · ${site.name}`}</title>
			<h1 className="mb-3 text-2xl font-semibold">{title}</h1>
			<p className="mb-6 text-muted">{message}</p>
			<Link to="/" className="underline">
				Back to home
			</Link>
		</main>
	);
}
