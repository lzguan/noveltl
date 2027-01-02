import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import {
	createChaptersByUploadChaptersUploadPost,
	createNovelNovelsPost,
	readAllLanguagesLanguagesGet,
	readSourceWorksSourceWorksGet,
} from "@/api/endpoints/default/default";
import { NovelType, type Language, type Novel } from "@/api/models";
import { LanguagesProvider } from "@/languages/LanguagesContext";
import { CreateNovelDialog } from "./CreateNovelDialog";

vi.mock("@/api/endpoints/default/default", () => ({
	createChaptersByUploadChaptersUploadPost: vi.fn(),
	createNovelNovelsPost: vi.fn(),
	readAllLanguagesLanguagesGet: vi.fn(),
	readSourceWorksSourceWorksGet: vi.fn(),
}));

beforeAll(() => {
	Object.defineProperties(HTMLElement.prototype, {
		hasPointerCapture: { configurable: true, value: () => false },
		releasePointerCapture: { configurable: true, value: () => undefined },
		scrollIntoView: { configurable: true, value: () => undefined },
		setPointerCapture: { configurable: true, value: () => undefined },
	});
});

const createdNovel: Novel = {
	languageCode: "ja",
	novelId: "novel-1",
	novelTitle: "Test Novel",
	novelType: NovelType.original,
	sourceWorkId: "source-created-by-server",
};

const languages: Language[] = [
	{ languageCode: "en", languageName: "English" },
	{ languageCode: "ja", languageName: "Japanese" },
];

function fileWithText(contents: string, name = "chapters.json") {
	const file = new File([contents], name, { type: "application/json" });
	Object.defineProperty(file, "text", {
		configurable: true,
		value: () => Promise.resolve(contents),
	});
	return file;
}

function txtFileWithText(contents: string, name = "novel.txt") {
	const bytes = new TextEncoder().encode(contents);
	const file = new File([bytes], name, { type: "text/plain" });
	Object.defineProperty(file, "arrayBuffer", {
		configurable: true,
		value: () => Promise.resolve(bytes.buffer),
	});
	return file;
}

function renderDialog(onCreated = vi.fn(), onOpenChange = vi.fn()) {
	return render(
		<MemoryRouter>
			<LanguagesProvider>
				<CreateNovelDialog onCreated={onCreated} onOpenChange={onOpenChange} open />
			</LanguagesProvider>
		</MemoryRouter>,
	);
}

async function openSelect(name: string) {
	const trigger = await screen.findByRole("combobox", { name });
	await waitFor(() => expect(trigger).toBeEnabled());
	fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
}

