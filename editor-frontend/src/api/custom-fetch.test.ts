import { vi } from "vitest";
import { customFetch } from "./custom-fetch";

afterEach(() => {
	vi.unstubAllGlobals();
});

describe("customFetch", () => {
	it("parses JSON responses normally", async () => {
		vi.stubGlobal(
			"fetch",
			vi.fn(async () => Response.json({ ok: true }, { status: 200 })),
		);

		const result = await customFetch<{ status: number; data: unknown }>("/api/healthz", {
			method: "GET",
		});

		expect(result.status).toBe(200);
		expect(result.data).toEqual({ ok: true });
	});

	it("returns a readable detail object for HTML proxy errors instead of throwing", async () => {
		vi.stubGlobal(
			"fetch",
			vi.fn(
				async () =>
					new Response("<html><body>502 Bad Gateway</body></html>", {
						status: 502,
						statusText: "Bad Gateway",
						headers: { "Content-Type": "text/html" },
					}),
			),
		);

		const result = await customFetch<{ status: number; data: unknown }>("/api/novels", {
			method: "GET",
		});

		expect(result.status).toBe(502);
		expect(result.data).toEqual({ detail: "Bad Gateway" });
	});

	it("preserves plain-text error messages and falls back to HTTP status when statusText is empty", async () => {
		vi.stubGlobal(
			"fetch",
			vi.fn(
				async () =>
					new Response("Request body too large", {
						status: 413,
						headers: { "Content-Type": "text/plain; charset=utf-8" },
					}),
			),
		);

		const plainResult = await customFetch<{ status: number; data: unknown }>("/api/upload", {
			method: "POST",
		});
		expect(plainResult.status).toBe(413);
		expect(plainResult.data).toEqual({ detail: "Request body too large" });

		vi.stubGlobal(
			"fetch",
			vi.fn(
				async () =>
					new Response("<html>error</html>", {
						status: 504,
						headers: { "Content-Type": "text/html" },
					}),
			),
		);

		const htmlResult = await customFetch<{ status: number; data: unknown }>("/api/novels", {
			method: "GET",
		});
		expect(htmlResult.status).toBe(504);
		expect(htmlResult.data).toEqual({ detail: "Request failed (HTTP 504)." });
	});
});
