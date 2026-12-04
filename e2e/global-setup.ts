import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const e2eDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(e2eDir, "..");
const seedFile = process.env.E2E_SEED_FILE ?? path.join(e2eDir, ".seed.json");

function requiredEnv(name: string): string {
	const value = process.env[name];
	if (!value) {
		throw new Error(`${name} must be set for e2e tests.`);
	}
	return value;
}

export default function globalSetup() {
	if (process.env.E2E_SKIP_SEED === "1") {
		return;
	}

	const dbUrl = process.env.E2E_DB_URL ?? process.env.EDITOR_TEST_DB_URL;
	if (!dbUrl) {
		requiredEnv("EDITOR_TEST_DB_URL");
	}

	execFileSync(
		"uv",
		["--directory", "editor-backend", "run", "--no-sync", "python", "scripts/e2e_seed.py"],
		{
			cwd: repoRoot,
			env: {
				...process.env,
				EDITOR_DB_URL: dbUrl,
				EDITOR_REDIS_HOST:
					process.env.E2E_REDIS_HOST ??
					process.env.EDITOR_TEST_REDIS_HOST ??
					"editor-test-redis",
				EDITOR_REDIS_PORT:
					process.env.E2E_REDIS_PORT ?? process.env.EDITOR_TEST_REDIS_PORT ?? "6379",
				EDITOR_SECRET_KEY: process.env.EDITOR_SECRET_KEY ?? "e2e-secret",
				E2E_SEED_FILE: seedFile,
			},
			stdio: "inherit",
		},
	);
}
