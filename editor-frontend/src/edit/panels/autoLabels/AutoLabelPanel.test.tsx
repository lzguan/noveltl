import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import {
	createLabelPromotionLabelGroupsLabelGroupIdLabelPromotionsPost,
	pauseAutolabelRunAutoLabelRunsRunIdPausePost,
	readAutolabelModelsAutoLabelModelsGet,
	readAutoLabelRunsAutoLabelRunsGet,
	readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet,
	readLabelPromotionsNovelsNovelIdLabelPromotionsGet,
} from "@/api/endpoints/default/default";
import type { AutoLabelRun } from "@/api/models";
import { Prov } from "../../controller/types/helperTypes";
import { LGProvId } from "../../controller/types/idTypes";
import type { LabelGroupView } from "../../hooks/useTrackedLabelGroups";
import { AutoLabelPanel } from "./AutoLabelPanel";

vi.mock("@/api/endpoints/default/default", () => ({
	cancelAutolabelRunAutoLabelRunsRunIdCancelPost: vi.fn(),
	createAutolabelsAutoLabelsPost: vi.fn(),
	createLabelPromotionLabelGroupsLabelGroupIdLabelPromotionsPost: vi.fn(),
	pauseAutolabelRunAutoLabelRunsRunIdPausePost: vi.fn(),
	readAutolabelModelsAutoLabelModelsGet: vi.fn(),
	readAutoLabelRunsAutoLabelRunsGet: vi.fn(),
	readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet: vi.fn(),
	readLabelPromotionsNovelsNovelIdLabelPromotionsGet: vi.fn(),
	resumeAutolabelRunAutoLabelRunsRunIdResumePost: vi.fn(),
}));

const readModels = vi.mocked(readAutolabelModelsAutoLabelModelsGet);
const readRuns = vi.mocked(readAutoLabelRunsAutoLabelRunsGet);
const readRunAutoLabels = vi.mocked(readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet);
const readPromotions = vi.mocked(readLabelPromotionsNovelsNovelIdLabelPromotionsGet);
const createPromotion = vi.mocked(createLabelPromotionLabelGroupsLabelGroupIdLabelPromotionsPost);
const pauseRun = vi.mocked(pauseAutolabelRunAutoLabelRunsRunIdPausePost);

const RUN_B: AutoLabelRun = {
	createdAt: "2026-01-01T00:00:00Z",
	modelName: "do_nothing",
	modelParams: {},
	novelId: "novel-1",
	runId: "22222222-0000-0000-0000-000000000002",
	status: "complete",
	triggeredBy: "user-1",
};

const NAMES_ID = LGProvId("00000000-0000-0000-0000-000000000005");
const PLACES_ID = LGProvId("00000000-0000-0000-0000-000000000006");

function labelGroup(labelGroupName: string): LabelGroupView {
	return { labelGroup: Prov({ labelGroupName }), color: 0, visible: true, status: "ready" };
}

const LABEL_GROUPS: [LGProvId, LabelGroupView][] = [
	[NAMES_ID, labelGroup("Names")],
	[PLACES_ID, labelGroup("Places")],
];

beforeEach(() => {
	readModels.mockReset();
	readRuns.mockReset();
	readRunAutoLabels.mockReset();
	readPromotions.mockReset();
	createPromotion.mockReset();
	pauseRun.mockReset();
	readModels.mockResolvedValue({
		status: 200,
		data: { available: true, models: [], reason: null },
		headers: new Headers(),
	});
	readRuns.mockResolvedValue({ status: 200, data: [RUN_B], headers: new Headers() });
	readRunAutoLabels.mockResolvedValue({ status: 200, data: [], headers: new Headers() });
	readPromotions.mockResolvedValue({ status: 200, data: [], headers: new Headers() });
});

async function openPromoteDialog() {
	const card = await screen.findByRole("article");
	fireEvent.click(within(card).getByRole("button", { name: "Promote" }));
	return within(await screen.findByRole("dialog"));
}

