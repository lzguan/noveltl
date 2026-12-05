import { afterEach, describe, expect, it, vi } from "vitest";
import {
	ADMIN_TOKEN_COOKIE,
	clearAdminCookie,
	isSameOriginRequest,
	listAdminFeedback,
	readAdminToken,
	serializeAdminCookie,
} from "./admin.server";

const originalNodeEnv = process.env.NODE_ENV;

afterEach(() => {
	process.env.NODE_ENV = originalNodeEnv;
	vi.restoreAllMocks();
});

describe("admin cookie helpers", () => {
	it("reads token from Cookie header", () => {
		expect(readAdminToken(null)).toBeNull();
		expect(readAdminToken("other=1")).toBeNull();
		expect(readAdminToken(`${ADMIN_TOKEN_COOKIE}=abc.def`)).toBe("abc.def");
		expect(readAdminToken(`a=1; ${ADMIN_TOKEN_COOKIE}=tok%2Een; b=2`)).toBe("tok.en");
		expect(readAdminToken(`${ADMIN_TOKEN_COOKIE}=%E0%A4%A`)).toBeNull();
	});

	it("serializes HttpOnly SameSite=Lax Path=/admin cookie without Secure outside production", () => {
		process.env.NODE_ENV = "development";
		const header = serializeAdminCookie("payload.sig", 3600);
		expect(header).toBe(
			`${ADMIN_TOKEN_COOKIE}=payload.sig; HttpOnly; SameSite=Lax; Path=/admin; Max-Age=3600`,
		);
		expect(header).not.toContain("Secure");
	});

	it("adds Secure attribute in production", () => {
		process.env.NODE_ENV = "production";
		const setHeader = serializeAdminCookie("payload.sig", 60);
		expect(setHeader).toContain("; Secure");
		const clearHeader = clearAdminCookie();
		expect(clearHeader).toBe(
			`${ADMIN_TOKEN_COOKIE}=; HttpOnly; SameSite=Lax; Path=/admin; Max-Age=0; Secure`,
		);
	});
});

describe("isSameOriginRequest", () => {
	it("accepts matching Origin header and X-Forwarded-Host behind reverse proxies", () => {
		const direct = new Request("http://localhost:5174/admin/dashboard", {
			method: "POST",
			headers: { Origin: "http://localhost:5174" },
		});
		expect(isSameOriginRequest(direct)).toBe(true);

		const proxied = new Request("http://reader-frontend:3000/admin/dashboard", {
			method: "POST",
			headers: {
				Origin: "https://read.example.com",
				"X-Forwarded-Host": "read.example.com",
				"X-Forwarded-Proto": "https",
			},
		});
		expect(isSameOriginRequest(proxied)).toBe(true);
	});

	it("rejects cross-origin, null, or downgraded Origin headers", () => {
		const crossOrigin = new Request("https://read.example.com/admin/dashboard", {
			method: "POST",
			headers: { Origin: "https://evil.example.com" },
		});
		expect(isSameOriginRequest(crossOrigin)).toBe(false);

		const nullOrigin = new Request("https://read.example.com/admin/dashboard", {
			method: "POST",
			headers: { Origin: "null" },
		});
		expect(isSameOriginRequest(nullOrigin)).toBe(false);

		const downgraded = new Request("http://reader-frontend:3000/admin/dashboard", {
			method: "POST",
			headers: {
				Origin: "http://read.example.com",
				"X-Forwarded-Host": "read.example.com",
				"X-Forwarded-Proto": "https",
			},
		});
		expect(isSameOriginRequest(downgraded)).toBe(false);
	});

	it("falls back to Referer when Origin is omitted and allows non-browser requests without either", () => {
		const badReferer = new Request("https://read.example.com/admin/dashboard", {
			method: "POST",
			headers: { Referer: "https://evil.example.com/form" },
		});
		expect(isSameOriginRequest(badReferer)).toBe(false);

		const goodReferer = new Request("https://read.example.com/admin/dashboard", {
			method: "POST",
			headers: { Referer: "https://read.example.com/admin/dashboard" },
		});
		expect(isSameOriginRequest(goodReferer)).toBe(true);

		const barePost = new Request("https://read.example.com/admin/dashboard", {
			method: "POST",
		});
		expect(isSameOriginRequest(barePost)).toBe(true);
	});
});

describe("listAdminFeedback", () => {
	it("serializes query filters and parses feedback items", async () => {
		const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
			new Response(
				JSON.stringify({
					items: [
						{
							feedbackId: "fb-1",
							novelId: "nov-1",
							novelTitle: "Starfall",
							chapterId: "ch-1",
							chapterNum: 3,
							contentHash: "abcdef012345",
							externalVersion: "v1",
							kind: "issue",
							payload: {
								category: "typo",
								message: "Spelled wrong",
								anchor: {
									paragraphIndex: 2,
									startOffset: 4,
									endOffset: 9,
									quote: "swrod",
								},
							},
							clientHash: "client123456",
							createdAt: "2026-12-03T01:00:00Z",
						},
					],
					nextCursor: "cur-2",
				}),
				{ status: 200, headers: { "Content-Type": "application/json" } },
			),
		);

		const result = await listAdminFeedback("tok-1", {
			novelId: "nov-1",
			kind: "issue",
			limit: 25,
			before: "cur-1",
		});

		expect(fetchMock).toHaveBeenCalledTimes(1);
		const [calledUrl] = fetchMock.mock.calls[0] ?? [];
		expect(String(calledUrl)).toContain(
			"/admin/feedback?novelId=nov-1&kind=issue&limit=25&before=cur-1",
		);
		expect(result.nextCursor).toBe("cur-2");
		expect(result.items).toHaveLength(1);
		expect(result.items[0]).toMatchObject({
			feedbackId: "fb-1",
			novelTitle: "Starfall",
			chapterNum: 3,
			kind: "issue",
			category: "typo",
			message: "Spelled wrong",
			emoji: null,
			anchor: {
				paragraphIndex: 2,
				startOffset: 4,
				endOffset: 9,
				quote: "swrod",
			},
		});
	});
});
