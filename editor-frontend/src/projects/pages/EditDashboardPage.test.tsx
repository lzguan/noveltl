import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import {
	readAllLanguagesLanguagesGet,
	readNovelsMineNovelsMineGet,
	updateNovelNovelsNovelIdPatch,
} from "@/api/endpoints/default/default";
import { NovelType, type Novel } from "@/api/models";
import { LanguagesProvider } from "@/languages/LanguagesContext";
import { EditDashboardPage } from "./EditDashboardPage";

vi.mock("@/api/endpoints/default/default", () => ({
	createChaptersByUploadChaptersUploadPost: vi.fn(),
	createNovelNovelsPost: vi.fn(),
	readAllLanguagesLanguagesGet: vi.fn(),
	readNovelsMineNovelsMineGet: vi.fn(),
	readSourceWorksSourceWorksGet: vi.fn(),
	updateNovelNovelsNovelIdPatch: vi.fn(),
}));

const novel: Novel = {
	languageCode: "ja",
	novelId: "00000000-0000-4000-8000-000000000001",
	novelTitle: "Test Novel",
	novelType: NovelType.original,
	sourceWorkId: "00000000-0000-4000-8000-000000000002",
};

function renderDashboard() {
	return render(
		<MemoryRouter>
			<LanguagesProvider>
				<EditDashboardPage />
			</LanguagesProvider>
		</MemoryRouter>,
	);
}

describe("EditDashboardPage", () => {
	beforeEach(() => {
		vi.clearAllMocks();
		vi.mocked(readAllLanguagesLanguagesGet).mockResolvedValue({
			data: [
				{ languageCode: "en", languageName: "English" },
				{ languageCode: "ja", languageName: "Japanese" },
			],
			headers: new Headers(),
			status: 200,
		});
	});

	it("opens the upload dialog with the editable novels", async () => {
		vi.mocked(readNovelsMineNovelsMineGet).mockResolvedValue({
			data: [novel],
			headers: new Headers(),
			status: 200,
		});
		renderDashboard();

		const uploadButton = screen.getByRole("button", { name: "Upload chapters" });
		await waitFor(() => expect(uploadButton).toBeEnabled());
		fireEvent.click(uploadButton);

		expect(await screen.findByRole("dialog", { name: "Upload chapters" })).toBeVisible();
		expect(screen.getByRole("combobox", { name: "Novel" })).toBeVisible();
	});

	it("disables chapter uploads when there are no editable novels", async () => {
		vi.mocked(readNovelsMineNovelsMineGet).mockResolvedValue({
			data: [],
			headers: new Headers(),
			status: 200,
		});
		renderDashboard();

		await screen.findByText("No novels yet");
		expect(screen.getByRole("button", { name: "Upload chapters" })).toBeDisabled();
	});

	it("edits novel metadata from a dashboard card and updates the card in place", async () => {
		vi.mocked(readNovelsMineNovelsMineGet).mockResolvedValue({
			data: [novel],
			headers: new Headers(),
			status: 200,
		});
		vi.mocked(updateNovelNovelsNovelIdPatch).mockResolvedValue({
			data: { ...novel, novelTitle: "Renamed Novel", novelAuthor: "Translator B" },
			headers: new Headers(),
			status: 200,
		});
		renderDashboard();

		fireEvent.click(await screen.findByRole("button", { name: "Edit Test Novel" }));
		fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Renamed Novel" } });
		fireEvent.change(screen.getByLabelText("Author (optional)"), {
			target: { value: "Translator B" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

		expect(await screen.findByText("Renamed Novel")).toBeVisible();
		expect(screen.getByText("Translator B")).toBeVisible();
	});
});
