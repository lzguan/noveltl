import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { NerModelCatalogEntry } from "@/api/models";
import { CreateAutoLabelPanel } from "./CreateAutoLabelPanel";
import type { AutoLabelModelsState } from "./useAutoLabelModels";

const MODELS: readonly NerModelCatalogEntry[] = [
	{
		name: "cluener",
		label: "CLUENER (Chinese RoBERTa)",
		description: "Chinese named entity recognition.",
		paramsSchema: {
			$defs: {
				SepPriority: { enum: [1, 2, 3], type: "integer" },
			},
			additionalProperties: false,
			properties: {
				chunkSize: {
					default: 500,
					exclusiveMinimum: 0,
					maximum: 512,
					type: "integer",
				},
				separators: {
					additionalProperties: { $ref: "#/$defs/SepPriority" },
					propertyNames: { maxLength: 1, minLength: 1 },
					type: "object",
				},
				forceChunk: {
					default: false,
					type: "boolean",
				},
			},
			type: "object",
		},
	},
	{
		name: "do_nothing",
		label: "Do Nothing",
		description: "No-op test model.",
		paramsSchema: {
			additionalProperties: false,
			properties: {},
			type: "object",
		},
	},
];

const READY_STATE: AutoLabelModelsState = {
	status: "ready",
	models: MODELS,
};

beforeAll(() => {
	Object.defineProperties(HTMLElement.prototype, {
		hasPointerCapture: { configurable: true, value: () => false },
		releasePointerCapture: { configurable: true, value: () => undefined },
		scrollIntoView: { configurable: true, value: () => undefined },
		setPointerCapture: { configurable: true, value: () => undefined },
	});
});

async function selectModel(label: string) {
	const trigger = screen.getByRole("combobox", { name: "Model" });
	fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
	fireEvent.click(await screen.findByRole("option", { name: label }));
}

describe("CreateAutoLabelPanel", () => {
	it("shows an unavailable notice with Retry when NER is unreachable", () => {
		const onReloadModels = vi.fn();
		render(
			<CreateAutoLabelPanel
				modelsState={{ status: "unavailable", reason: "unreachable" }}
				onReloadModels={onReloadModels}
				onCreateRun={vi.fn(() => null)}
				onCancel={vi.fn()}
			/>,
		);

		expect(screen.getByText("NER service is unavailable")).toBeVisible();
		fireEvent.click(screen.getByRole("button", { name: "Retry" }));
		expect(onReloadModels).toHaveBeenCalledOnce();
	});

	it("shows a not-configured notice without Retry when NER is unconfigured", () => {
		render(
			<CreateAutoLabelPanel
				modelsState={{ status: "unavailable", reason: "not_configured" }}
				onReloadModels={vi.fn()}
				onCreateRun={vi.fn(() => null)}
				onCancel={vi.fn()}
			/>,
		);

		expect(screen.getByText("Autolabeling is not configured")).toBeVisible();
		expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
	});

	it("disables creation until a model is selected", () => {
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={vi.fn(() => null)}
				onCancel={vi.fn()}
			/>,
		);

		expect(screen.getByRole("button", { name: "Advanced Settings" })).toBeDisabled();
		expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
	});

	it("submits dynamic schema defaults and the chapter range", async () => {
		const onCreateRun = vi.fn(async () => null);
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={onCreateRun}
				onCancel={vi.fn()}
			/>,
		);

		await selectModel("CLUENER (Chinese RoBERTa)");
		expect(screen.getByText("Chinese named entity recognition.")).toBeVisible();
		fireEvent.change(screen.getByRole("textbox", { name: "Start chapter" }), {
			target: { value: "2" },
		});
		fireEvent.change(screen.getByRole("textbox", { name: "End chapter" }), {
			target: { value: "8" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Create" }));

		expect(onCreateRun).toHaveBeenCalledWith(
			"cluener",
			{ chunkSize: 500, forceChunk: false },
			{ start: 2, end: 8 },
		);
		await waitFor(() =>
			expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent(
				"Select a model...",
			),
		);
	});

	it("disables creation while advanced parameters are invalid", async () => {
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={vi.fn(() => null)}
				onCancel={vi.fn()}
			/>,
		);

		await selectModel("CLUENER (Chinese RoBERTa)");
		fireEvent.click(screen.getByRole("button", { name: "Advanced Settings" }));
		fireEvent.change(screen.getByRole("spinbutton", { name: "Chunk Size" }), {
			target: { value: "513" },
		});

		await waitFor(() => expect(screen.getByRole("button", { name: "Create" })).toBeDisabled());
	});

	it("creates models without advanced fields using empty params", async () => {
		const onCreateRun = vi.fn(async () => null);
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={onCreateRun}
				onCancel={vi.fn()}
			/>,
		);

		await selectModel("Do Nothing");
		expect(screen.getByRole("button", { name: "Advanced Settings" })).toBeDisabled();
		fireEvent.click(screen.getByRole("button", { name: "Create" }));

		expect(onCreateRun).toHaveBeenCalledWith(
			"do_nothing",
			{},
			{ start: undefined, end: undefined },
		);
		await waitFor(() =>
			expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent(
				"Select a model...",
			),
		);
	});

	it("keeps form inputs and displays an alert when creation fails", async () => {
		const onCreateRun = vi.fn(async () => "Could not start the autolabel run.");
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={onCreateRun}
				onCancel={vi.fn()}
			/>,
		);

		await selectModel("Do Nothing");
		fireEvent.change(screen.getByRole("textbox", { name: "Start chapter" }), {
			target: { value: "3" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Create" }));

		expect(await screen.findByRole("alert")).toHaveTextContent(
			"Could not start the autolabel run.",
		);
		expect(screen.getByRole("textbox", { name: "Start chapter" })).toHaveValue("3");
		expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("Do Nothing");
	});

	it("resets inputs and invokes onCancel when Cancel is clicked", async () => {
		const onCancel = vi.fn();
		render(
			<CreateAutoLabelPanel
				modelsState={READY_STATE}
				onReloadModels={vi.fn()}
				onCreateRun={vi.fn(() => null)}
				onCancel={onCancel}
			/>,
		);

		await selectModel("Do Nothing");
		fireEvent.change(screen.getByRole("textbox", { name: "Start chapter" }), {
			target: { value: "5" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

		expect(onCancel).toHaveBeenCalledOnce();
		expect(screen.getByRole("textbox", { name: "Start chapter" })).toHaveValue("");
		expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent(
			"Select a model...",
		);
	});
});
