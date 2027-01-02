import { afterEach, describe, expect, it, vi } from "vitest";
import { parseFeedbackFormData, submitChapterFeedback } from "./feedback.server";

afterEach(() => {
	vi.restoreAllMocks();
});

describe("parseFeedbackFormData", () => {
	it("accepts issue submissions with an empty or omitted note", () => {
		const formData = new FormData();
		formData.set("kind", "issue");
		formData.set("category", "pronoun_pov");
		formData.set("message", "   ");
		formData.set("anchorParagraphIndex", "1");
		formData.set("anchorStartOffset", "0");
		formData.set("anchorEndOffset", "3");
		formData.set("anchorQuote", "She");

		expect(parseFeedbackFormData(formData)).toEqual({
			ok: true,
			submission: {
				kind: "issue",
				category: "pronoun_pov",
				message: null,
				anchor: {
					paragraphIndex: 1,
					startOffset: 0,
					endOffset: 3,
					quote: "She",
				},
				contentHash: null,
			},
		});
	});

	it("allows empty message in detailed form for issue categories but requires it for comments", () => {
		const detailedIssue = new FormData();
		detailedIssue.set("kind", "detailed");
		detailedIssue.set("category", "cutoff_missing");
		detailedIssue.set("message", "");
		expect(parseFeedbackFormData(detailedIssue)).toEqual({
			ok: true,
			submission: {
				kind: "issue",
				category: "cutoff_missing",
				message: null,
				anchor: null,
				contentHash: null,
			},
		});

		const detailedComment = new FormData();
		detailedComment.set("kind", "detailed");
		detailedComment.set("category", "comment");
		detailedComment.set("message", "   ");
		expect(parseFeedbackFormData(detailedComment)).toEqual({
			ok: false,
			error: "Please enter a short note before sending.",
		});

		const directComment = new FormData();
		directComment.set("kind", "comment");
		directComment.set("message", "");
		expect(parseFeedbackFormData(directComment)).toEqual({
			ok: false,
			error: "Please enter a short note before sending.",
		});
	});

	it("rejects overlong messages on issues", () => {
		const formData = new FormData();
		formData.set("kind", "issue");
		formData.set("category", "typo");
		formData.set("message", "a".repeat(2001));
		expect(parseFeedbackFormData(formData)).toEqual({
			ok: false,
			error: "Feedback message must be 2000 characters or fewer.",
		});
	});
});

describe("submitChapterFeedback", () => {
	it("omits message field when submitting an issue without a note", async () => {
		const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
			new Response(
				JSON.stringify({
					feedbackId: "fb-1",
					createdAt: "2027-01-01T00:00:00Z",
				}),
				{ status: 201, headers: { "Content-Type": "application/json" } },
			),
		);

		const result = await submitChapterFeedback("nov-1", 2, {
			kind: "issue",
			category: "garbled_untranslated",
			message: null,
		});

		expect(result).toEqual({
			feedbackId: "fb-1",
			createdAt: "2027-01-01T00:00:00Z",
		});
		expect(fetchMock).toHaveBeenCalledTimes(1);
		const init = fetchMock.mock.calls[0]?.[1];
		expect(typeof init?.body).toBe("string");
		expect(JSON.parse(String(init?.body))).toEqual({
			kind: "issue",
			category: "garbled_untranslated",
		});
	});
});
