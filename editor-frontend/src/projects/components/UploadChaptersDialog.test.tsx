import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { createChaptersByUploadChaptersUploadPost } from "@/api/endpoints/default/default";
import { NovelType, type Novel } from "@/api/models";
import { UploadChaptersDialog } from "./UploadChaptersDialog";

vi.mock("@/api/endpoints/default/default", () => ({
	createChaptersByUploadChaptersUploadPost: vi.fn(),
}));

beforeAll(() => {
	class ResizeObserverMock implements ResizeObserver {
		disconnect() {}
		observe() {}
		unobserve() {}
	}
	vi.stubGlobal("ResizeObserver", ResizeObserverMock);
	Object.defineProperties(HTMLElement.prototype, {
		hasPointerCapture: { configurable: true, value: () => false },
		releasePointerCapture: { configurable: true, value: () => undefined },
		scrollIntoView: { configurable: true, value: () => undefined },
		setPointerCapture: { configurable: true, value: () => undefined },
	});
});

const novels: Novel[] = [
	{
		languageCode: "ja",
		novelId: "00000000-0000-4000-8000-000000000001",
		novelTitle: "Test Novel",
		novelType: NovelType.original,
		sourceWorkId: "00000000-0000-4000-8000-000000000002",
	},
];

function fileWithText(contents: string, name = "chapters.json") {
	const file = new File([contents], name, { type: "application/json" });
	Object.defineProperty(file, "text", {
		configurable: true,
		value: () => Promise.resolve(contents),
	});
	return file;
}

function txtFileWithBytes(bytes: Uint8Array, name = "novel.txt") {
	const copy = new Uint8Array(bytes.length);
	copy.set(bytes);
	const file = new File([copy], name, { type: "text/plain" });
	Object.defineProperty(file, "arrayBuffer", {
		configurable: true,
		value: () => Promise.resolve(copy.buffer),
	});
	return file;
}

function renderDialog(onOpenChange = vi.fn()) {
	return render(<UploadChaptersDialog novels={novels} onOpenChange={onOpenChange} open />);
}

async function selectOption(comboboxName: string, optionName: string) {
	const trigger = screen.getByRole("combobox", { name: comboboxName });
	fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
	fireEvent.click(await screen.findByRole("option", { name: optionName }));
}

