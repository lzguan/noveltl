import type { ComponentProps } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { ToolbarPanel } from "./ToolbarPanel";

function toolbarElement(overrides: Partial<ComponentProps<typeof ToolbarPanel>> = {}) {
	return (
		<ToolbarPanel
			novelId="novel-1"
			novelTitle="Test Novel"
			currentChapterNum={null}
			hasPreviousChapter={false}
			hasNextChapter={false}
			mode="view"
			loading={false}
			saveStatus={null}
			erroredChapterNums={[]}
			onPreviousChapter={vi.fn()}
			onNextChapter={vi.fn()}
			onSetMode={vi.fn()}
			{...overrides}
		/>
	);
}

function renderToolbar(overrides: Partial<ComponentProps<typeof ToolbarPanel>> = {}) {
	return render(toolbarElement(overrides));
}

describe("ToolbarPanel", () => {
	it("disables chapter navigation and shows a placeholder when no chapter is open", () => {
		const onPreviousChapter = vi.fn();
		const onNextChapter = vi.fn();

		renderToolbar({
			currentChapterNum: null,
			hasPreviousChapter: true,
			hasNextChapter: true,
			onPreviousChapter,
			onNextChapter,
		});

		const nav = within(screen.getByRole("group", { name: "Chapter navigation" }));
		const prevButton = nav.getByRole("button", { name: "Previous chapter" });
		const nextButton = nav.getByRole("button", { name: "Next chapter" });

		expect(nav.getByText("—")).toBeVisible();
		expect(prevButton).toBeDisabled();
		expect(nextButton).toBeDisabled();

		fireEvent.click(prevButton);
		fireEvent.click(nextButton);
		expect(onPreviousChapter).not.toHaveBeenCalled();
		expect(onNextChapter).not.toHaveBeenCalled();
	});

	it("shows the current chapter number and navigates to previous and next chapters", () => {
		const onPreviousChapter = vi.fn();
		const onNextChapter = vi.fn();

		renderToolbar({
			currentChapterNum: 2,
			hasPreviousChapter: true,
			hasNextChapter: true,
			onPreviousChapter,
			onNextChapter,
		});

		const nav = within(screen.getByRole("group", { name: "Chapter navigation" }));
		const prevButton = nav.getByRole("button", { name: "Previous chapter" });
		const nextButton = nav.getByRole("button", { name: "Next chapter" });

		expect(nav.getByText("Ch. 2")).toBeVisible();
		expect(prevButton).toBeEnabled();
		expect(nextButton).toBeEnabled();

		fireEvent.click(prevButton);
		fireEvent.click(nextButton);
		expect(onPreviousChapter).toHaveBeenCalledTimes(1);
		expect(onNextChapter).toHaveBeenCalledTimes(1);
	});

	it("disables previous on the first chapter and next on the last chapter", () => {
		const { rerender } = renderToolbar({
			currentChapterNum: 0,
			hasPreviousChapter: false,
			hasNextChapter: true,
		});

		const nav = within(screen.getByRole("group", { name: "Chapter navigation" }));
		expect(nav.getByText("Ch. 0")).toBeVisible();
		expect(nav.getByRole("button", { name: "Previous chapter" })).toBeDisabled();
		expect(nav.getByRole("button", { name: "Next chapter" })).toBeEnabled();

		rerender(
			toolbarElement({
				currentChapterNum: 5,
				hasPreviousChapter: true,
				hasNextChapter: false,
			}),
		);

		expect(nav.getByText("Ch. 5")).toBeVisible();
		expect(nav.getByRole("button", { name: "Previous chapter" })).toBeEnabled();
		expect(nav.getByRole("button", { name: "Next chapter" })).toBeDisabled();
	});

	it("shows the Publish button only when canPublish is true", () => {
		const { rerender } = renderToolbar({ canPublish: false });
		expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();

		rerender(toolbarElement({ canPublish: true }));
		expect(screen.getByRole("button", { name: "Publish" })).toBeVisible();
	});
});
