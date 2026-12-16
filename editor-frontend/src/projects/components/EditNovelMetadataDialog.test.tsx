import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { NovelType, type Novel } from "@/api/models";
import { EditNovelMetadataDialog } from "./EditNovelMetadataDialog";

afterEach(() => {
	vi.unstubAllGlobals();
});

const baseNovel: Novel = {
	novelId: "novel-1",
	novelTitle: "Original Title",
	novelAuthor: "Original Author",
	novelDescription: "Original synopsis",
	novelType: NovelType.translation,
	sourceWorkId: "work-1",
	languageCode: "en",
};

describe("EditNovelMetadataDialog", () => {
	it("submits updated novel metadata and clears blank optional fields to null", async () => {
		const patchPayloads: unknown[] = [];
		const updatedNovel: Novel = {
			...baseNovel,
			novelTitle: "Updated Title",
			novelAuthor: null,
			novelDescription: "New synopsis",
		};
		vi.stubGlobal(
			"fetch",
			vi.fn(async (url: string, options?: RequestInit) => {
				const parsed = new URL(url, "http://localhost");
				if (parsed.pathname === "/api/novels/novel-1" && options?.method === "PATCH") {
					patchPayloads.push(JSON.parse(String(options.body ?? "{}")));
					return Response.json(updatedNovel);
				}
				return Response.json({ detail: "Not found" }, { status: 404 });
			}),
		);

		const onClose = vi.fn();
		const onUpdated = vi.fn();
		render(
			<EditNovelMetadataDialog novel={baseNovel} onClose={onClose} onUpdated={onUpdated} />,
		);

		fireEvent.change(screen.getByLabelText("Title"), {
			target: { value: "  Updated Title  " },
		});
		fireEvent.change(screen.getByLabelText("Author (optional)"), { target: { value: "   " } });
		fireEvent.change(screen.getByLabelText("Description (optional)"), {
			target: { value: "New synopsis" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

		await waitFor(() => expect(onUpdated).toHaveBeenCalledWith(updatedNovel));
		expect(onClose).toHaveBeenCalledTimes(1);
		expect(patchPayloads).toEqual([
			{
				novelTitle: "Updated Title",
				novelAuthor: null,
				novelDescription: "New synopsis",
			},
		]);
	});

	it("shows an error when the update request fails", async () => {
		vi.stubGlobal(
			"fetch",
			vi.fn(async () =>
				Response.json({ detail: "Insufficient permissions." }, { status: 401 }),
			),
		);

		const onClose = vi.fn();
		const onUpdated = vi.fn();
		render(
			<EditNovelMetadataDialog novel={baseNovel} onClose={onClose} onUpdated={onUpdated} />,
		);

		fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

		expect(await screen.findByRole("alert")).toHaveTextContent("Insufficient permissions.");
		expect(onUpdated).not.toHaveBeenCalled();
		expect(onClose).not.toHaveBeenCalled();
	});
});
