import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import {
	addMemoryJobMemoryAgentJobsPost,
	readMemoryJobFormSpecMemoryAgentJobsFormSpecGet,
} from "@/api/endpoints/default/default";
import type { FormSpec } from "@/api/models";
import { CreateMemoryJobForm } from "./CreateMemoryJobForm";

vi.mock("@/api/endpoints/default/default", () => ({
	addMemoryJobMemoryAgentJobsPost: vi.fn(),
	readMemoryJobFormSpecMemoryAgentJobsFormSpecGet: vi.fn(),
}));

class ResizeObserverMock implements ResizeObserver {
	disconnect() {}
	observe() {}
	unobserve() {}
}

beforeAll(() => {
	globalThis.ResizeObserver = ResizeObserverMock;
});

const modelOptions = [
	{ value: "deepseek:deepseek-v4-flash-low", label: "DeepSeek V4 Flash (Low thinking)" },
	{ value: "deepseek:deepseek-v4-flash-none", label: "DeepSeek V4 Flash (No thinking)" },
];

const standardTracking = {
	trackSummaries: true,
	trackTerms: true,
	trackDefinitions: true,
	trackArtifacts: false,
	trackRelations: true,
	trackAliases: true,
	trackEvents: true,
	trackGender: true,
	trackGenderPerceptions: false,
	trackGenderEvents: false,
	trackCharacterAttributes: true,
	trackAppearance: false,
	trackCultivation: false,
	trackImpersonation: false,
};

const sampleSpec: FormSpec = {
	defaults: {
		recordMemories: true,
		recordModel: "deepseek:deepseek-v4-flash-low",
		...standardTracking,
		genderEventsKeepFirst: 1,
		genderEventsKeepRolling: 3,
		summarizeConventions: true,
		conventionsModel: "deepseek:deepseek-v4-flash-low",
		translateTerms: true,
		translationModel: "deepseek:deepseek-v4-flash-low",
		includeConventions: true,
	},
	nodes: [
		{
			kind: "toggle",
			id: "recordMemories",
			label: "Record memories",
			children: [
				{ kind: "select", id: "recordModel", label: "Model", options: modelOptions },
				{
					kind: "presets",
					label: "Tracking preset",
					presets: [
						{
							id: "standard",
							label: "Standard",
							description: "Core tracking.",
							values: standardTracking,
						},
						{
							id: "gender-bend",
							label: "Gender-bend",
							description: "Gender perceptions and events.",
							values: {
								...standardTracking,
								trackGenderPerceptions: true,
								trackGenderEvents: true,
								trackImpersonation: true,
							},
						},
					],
				},
				{
					kind: "section",
					title: "Customize categories",
					collapsible: true,
					defaultOpen: false,
					children: [
						{ kind: "toggle", id: "trackSummaries", label: "Continuity summaries" },
						{
							kind: "toggle",
							id: "trackGender",
							label: "Gender",
							children: [
								{
									kind: "toggle",
									id: "trackGenderPerceptions",
									label: "Gender perceptions",
								},
								{
									kind: "toggle",
									id: "trackGenderEvents",
									label: "Gender events",
									children: [
										{
											kind: "number",
											id: "genderEventsKeepFirst",
											label: "Keep first",
											integer: true,
											min: 0,
											max: 20,
										},
										{
											kind: "number",
											id: "genderEventsKeepRolling",
											label: "Keep recent",
											integer: true,
											min: 0,
											max: 20,
										},
									],
								},
							],
						},
					],
				},
			],
		},
		{
			kind: "toggle",
			id: "summarizeConventions",
			label: "Summarize naming conventions",
			children: [
				{
					kind: "select",
					id: "conventionsModel",
					label: "Conventions model",
					options: modelOptions,
				},
			],
		},
		{
			kind: "toggle",
			id: "translateTerms",
			label: "Translate glossary terms",
			children: [
				{
					kind: "select",
					id: "translationModel",
					label: "Term translation model",
					options: modelOptions,
				},
				{
					kind: "toggle",
					id: "includeConventions",
					label: "Follow naming conventions",
				},
			],
		},
	],
};

