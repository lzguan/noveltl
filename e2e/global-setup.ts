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

	const dbUrl = process.env.E2E_DB_URL ?? process.env.STUDIO_TEST_DB_URL;
	if (!dbUrl) {
		requiredEnv("STUDIO_TEST_DB_URL");
	}

	execFileSync(
		"uv",
		["--directory", "backend", "run", "--no-sync", "python", "scripts/e2e_seed.py"],
		{
			cwd: repoRoot,
			env: {
				...process.env,
				STUDIO_DB_URL: dbUrl,
				STUDIO_REDIS_HOST:
					process.env.E2E_REDIS_HOST ??
					process.env.STUDIO_TEST_REDIS_HOST ??
					"studio-test-redis",
				STUDIO_REDIS_PORT:
					process.env.E2E_REDIS_PORT ?? process.env.STUDIO_TEST_REDIS_PORT ?? "6379",
				STUDIO_SECRET_KEY: process.env.STUDIO_SECRET_KEY ?? "e2e-secret",
				E2E_SEED_FILE: seedFile,
			},
			stdio: "inherit",
		},
	);
}
