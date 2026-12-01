import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { NerModelCatalogEntry } from "@/api/models";
import {
	AutoLabelParamsForm,
	type AutoLabelParams,
	createDefaultAutoLabelParams,
} from "./AutoLabelParamsForm";

const CLUENER_MODEL: NerModelCatalogEntry = {
	name: "cluener",
	label: "CLUENER (Chinese RoBERTa)",
	description: "Chinese NER model",
	paramsSchema: {
		$defs: {
			SepPriority: {
				enum: [1, 2, 3],
				title: "SepPriority",
				type: "integer",
			},
		},
		additionalProperties: false,
		properties: {
			chunkSize: {
				default: 500,
				exclusiveMinimum: 0,
				maximum: 512,
				title: "Chunksize",
				type: "integer",
			},
			separators: {
				additionalProperties: { $ref: "#/$defs/SepPriority" },
				default: { "\n": 1, "!": 2, ",": 3 },
				propertyNames: { maxLength: 1, minLength: 1 },
				title: "Separators",
				type: "object",
			},
			forceChunk: {
				default: false,
				title: "Forcechunk",
				type: "boolean",
			},
		},
		title: "CluenerParams",
		type: "object",
	},
};

beforeAll(() => {
	Object.defineProperties(HTMLElement.prototype, {
		hasPointerCapture: { configurable: true, value: () => false },
		releasePointerCapture: { configurable: true, value: () => undefined },
		scrollIntoView: { configurable: true, value: () => undefined },
		setPointerCapture: { configurable: true, value: () => undefined },
	});
});

function Harness({
	model = CLUENER_MODEL,
	onChange = vi.fn(),
	onValidityChange = vi.fn(),
}: {
	model?: NerModelCatalogEntry;
	onChange?: (value: AutoLabelParams) => void;
	onValidityChange?: (valid: boolean) => void;
}) {
	const [value, setValue] = useState(() => createDefaultAutoLabelParams(model));

	return (
		<AutoLabelParamsForm
			model={model}
			value={value}
			onChange={(next) => {
				setValue(next);
				onChange(next);
			}}
			onValidityChange={onValidityChange}
		/>
	);
}

describe("AutoLabelParamsForm", () => {
	it("renders schema defaults with custom separator priority rows", () => {
		render(<Harness />);

		expect(screen.getByRole("spinbutton", { name: "Chunk Size" })).toHaveValue(500);
		expect(screen.getByRole("checkbox", { name: "Force Chunk" })).not.toBeChecked();
		expect(screen.getAllByLabelText(/^Separator \d+$/)).toHaveLength(3);
		expect(screen.getByLabelText("Separator 1")).toHaveValue("\\n");
		expect(
			screen.getByRole("combobox", { name: "Priority for separator \\n" }),
		).toHaveTextContent("HIGH");
	});

	it("reports schema constraint failures", async () => {
		const onValidityChange = vi.fn();
		render(<Harness onValidityChange={onValidityChange} />);

		fireEvent.change(screen.getByRole("spinbutton", { name: "Chunk Size" }), {
			target: { value: "513" },
		});

		await waitFor(() => expect(onValidityChange).toHaveBeenLastCalledWith(false));
		expect(screen.getByText(/must be <= 512/i)).toBeVisible();
	});

	it("supports adding and removing separators while rejecting invalid keys", async () => {
		const onChange = vi.fn();
		const onValidityChange = vi.fn();
		render(<Harness onChange={onChange} onValidityChange={onValidityChange} />);

		fireEvent.click(screen.getByRole("button", { name: "Add separator" }));
		expect(screen.getByText("Enter exactly one character.")).toBeVisible();
		expect(onValidityChange).toHaveBeenLastCalledWith(false);

		fireEvent.change(screen.getByLabelText("Separator 4"), {
			target: { value: "|" },
		});
		await waitFor(() => expect(onValidityChange).toHaveBeenLastCalledWith(true));
		expect(onChange).toHaveBeenLastCalledWith(
			expect.objectContaining({
				separators: expect.objectContaining({ "|": 3 }),
			}),
		);

		fireEvent.click(screen.getByRole("button", { name: "Remove separator |" }));
		expect(screen.queryByLabelText("Separator 4")).not.toBeInTheDocument();
	});

	it("rejects duplicate separator characters without overwriting the stored map", () => {
		const onChange = vi.fn();
		const onValidityChange = vi.fn();
		render(<Harness onChange={onChange} onValidityChange={onValidityChange} />);

		fireEvent.change(screen.getByLabelText("Separator 1"), {
			target: { value: "!" },
		});

		expect(screen.getAllByText("Separator characters must be unique.")).toHaveLength(2);
		expect(onValidityChange).toHaveBeenLastCalledWith(false);
		expect(onChange).not.toHaveBeenCalled();
	});
});
