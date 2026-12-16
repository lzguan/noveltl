import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { Prov } from "../../controller/types/helperTypes";
import { CProvId, type ProvChapter } from "../../controller/types/idTypes";
import { ChapterPanel } from "./ChapterPanel";

function makeChapter(chapterNum: number, chapterTitle: string): ProvChapter {
	return Prov({
		chapterId: CProvId(`ch-${chapterNum}`),
		chapterNum,
		chapterTitle,
		novelId: "novel-1",
	});
}

describe("ChapterPanel", () => {
	it("renders aligned chapter numbers and titles and switches chapters", () => {
		const onSwitchChapter = vi.fn();
		const chapters = [makeChapter(1, "Dawn"), makeChapter(12, "")];

		render(
			<ChapterPanel
				chapters={chapters}
				currentChapterId={chapters[0].chapterId}
				canEdit={false}
				onSwitchChapter={onSwitchChapter}
				onAddChapter={vi.fn()}
				onRenameChapter={vi.fn(async () => null)}
			/>,
		);

		expect(screen.getByRole("button", { name: "Chapter 1: Dawn" })).toBeVisible();
		expect(screen.getByRole("button", { name: "Chapter 12: Untitled" })).toBeVisible();
		expect(screen.queryByRole("button", { name: "Add chapter" })).not.toBeInTheDocument();
		expect(screen.queryByRole("button", { name: "Rename chapter 1" })).not.toBeInTheDocument();

		fireEvent.click(screen.getByRole("button", { name: "Chapter 12: Untitled" }));
		expect(onSwitchChapter).toHaveBeenCalledWith(chapters[1].chapterId);
	});

	it("supports inline renaming and displays errors without leaving edit mode", async () => {
		const chapters = [makeChapter(1, "Old Title")];
		const onRenameChapter = vi
			.fn<(id: CProvId, nextTitle: string) => Promise<string | null>>()
			.mockResolvedValueOnce("Title too long.")
			.mockResolvedValueOnce(null);

		render(
			<ChapterPanel
				chapters={chapters}
				currentChapterId={null}
				canEdit
				onSwitchChapter={vi.fn()}
				onAddChapter={vi.fn()}
				onRenameChapter={onRenameChapter}
			/>,
		);

		fireEvent.click(screen.getByRole("button", { name: "Rename chapter 1" }));
		const input = screen.getByLabelText("Chapter 1 title");
		expect(input).toHaveValue("Old Title");

		fireEvent.change(input, { target: { value: "New Title" } });
		fireEvent.keyDown(input, { key: "Enter" });

		expect(await screen.findByRole("alert")).toHaveTextContent("Title too long.");
		expect(screen.getByLabelText("Chapter 1 title")).toBeInTheDocument();

		fireEvent.click(screen.getByRole("button", { name: "Save chapter 1 title" }));
		await waitFor(() =>
			expect(screen.queryByLabelText("Chapter 1 title")).not.toBeInTheDocument(),
		);
		expect(onRenameChapter).toHaveBeenLastCalledWith(chapters[0].chapterId, "New Title");
	});
});
