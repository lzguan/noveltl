import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import {
	editTermTranslationReviewStatusMemoryGroupsMemoryGroupIdTranslationsTermIdReviewStatusPatch,
	putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut,
	readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet,
	readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet,
	removeTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdDelete,
} from "@/api/endpoints/default/default";
import type { GlossaryTermSummary, TermTranslationRead } from "@/api/models";
import { GlossaryBrowser } from "./GlossaryBrowser";

// Replace HTTP only; keep search, pagination, drill-in, and editing real.
vi.mock("@/api/endpoints/default/default", () => ({
	editTermTranslationReviewStatusMemoryGroupsMemoryGroupIdTranslationsTermIdReviewStatusPatch:
		vi.fn(),
	putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut: vi.fn(),
	readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet: vi.fn(),
	readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet: vi.fn(),
	removeTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdDelete: vi.fn(),
}));

const mapping: TermTranslationRead = {
	termId: "term-1",
	translation: "Existing rendering",
	reviewStatus: "approved",
	creatorType: "agent",
	createdAt: "2026-11-02T00:00:00Z",
	updatedAt: "2026-11-02T00:00:00Z",
};
const term: GlossaryTermSummary = {
	termId: "term-1",
	term: "Alpha",
	termKind: "person",
	reviewStatus: "pending",
	associatedMemoryCount: 2,
	translation: mapping,
};
function ok<T>(data: T) {
	return { data, status: 200 as const, headers: new Headers() };
}
function browser(allChapters = true) {
	return render(
		<GlossaryBrowser
			memoryGroupId="group-1"
			chapterId={allChapters ? null : "chapter-1"}
			chapterNum={null}
			chapterContentId={null}
			chapterServerIdByNum={new Map()}
			allChapters={allChapters}
		/>,
	);
}

beforeAll(() => {
	class Observer implements ResizeObserver {
		disconnect() {}
		observe() {}
		unobserve() {}
	}
	vi.stubGlobal("ResizeObserver", Observer);
});
beforeEach(() => {
	vi.resetAllMocks();
	vi.mocked(readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet).mockResolvedValue(
		ok({ count: 1, rows: [term] }),
	);
	vi.mocked(
		readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet,
	).mockResolvedValue(ok({ count: 0, rows: [] }));
});

it("displays embedded translations and saves locally without refetching terms", async () => {
	vi.mocked(putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut).mockResolvedValue(
		ok({
			...mapping,
			translation: "Human rendering",
			creatorType: "user",
		}),
	);
	browser();
	expect(await screen.findByText("Existing rendering")).toBeVisible();
	fireEvent.click(screen.getByRole("button", { name: "Open Alpha" }));
	fireEvent.click(await screen.findByRole("button", { name: "Edit translation for Alpha" }));
	fireEvent.change(screen.getByRole("textbox", { name: "Translation for Alpha" }), {
		target: { value: " Human rendering " },
	});
	fireEvent.click(screen.getByRole("button", { name: "Save translation" }));
	expect(await screen.findByText("Human rendering")).toBeVisible();
	expect(screen.getByText("Edited by user")).toBeVisible();
	expect(screen.getByText("approved")).toBeVisible();
	expect(putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut).toHaveBeenCalledWith(
		"group-1",
		"term-1",
		{ translation: "Human rendering" },
	);
	expect(readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet).toHaveBeenCalledOnce();
});

