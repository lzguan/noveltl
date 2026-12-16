import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readAllLanguagesLanguagesGet } from "@/api/endpoints/default/default";
import { LanguagesProvider, useLanguages } from "./LanguagesContext";

vi.mock("@/api/endpoints/default/default", () => ({
	readAllLanguagesLanguagesGet: vi.fn(),
}));

const readLanguages = vi.mocked(readAllLanguagesLanguagesGet);

function Consumer() {
	const { languages, reloadLanguages } = useLanguages();
	if (languages.status === "loading" || languages.status === "idle") {
		return <p>Loading</p>;
	}
	if (languages.status === "error") {
		return (
			<div>
				<p role="alert">{languages.message}</p>
				<button type="button" onClick={() => void reloadLanguages()}>
					Retry
				</button>
			</div>
		);
	}
	return (
		<ul>
			{languages.data.map((lang) => (
				<li key={lang.languageCode}>{lang.languageName}</li>
			))}
		</ul>
	);
}

describe("LanguagesProvider", () => {
	beforeEach(() => {
		readLanguages.mockReset();
	});

	it("loads languages once and shares them across consumers", async () => {
		readLanguages.mockResolvedValueOnce({
			status: 200,
			data: [
				{ languageCode: "en", languageName: "English" },
				{ languageCode: "ja", languageName: "Japanese" },
			],
			headers: new Headers(),
		});

		render(
			<LanguagesProvider>
				<Consumer />
				<Consumer />
			</LanguagesProvider>,
		);

		await waitFor(() => expect(screen.getAllByText("English")).toHaveLength(2));
		expect(screen.getAllByText("Japanese")).toHaveLength(2);
		expect(readLanguages).toHaveBeenCalledTimes(1);
	});

	it("exposes load errors and supports retrying", async () => {
		readLanguages
			.mockRejectedValueOnce(new Error("Backend unavailable."))
			.mockResolvedValueOnce({
				status: 200,
				data: [{ languageCode: "zh", languageName: "Chinese" }],
				headers: new Headers(),
			});

		render(
			<LanguagesProvider>
				<Consumer />
			</LanguagesProvider>,
		);

		expect(await screen.findByRole("alert")).toHaveTextContent("Backend unavailable.");
		fireEvent.click(screen.getByRole("button", { name: "Retry" }));
		expect(await screen.findByText("Chinese")).toBeVisible();
		expect(readLanguages).toHaveBeenCalledTimes(2);
	});
});
