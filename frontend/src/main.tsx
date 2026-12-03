import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "./index.css";
import { App } from "./App.tsx";
import { APP_FAVICON_URL, APP_NAME } from "./lib/brand.ts";

document.title = APP_NAME;
if (APP_FAVICON_URL) {
	const existing = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
	if (existing) {
		existing.href = APP_FAVICON_URL;
		existing.removeAttribute("type");
	}
}

createRoot(document.getElementById("root")!).render(
	<StrictMode>
		<BrowserRouter>
			<App />
		</BrowserRouter>
	</StrictMode>,
);
