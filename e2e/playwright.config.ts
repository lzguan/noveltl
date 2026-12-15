import { defineConfig, devices } from "@playwright/test";

const frontendUrl = process.env.E2E_BASE_URL ?? "http://localhost:5173";
const backendUrl = process.env.E2E_API_URL ?? "http://127.0.0.1:8001";
const frontendBackendUrl = process.env.VITE_BACKEND_URL ?? backendUrl;
const dbUrl = process.env.E2E_DB_URL ?? process.env.EDITOR_TEST_DB_URL ?? "";
const redisHost =
	process.env.E2E_REDIS_HOST ?? process.env.EDITOR_TEST_REDIS_HOST ?? "editor-test-redis";
const redisPort = process.env.E2E_REDIS_PORT ?? process.env.EDITOR_TEST_REDIS_PORT ?? "6379";
const secretKey = process.env.EDITOR_SECRET_KEY ?? "e2e-secret";

/**
 * See https://playwright.dev/docs/test-configuration.
 */
export default defineConfig({
	testDir: "./tests",
	outputDir: "./test-results",
	globalSetup: "./global-setup",
	/* Run tests in files in parallel */
	fullyParallel: false,
	/* Fail the build on CI if you accidentally left test.only in the source code. */
	forbidOnly: !!process.env.CI,
	/* Retry on CI only */
	retries: process.env.CI ? 2 : 0,
	/* Opt out of parallel tests on CI. */
	workers: 1,
	/* Reporter to use. See https://playwright.dev/docs/test-reporters */
	reporter: "html",
	/* Shared settings for all the projects below. See https://playwright.dev/docs/api/class-testoptions. */
	use: {
		/* Base URL to use in actions like `await page.goto('')`. */
		baseURL: frontendUrl,

		/* Keep traces for failed and retried attempts. See https://playwright.dev/docs/trace-viewer */
		trace: "retain-on-failure-and-retries",
	},

	/* Configure projects for major browsers */
	projects: [
		{
			name: "chromium",
			use: { ...devices["Desktop Chrome"] },
		},

		/* Test against mobile viewports. */
		// {
		//   name: 'Mobile Chrome',
		//   use: { ...devices['Pixel 5'] },
		// },
		// {
		//   name: 'Mobile Safari',
		//   use: { ...devices['iPhone 12'] },
		// },

		/* Test against branded browsers. */
		// {
		//   name: 'Microsoft Edge',
		//   use: { ...devices['Desktop Edge'], channel: 'msedge' },
		// },
		// {
		//   name: 'Google Chrome',
		//   use: { ...devices['Desktop Chrome'], channel: 'chrome' },
		// },
	],

	/* Run your local dev server before starting the tests */
	webServer: [
		{
			command:
				"uv --directory ../editor-backend run --no-sync uvicorn src.main:app --host 0.0.0.0 --port 8001",
			env: {
				...process.env,
				EDITOR_DB_URL: dbUrl,
				EDITOR_REDIS_HOST: redisHost,
				EDITOR_REDIS_PORT: redisPort,
				EDITOR_SECRET_KEY: secretKey,
				EDITOR_COOKIE_SECURE: "false",
			},
			url: new URL("/healthz", backendUrl).toString(),
			reuseExistingServer: !process.env.CI,
		},
		{
			command: "pnpm --dir ../editor-frontend dev --host 0.0.0.0",
			env: {
				...process.env,
				VITE_BACKEND_URL: frontendBackendUrl,
			},
			url: frontendUrl,
			reuseExistingServer: !process.env.CI,
		},
	],
});