it("supports missing mappings, cancel, and keeping a failed save's draft", async () => {
	vi.mocked(readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet).mockResolvedValue(
		ok({ count: 1, rows: [{ ...term, translation: null }] }),
	);
	vi.mocked(putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut).mockResolvedValue({
		status: 404,
		data: { detail: "No edit permission" },
		headers: new Headers(),
	});
	browser();
	fireEvent.click(await screen.findByRole("button", { name: "Open Alpha" }));
	fireEvent.click(await screen.findByRole("button", { name: "Add translation for Alpha" }));
	fireEvent.change(screen.getByRole("textbox", { name: "Translation for Alpha" }), {
		target: { value: "Discard me" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
	expect(putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut).not.toHaveBeenCalled();
	fireEvent.click(screen.getByRole("button", { name: "Add translation for Alpha" }));
	expect(screen.getByRole("textbox", { name: "Translation for Alpha" })).toHaveValue("");
	fireEvent.click(screen.getByRole("button", { name: "Save translation" }));
	expect(screen.getByRole("alert")).toHaveTextContent("Translation is required.");
	expect(putTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdPut).not.toHaveBeenCalled();
	fireEvent.change(screen.getByRole("textbox", { name: "Translation for Alpha" }), {
		target: { value: "Keep this draft" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Save translation" }));
	await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("No edit permission"));
	expect(screen.getByRole("textbox", { name: "Translation for Alpha" })).toHaveValue(
		"Keep this draft",
	);
});

it("shows the translation beneath its source in the compact glossary row", async () => {
	browser(false);
	const preview = await screen.findByText("Existing rendering");
	expect(preview).toBeVisible();
	expect(preview.closest("button")).toHaveTextContent("Alpha");
});

it("keeps a failed deletion visible and removes the translation locally after a successful retry", async () => {
	vi.mocked(
		readMemoriesForTermMemoryGroupsMemoryGroupIdGlossaryTermsTermIdMemoriesGet,
	).mockResolvedValue(
		ok({
			count: 1,
			rows: [
				{
					memory: {
						creatorType: "agent",
						memoryContent: "Alpha guards the gate.",
						memoryEndNum: null,
						memoryId: "memory-1",
						mark: null,
						memoryReviewStatus: "approved",
						memoryStartNum: 1,
						memoryType: "fact",
						pluginName: "glossary",
						supersedesMemoryId: null,
					},
					terms: [
						{
							termId: "term-1",
							term: "Alpha",
							termKind: "person",
							reviewStatus: "pending",
							translation: mapping,
						},
					],
				},
			],
		}),
	);
	vi.mocked(removeTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdDelete)
		.mockResolvedValueOnce({
			status: 404,
			data: { detail: "No edit permission" },
			headers: new Headers(),
		})
		.mockResolvedValueOnce({ status: 204, data: undefined, headers: new Headers() });
	browser();
	fireEvent.click(await screen.findByRole("button", { name: "Open Alpha" }));
	const remove = await screen.findByRole("button", { name: "Delete translation for Alpha" });
	fireEvent.click(remove);
	expect(await screen.findByRole("alert")).toHaveTextContent("No edit permission");
	expect(screen.getByText("Existing rendering")).toBeVisible();
	fireEvent.click(remove);
	expect(await screen.findByText("Not translated")).toBeVisible();
	expect(screen.getByRole("button", { name: "Add translation for Alpha" })).toBeEnabled();
	expect(
		screen.queryByRole("button", { name: "Delete translation for Alpha" }),
	).not.toBeInTheDocument();
	expect(screen.queryByRole("alert")).not.toBeInTheDocument();
	fireEvent.click(screen.getByRole("button", { name: "1 linked term" }));
	expect(screen.queryByText("Existing rendering")).not.toBeInTheDocument();
	expect(
		removeTermTranslationMemoryGroupsMemoryGroupIdTranslationsTermIdDelete,
	).toHaveBeenLastCalledWith("group-1", "term-1");
	expect(readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet).toHaveBeenCalledOnce();
});

it("reviews translations locally and retains the current status when a review fails", async () => {
	vi.mocked(
		editTermTranslationReviewStatusMemoryGroupsMemoryGroupIdTranslationsTermIdReviewStatusPatch,
	)
		.mockResolvedValueOnce({
			status: 404,
			data: { detail: "No edit permission" },
			headers: new Headers(),
		})
		.mockResolvedValueOnce(ok({ ...mapping, reviewStatus: "rejected" }))
		.mockResolvedValueOnce(ok(mapping));
	browser();
	fireEvent.click(await screen.findByRole("button", { name: "Open Alpha" }));
	const approve = await screen.findByRole("button", { name: "Approve translation for Alpha" });
	const reject = screen.getByRole("button", { name: "Reject translation for Alpha" });
	expect(approve).toBeDisabled();
	fireEvent.click(reject);
	expect(await screen.findByRole("alert")).toHaveTextContent("No edit permission");
	expect(screen.getByText("approved")).toBeVisible();
	fireEvent.click(reject);
	expect(await screen.findByText("rejected")).toBeVisible();
	expect(reject).toBeDisabled();
	expect(screen.queryByRole("alert")).not.toBeInTheDocument();
	expect(
		editTermTranslationReviewStatusMemoryGroupsMemoryGroupIdTranslationsTermIdReviewStatusPatch,
	).toHaveBeenLastCalledWith("group-1", "term-1", { reviewStatus: "rejected" });
	fireEvent.click(approve);
	expect(await screen.findByText("approved")).toBeVisible();
	expect(
		editTermTranslationReviewStatusMemoryGroupsMemoryGroupIdTranslationsTermIdReviewStatusPatch,
	).toHaveBeenLastCalledWith("group-1", "term-1", { reviewStatus: "approved" });
	expect(readGlossaryTermsMemoryGroupsMemoryGroupIdGlossaryTermsGet).toHaveBeenCalledOnce();
});