describe("CreateNovelDialog", () => {
	beforeEach(() => {
		vi.clearAllMocks();
		vi.mocked(readAllLanguagesLanguagesGet).mockResolvedValue({
			data: languages,
			headers: new Headers(),
			status: 200,
		});
		vi.mocked(readSourceWorksSourceWorksGet).mockResolvedValue({
			data: [
				{
					novels: [],
					sourceWork: {
						sourceWorkId: "source-1",
						sourceWorkTitle: "Existing Work",
					},
				},
			],
			headers: new Headers(),
			status: 200,
		});
		vi.mocked(createNovelNovelsPost).mockResolvedValue({
			data: createdNovel,
			headers: new Headers(),
			status: 200,
		});
		vi.mocked(createChaptersByUploadChaptersUploadPost).mockResolvedValue({
			data: [
				{
					chapterId: "chapter-1",
					chapterNum: 1,
					chapterTitle: "One",
					novelId: createdNovel.novelId,
				},
			],
			headers: new Headers(),
			status: 200,
		});
	});

	it("does not query source works until a non-empty search is submitted", async () => {
		renderDialog();

		expect(await screen.findByRole("dialog", { name: "Create novel" })).toBeVisible();
		expect(readSourceWorksSourceWorksGet).not.toHaveBeenCalled();

		fireEvent.change(screen.getByPlaceholderText("Search source works..."), {
			target: { value: "   " },
		});
		fireEvent.click(screen.getByRole("button", { name: "Search" }));
		expect(readSourceWorksSourceWorksGet).not.toHaveBeenCalled();

		fireEvent.change(screen.getByPlaceholderText("Search source works..."), {
			target: { value: "  Existing  " },
		});
		fireEvent.click(screen.getByRole("button", { name: "Search" }));

		await waitFor(() =>
			expect(readSourceWorksSourceWorksGet).toHaveBeenCalledWith({
				retNovels: false,
				titleContains: "Existing",
			}),
		);
	});

	it("blocks creation until the required fields are provided", async () => {
		renderDialog();

		const createButton = await screen.findByRole("button", { name: "Create novel" });
		await waitFor(() => expect(createButton).toBeEnabled());
		fireEvent.click(createButton);

		expect(await screen.findByText("Title is required.")).toBeVisible();
		expect(screen.getByText("Language is required.")).toBeVisible();
		expect(createNovelNovelsPost).not.toHaveBeenCalled();
	});

	it("submits null sourceWorkId by default", async () => {
		const onCreated = vi.fn();
		renderDialog(onCreated);

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		await waitFor(() =>
			expect(createNovelNovelsPost).toHaveBeenCalledWith({
				languageCode: "ja",
				novelAuthor: null,
				novelDescription: null,
				novelTitle: "Test Novel",
				novelType: NovelType.original,
				sourceWorkId: null,
			}),
		);
		expect(onCreated).toHaveBeenCalledWith(createdNovel);
	});

	it("submits the selected source work id", async () => {
		renderDialog();

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.change(screen.getByPlaceholderText("Search source works..."), {
			target: { value: "Existing" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Search" }));
		await openSelect("Source work results");
		fireEvent.click(await screen.findByRole("option", { name: "Existing Work" }));
		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		await waitFor(() =>
			expect(createNovelNovelsPost).toHaveBeenCalledWith(
				expect.objectContaining({ sourceWorkId: "source-1" }),
			),
		);
	});

	it("keeps the form open and preserves its values when creation fails", async () => {
		vi.mocked(createNovelNovelsPost).mockRejectedValueOnce(new Error("offline"));
		renderDialog();

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Keep this title" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "English" }));
		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		expect(await screen.findByText("Could not create the novel.")).toBeVisible();
		expect(screen.getByRole("dialog", { name: "Create novel" })).toBeVisible();
		expect(screen.getByLabelText("Title")).toHaveValue("Keep this title");
	});

	it("uploads the optional chapter file right after creating the novel", async () => {
		const onCreated = vi.fn();
		const onOpenChange = vi.fn();
		renderDialog(onCreated, onOpenChange);

		const file = fileWithText(
			JSON.stringify({
				chapters: [
					{
						chapterContentText: "One",
						chapterIsPublic: true,
						chapterNum: 1,
					},
				],
			}),
		);

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.change(screen.getByLabelText("Chapter file (optional)"), {
			target: { files: [file] },
		});

		expect(await screen.findByText("chapters.json")).toBeVisible();
		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		await waitFor(() =>
			expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalledWith({
				file,
				novelId: createdNovel.novelId,
				version: "v1",
			}),
		);
		expect(onCreated).toHaveBeenCalledWith(createdNovel);
		expect(onOpenChange).toHaveBeenCalledWith(false);
	});

	it("blocks creation while an invalid chapter file is selected and allows clearing it", async () => {
		renderDialog();

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.change(screen.getByLabelText("Chapter file (optional)"), {
			target: { files: [fileWithText('{"chapters":')] },
		});

		expect(await screen.findByRole("alert")).toBeVisible();
		expect(screen.getByRole("button", { name: "Create novel" })).toBeDisabled();
		expect(createNovelNovelsPost).not.toHaveBeenCalled();

		fireEvent.click(screen.getByRole("button", { name: "Clear" }));
		expect(screen.getByRole("button", { name: "Create novel" })).toBeEnabled();
	});

	it("retries only the chapter upload when novel creation succeeds but upload fails", async () => {
		vi.mocked(createChaptersByUploadChaptersUploadPost).mockResolvedValueOnce({
			data: { detail: "A chapter number already exists." },
			headers: new Headers(),
			status: 409,
		});
		const onCreated = vi.fn();
		const onOpenChange = vi.fn();
		renderDialog(onCreated, onOpenChange);

		const file = fileWithText(
			JSON.stringify({
				chapters: [{ chapterContentText: "One", chapterNum: 1 }],
			}),
		);

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.change(screen.getByLabelText("Chapter file (optional)"), {
			target: { files: [file] },
		});
		await screen.findByText("chapters.json");

		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		expect(await screen.findByText("Novel created, but chapter upload failed")).toBeVisible();
		expect(screen.getByText("A chapter number already exists.")).toBeVisible();
		expect(onCreated).toHaveBeenCalledTimes(1);
		expect(onOpenChange).not.toHaveBeenCalledWith(false);

		fireEvent.click(screen.getByRole("button", { name: "Retry upload" }));

		await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
		expect(createNovelNovelsPost).toHaveBeenCalledTimes(1);
		expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalledTimes(2);
		expect(createChaptersByUploadChaptersUploadPost).toHaveBeenLastCalledWith({
			file,
			novelId: createdNovel.novelId,
			version: "v1",
		});
	});

	it("previews and uploads a raw .txt chapter file as V1 JSON after creating the novel", async () => {
		const onCreated = vi.fn();
		const onOpenChange = vi.fn();
		renderDialog(onCreated, onOpenChange);

		const file = txtFileWithText(
			"第1章 启程\n踏上旅途。\n\n第2章 相遇\n新的伙伴。",
			"story.txt",
		);

		fireEvent.change(await screen.findByLabelText("Title"), {
			target: { value: "Test Novel" },
		});
		await openSelect("Language");
		fireEvent.click(await screen.findByRole("option", { name: "Japanese" }));
		fireEvent.change(screen.getByLabelText("Chapter file (optional)"), {
			target: { files: [file] },
		});

		expect(await screen.findByText("第1章 启程")).toBeVisible();
		expect(screen.getByText("第2章 相遇")).toBeVisible();
		fireEvent.click(screen.getByRole("button", { name: "Create novel" }));

		await waitFor(() => expect(createChaptersByUploadChaptersUploadPost).toHaveBeenCalled());
		const submitted = vi.mocked(createChaptersByUploadChaptersUploadPost).mock.calls[0][0];
		expect(submitted.novelId).toBe(createdNovel.novelId);
		expect(submitted.version).toBe("v1");
		expect(submitted.file).toBeInstanceOf(File);
		if (!(submitted.file instanceof File)) {
			throw new Error("Expected uploaded payload to be a File");
		}
		expect(submitted.file.name).toBe("story.json");
		expect(submitted.file.type).toBe("application/json");
		expect(onCreated).toHaveBeenCalledWith(createdNovel);
		expect(onOpenChange).toHaveBeenCalledWith(false);
	});
});