describe("UploadChaptersDialog", () => {
	beforeEach(() => {
		vi.clearAllMocks();
		vi.mocked(createChaptersByUploadChaptersUploadPost).mockResolvedValue({
			data: [
				{
					chapterId: "chapter-1",
					chapterNum: 1,
					chapterTitle: "One",
					novelId: novels[0].novelId,
				},
				{
					chapterId: "chapter-2",
					chapterNum: 3,
					chapterTitle: "Three",
					novelId: novels[0].novelId,
				},
			],
			headers: new Headers(),
			status: 200,
		});
	});

	it("summarizes a valid JSON file and submits the original File with error conflict mode by default", async () => {
		renderDialog();
		const file = fileWithText(
			JSON.stringify({
				chapters: [
					{
						chapterContentText: "One",
						chapterIsPublic: true,
						chapterNum: 1,
					},
					{ chapterContentText: "Three", chapterNum: 3 },
				],
			}),
		);

		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});

		expect(await screen.findByText("chapters.json")).toBeVisible();
		expect(screen.getByText("1–3")).toBeVisible();
		await selectOption("Novel", "Test Novel");
		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));

		await waitFor(() =>
			expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalledWith({
				file,
				novelId: novels[0].novelId,
				onConflict: "error",
				version: "v1",
			}),
		);
		expect(await screen.findByText("2 chapters were created successfully.")).toBeVisible();
	});

	it("submits skip mode and shows an all-skipped banner when 0 chapters are returned", async () => {
		vi.mocked(createChaptersByUploadChaptersUploadPost).mockResolvedValueOnce({
			data: [],
			headers: new Headers(),
			status: 200,
		});
		renderDialog();
		const file = fileWithText(
			JSON.stringify({
				chapters: [{ chapterContentText: "One", chapterNum: 1 }],
			}),
		);

		await selectOption("Novel", "Test Novel");
		await selectOption("Existing chapters", "Skip existing chapters");
		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});
		await screen.findByText("chapters.json");

		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));

		await waitFor(() =>
			expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalledWith({
				file,
				novelId: novels[0].novelId,
				onConflict: "skip",
				version: "v1",
			}),
		);
		expect(
			await screen.findByText("No new chapters to add (all chapters already existed)."),
		).toBeVisible();
	});

	it("requires confirmation for replace mode before enabling submission", async () => {
		renderDialog();
		const file = fileWithText(
			JSON.stringify({
				chapters: [{ chapterContentText: "One", chapterNum: 1 }],
			}),
		);

		await selectOption("Novel", "Test Novel");
		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});
		await screen.findByText("chapters.json");
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeEnabled();

		await selectOption("Existing chapters", "Replace existing chapters (new revision)");
		expect(screen.getByText("Replacing existing chapters")).toBeVisible();
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeDisabled();

		fireEvent.click(screen.getByRole("checkbox"));
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeEnabled();

		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));

		await waitFor(() =>
			expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalledWith({
				file,
				novelId: novels[0].novelId,
				onConflict: "replace",
				version: "v1",
			}),
		);
		expect(
			await screen.findByText("2 chapters were uploaded/updated successfully."),
		).toBeVisible();
	});

	it("decodes a raw .txt file, previews chapters, re-splits on custom regex, and uploads V1 JSON", async () => {
		renderDialog();
		const bytes = new TextEncoder().encode(
			"Book intro\n\n### First Arc\nHello world.\n\n### Second Arc\nNext chapter.",
		);
		const file = txtFileWithBytes(bytes, "raw-novel.txt");

		await selectOption("Novel", "Test Novel");
		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});

		expect(
			await screen.findByText(
				"No chapter headings were detected. Try providing a custom heading regex.",
			),
		).toBeVisible();
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeDisabled();

		fireEvent.change(screen.getByLabelText("Custom heading regex (optional)"), {
			target: { value: "^###\\s+(.+)$" },
		});

		expect(await screen.findByText("First Arc")).toBeVisible();
		expect(screen.getByText("Second Arc")).toBeVisible();
		expect(screen.getByText(/Skipped 10 characters of preamble/)).toBeVisible();
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeEnabled();

		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));

		await waitFor(() => expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalled());
		const submittedCall = vi.mocked(createChaptersByUploadChaptersUploadPost).mock.calls[0][0];
		expect(submittedCall.novelId).toBe(novels[0].novelId);
		expect(submittedCall.version).toBe("v1");
		expect(submittedCall.onConflict).toBe("error");
		expect(submittedCall.file).toBeInstanceOf(File);
		if (!(submittedCall.file instanceof File)) {
			throw new Error("Expected uploaded payload to be a File");
		}
		expect(submittedCall.file.name).toBe("raw-novel.json");
		expect(submittedCall.file.type).toBe("application/json");
	});

	it.each([
		["malformed JSON", fileWithText('{"chapters":')],
		["an invalid V1 document", fileWithText(JSON.stringify({ chapters: [] }))],
	])("rejects %s before submission", async (_description, file) => {
		renderDialog();
		await selectOption("Novel", "Test Novel");

		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});

		expect(await screen.findByRole("alert")).toBeVisible();
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeDisabled();
		expect(createChaptersByUploadChaptersUploadPost).not.toHaveBeenCalled();
	});

	it("preserves the selected file and novel when the server rejects the upload", async () => {
		vi.mocked(createChaptersByUploadChaptersUploadPost).mockResolvedValueOnce({
			data: { detail: "A chapter number already exists." },
			headers: new Headers(),
			status: 409,
		});
		renderDialog();
		const file = fileWithText(
			JSON.stringify({
				chapters: [{ chapterContentText: "One", chapterNum: 1 }],
			}),
		);
		await selectOption("Novel", "Test Novel");
		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});
		await screen.findByText("chapters.json");

		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));

		expect(await screen.findByText("A chapter number already exists.")).toBeVisible();
		expect(screen.getByText("chapters.json")).toBeVisible();
		expect(screen.getByRole("combobox", { name: "Novel" })).toHaveTextContent("Test Novel");
	});

	it("resets after completing the upload", async () => {
		const onOpenChange = vi.fn();
		renderDialog(onOpenChange);
		const file = fileWithText(
			JSON.stringify({
				chapters: [{ chapterContentText: "One", chapterNum: 1 }],
			}),
		);
		await selectOption("Novel", "Test Novel");
		fireEvent.change(screen.getByLabelText("Chapter file"), {
			target: { files: [file] },
		});
		await screen.findByText("chapters.json");
		fireEvent.click(screen.getByRole("button", { name: "Upload chapters" }));
		await screen.findByText("2 chapters were created successfully.");

		fireEvent.click(screen.getByRole("button", { name: "Done" }));

		expect(onOpenChange).toHaveBeenCalledWith(false);
		expect(screen.getByRole("combobox", { name: "Novel" })).toHaveTextContent("Select a novel");
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeDisabled();
	});
});
