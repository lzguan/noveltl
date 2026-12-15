import path from "path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
	plugins: [react()],
	resolve: {
		alias: {
			"@": path.resolve(import.meta.dirname, "./src"),
		},
	},
	test: {
		pool: "vmThreads",
		environment: "jsdom",
		globals: true,
		setupFiles: "./src/setupTests.ts",
		include: ["src/**/*.test.{ts,tsx}"],
		exclude: ["node_modules", "dist"],
	},
});