describe("AutoLabelPanel", () => {
	it("promotes a run from its card action button into the chosen label group", async () => {
		const setActive = vi.fn();
		createPromotion.mockResolvedValueOnce({
			status: 202,
			data: { promotionId: "promo-1", itemCount: 2 },
			headers: new Headers(),
		});

		render(
			<AutoLabelPanel
				novelId="novel-1"
				labelGroupServerId={(id) => (id === NAMES_ID ? "lg-names" : "lg-places")}
				onLabelGroupPromoted={vi.fn()}
				chapterNumByServerId={new Map()}
				currentChapterId={null}
				openChapterContentIds={new Map()}
				labelGroups={LABEL_GROUPS}
				activeId={NAMES_ID}
				setActive={setActive}
				previewLoading={false}
				onSelectedRunChange={vi.fn()}
			/>,
		);

		const dialog = await openPromoteDialog();
		expect(dialog.getByRole("combobox", { name: "Label group" })).toHaveTextContent("Names");
		expect(
			dialog.getByRole("switch", { name: "Skip chapters with existing labels" }),
		).toBeChecked();
		fireEvent.change(dialog.getByLabelText("Start chapter"), { target: { value: "2" } });
		fireEvent.click(dialog.getByRole("button", { name: "Promote" }));

		await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
		expect(createPromotion).toHaveBeenCalledWith("lg-names", {
			runId: RUN_B.runId,
			start: 2,
			end: null,
			skipExistingLabels: true,
		});
		expect(setActive).toHaveBeenCalledWith(NAMES_ID);
	});

	it("allows opting into promoting into chapters that already have labels", async () => {
		createPromotion.mockResolvedValueOnce({
			status: 202,
			data: { promotionId: "promo-2", itemCount: 3 },
			headers: new Headers(),
		});

		render(
			<AutoLabelPanel
				novelId="novel-1"
				labelGroupServerId={() => "lg-names"}
				onLabelGroupPromoted={vi.fn()}
				chapterNumByServerId={new Map()}
				currentChapterId={null}
				openChapterContentIds={new Map()}
				labelGroups={LABEL_GROUPS}
				activeId={NAMES_ID}
				setActive={vi.fn()}
				previewLoading={false}
				onSelectedRunChange={vi.fn()}
			/>,
		);

		const dialog = await openPromoteDialog();
		fireEvent.click(dialog.getByRole("switch", { name: "Skip chapters with existing labels" }));
		fireEvent.click(dialog.getByRole("button", { name: "Promote" }));

		await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
		expect(createPromotion).toHaveBeenCalledWith("lg-names", {
			runId: RUN_B.runId,
			start: null,
			end: null,
			skipExistingLabels: false,
		});
	});

	it("keeps the dialog open and shows an error when a promotion cannot start", async () => {
		const setActive = vi.fn();
		createPromotion.mockResolvedValueOnce({
			status: 409,
			data: { detail: "Already running" },
			headers: new Headers(),
		});

		render(
			<AutoLabelPanel
				novelId="novel-1"
				labelGroupServerId={() => "lg-names"}
				onLabelGroupPromoted={vi.fn()}
				chapterNumByServerId={new Map()}
				currentChapterId={null}
				openChapterContentIds={new Map()}
				labelGroups={LABEL_GROUPS}
				activeId={NAMES_ID}
				setActive={setActive}
				previewLoading={false}
				onSelectedRunChange={vi.fn()}
			/>,
		);

		const dialog = await openPromoteDialog();
		fireEvent.click(dialog.getByRole("button", { name: "Promote" }));

		expect(await dialog.findByRole("alert")).toHaveTextContent(
			"This run is already being promoted into that label group.",
		);
		expect(screen.getByRole("dialog")).toBeInTheDocument();
		expect(setActive).not.toHaveBeenCalled();
	});

	it("opens run details in a dialog, loads chapter statuses, and controls active runs", async () => {
		const activeRun: AutoLabelRun = {
			...RUN_B,
			status: "active",
			modelParams: { chunkSize: 500 },
		};
		const pausedRun: AutoLabelRun = { ...activeRun, status: "paused" };
		readRuns.mockResolvedValue({ status: 200, data: [activeRun], headers: new Headers() });
		readRunAutoLabels.mockResolvedValue({
			status: 200,
			data: [
				{
					chapterId: "ch-1",
					autoLabelMeta: {
						autoLabelId: "al-1",
						runId: activeRun.runId,
						chapterContentId: "cc-1",
						autoLabelStatus: "done",
						autoLabelMessage: null,
						autoLabelLastJobId: null,
					},
				},
			],
			headers: new Headers(),
		});
		pauseRun.mockResolvedValueOnce({ status: 200, data: pausedRun, headers: new Headers() });

		render(
			<AutoLabelPanel
				novelId="novel-1"
				labelGroupServerId={() => "lg-names"}
				onLabelGroupPromoted={vi.fn()}
				chapterNumByServerId={new Map([["ch-1", 1]])}
				currentChapterId="ch-1"
				openChapterContentIds={new Map([["ch-1", "cc-1"]])}
				labelGroups={LABEL_GROUPS}
				activeId={NAMES_ID}
				setActive={vi.fn()}
				previewLoading={false}
				onSelectedRunChange={vi.fn()}
			/>,
		);

		const detailsButton = await screen.findByRole("button", {
			name: "Show details for Run 22222222",
		});
		fireEvent.click(detailsButton);

		const dialog = within(await screen.findByRole("dialog"));
		expect(await dialog.findByText("Ch. 1")).toBeVisible();
		expect(dialog.getByText("chunkSize: 500")).toBeVisible();

		fireEvent.click(dialog.getByRole("button", { name: "Pause" }));
		await waitFor(() => expect(pauseRun).toHaveBeenCalledWith(activeRun.runId));
		expect(await dialog.findByText("paused")).toBeVisible();
	});

	it("shows a centered empty state with Create run and Reload actions and opens the create dialog", async () => {
		readRuns.mockResolvedValue({ status: 200, data: [], headers: new Headers() });

		render(
			<AutoLabelPanel
				novelId="novel-1"
				labelGroupServerId={() => "lg-names"}
				onLabelGroupPromoted={vi.fn()}
				chapterNumByServerId={new Map()}
				currentChapterId={null}
				openChapterContentIds={new Map()}
				labelGroups={LABEL_GROUPS}
				activeId={NAMES_ID}
				setActive={vi.fn()}
				previewLoading={false}
				onSelectedRunChange={vi.fn()}
			/>,
		);

		expect(await screen.findByText("No autolabel runs yet")).toBeVisible();
		const reloadButton = screen.getByRole("button", { name: "Reload" });
		fireEvent.click(reloadButton);
		await waitFor(() => expect(readRuns).toHaveBeenCalledTimes(2));

		fireEvent.click(screen.getByRole("button", { name: "Create run" }));
		const dialog = within(await screen.findByRole("dialog"));
		expect(dialog.getByText("Create autolabel run")).toBeVisible();
		await waitFor(() => expect(readModels).toHaveBeenCalledTimes(1));
	});
});