beforeEach(() => {
	vi.clearAllMocks();
	vi.mocked(readMemoryJobFormSpecMemoryAgentJobsFormSpecGet).mockResolvedValue({
		data: sampleSpec,
		headers: new Headers(),
		status: 200,
	});
	vi.mocked(addMemoryJobMemoryAgentJobsPost).mockResolvedValue({
		data: {
			claimExpiresAt: null,
			createdAt: "2026-09-03T00:00:00Z",
			jobParams: {
				version: 3,
				stages: [
					{
						stageName: "record_memories",
						modelName: "deepseek:deepseek-v4-flash-low",
						toolsets: {},
					},
				],
			},
			memoryGroupId: "group-1",
			memoryJobId: "job-1",
			updatedAt: "2026-09-03T00:00:00Z",
		},
		headers: new Headers(),
		status: 201,
	});
});

it("shows form-spec request failures instead of rendering the form", async () => {
	vi.mocked(readMemoryJobFormSpecMemoryAgentJobsFormSpecGet).mockResolvedValueOnce({
		data: { detail: "Could not validate credentials" },
		headers: new Headers(),
		status: 401,
	});

	render(
		<CreateMemoryJobForm memoryGroupId="group-1" onCreated={vi.fn()} closeDialog={vi.fn()} />,
	);

	expect(await screen.findByText("Could not validate credentials")).toBeVisible();
	expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});

it("applies presets, edits nested retention inputs, and submits MemoryJobUIConfig", async () => {
	const onCreated = vi.fn().mockResolvedValue(undefined);
	render(
		<CreateMemoryJobForm memoryGroupId="group-1" onCreated={onCreated} closeDialog={vi.fn()} />,
	);

	fireEvent.click(await screen.findByRole("radio", { name: "Gender-bend" }));
	fireEvent.click(screen.getByRole("button", { name: /Customize categories/ }));
	fireEvent.change(screen.getByRole("spinbutton", { name: "Keep first" }), {
		target: { value: "4" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Create job" }));

	await waitFor(() =>
		expect(addMemoryJobMemoryAgentJobsPost).toHaveBeenCalledWith({
			endChapterNum: null,
			memoryGroupId: "group-1",
			startChapterNum: null,
			config: {
				...sampleSpec.defaults,
				trackGenderPerceptions: true,
				trackGenderEvents: true,
				trackImpersonation: true,
				genderEventsKeepFirst: 4,
			},
		}),
	);
	expect(onCreated).toHaveBeenCalledWith("job-1");
});

it("can create a conventions-only job", async () => {
	render(
		<CreateMemoryJobForm memoryGroupId="group-1" onCreated={vi.fn()} closeDialog={vi.fn()} />,
	);
	fireEvent.click(await screen.findByRole("checkbox", { name: "Record memories" }));
	fireEvent.click(screen.getByRole("checkbox", { name: "Translate glossary terms" }));
	expect(screen.getByLabelText("Conventions model")).toBeVisible();
	fireEvent.click(screen.getByRole("button", { name: "Create job" }));
	await waitFor(() =>
		expect(addMemoryJobMemoryAgentJobsPost).toHaveBeenCalledWith({
			memoryGroupId: "group-1",
			startChapterNum: null,
			endChapterNum: null,
			config: {
				...sampleSpec.defaults,
				recordMemories: false,
				translateTerms: false,
			},
		}),
	);
});

it("requires at least one stage", async () => {
	render(
		<CreateMemoryJobForm memoryGroupId="group-1" onCreated={vi.fn()} closeDialog={vi.fn()} />,
	);
	fireEvent.click(await screen.findByRole("checkbox", { name: "Record memories" }));
	fireEvent.click(screen.getByRole("checkbox", { name: "Summarize naming conventions" }));
	fireEvent.click(screen.getByRole("checkbox", { name: "Translate glossary terms" }));
	fireEvent.click(screen.getByRole("button", { name: "Create job" }));
	expect(await screen.findByText("Select at least one stage.")).toBeVisible();
	expect(addMemoryJobMemoryAgentJobsPost).not.toHaveBeenCalled();
});
