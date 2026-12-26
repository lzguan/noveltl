import { fireEvent, render, screen } from "@testing-library/react";

import type { FormSpec } from "@/api/models";
import { ConfigFormRenderer } from "./ConfigFormRenderer";
import { parseFastApiFieldErrors, useConfigForm } from "./useConfigForm";

beforeAll(() => {
	vi.stubGlobal(
		"ResizeObserver",
		class {
			observe() {}
			unobserve() {}
			disconnect() {}
		},
	);
});

const sampleSpec: FormSpec = {
	defaults: {
		onlyMentioned: true,
		expandAliases: true,
		categories: ["gender", "relations"],
		requireAll: true,
		keepFirst: 1,
		model: "qwen-flash",
	},
	nodes: [
		{
			kind: "presets",
			label: "Preset",
			presets: [
				{
					id: "standard",
					label: "Standard",
					description: "Balanced defaults.",
					values: {
						onlyMentioned: true,
						expandAliases: true,
						categories: ["gender", "relations"],
						requireAll: true,
					},
				},
				{
					id: "lean",
					label: "Lean",
					description: "Minimal set.",
					values: {
						onlyMentioned: true,
						expandAliases: false,
						categories: ["gender"],
					},
				},
			],
		},
		{
			kind: "toggle",
			id: "onlyMentioned",
			label: "Only mentioned",
			children: [
				{
					kind: "toggle",
					id: "expandAliases",
					label: "Include aliased terms",
					children: [
						{
							kind: "number",
							id: "keepFirst",
							label: "Keep first",
							integer: true,
							min: 0,
							max: 20,
						},
					],
				},
			],
		},
		{
			kind: "checklist",
			id: "categories",
			label: "Categories",
			options: [
				{ value: "gender", label: "Gender" },
				{
					value: "relations",
					label: "Relations",
					children: [
						{
							kind: "toggle",
							id: "requireAll",
							label: "Only when all involved terms appear",
							disabledWhen: { fieldId: "onlyMentioned", equals: false },
						},
					],
				},
			],
		},
		{
			kind: "select",
			id: "model",
			label: "Model",
			options: [
				{ value: "qwen-flash", label: "Qwen Flash" },
				{ value: "qwen-plus", label: "Qwen Plus" },
			],
		},
	],
};

function TestHarness({
	onInspect,
}: {
	onInspect?: (values: ReturnType<typeof useConfigForm>["values"]) => void;
}) {
	const form = useConfigForm(sampleSpec);
	return (
		<div>
			<ConfigFormRenderer spec={sampleSpec} form={form} />
			<button type="button" onClick={() => onInspect?.(form.values)}>
				Inspect
			</button>
			<button type="button" onClick={() => form.startAction("Asking AI…")}>
				Start AI
			</button>
			<button
				type="button"
				onClick={() => form.finishAction({ patch: { model: "qwen-plus" } })}
			>
				Finish AI
			</button>
			<button
				type="button"
				onClick={() =>
					form.failAction("Validation failed", {
						keepFirst: "Must be <= 20",
					})
				}
			>
				Fail action
			</button>
		</div>
	);
}

describe("ConfigFormRenderer + useConfigForm", () => {
	it("derives presets on visible fields, evaluates disabledWhen, and locks UI during busy actions", () => {
		const onInspect = vi.fn();
		render(<TestHarness onInspect={onInspect} />);

		expect(screen.getByRole("radio", { name: "Standard" })).toHaveAttribute(
			"aria-checked",
			"true",
		);
		expect(
			screen.getByRole("checkbox", { name: "Only when all involved terms appear" }),
		).toBeEnabled();

		// Switching preset applies values and hides inactive children.
		fireEvent.click(screen.getByRole("radio", { name: "Lean" }));
		expect(screen.getByRole("radio", { name: "Lean" })).toHaveAttribute("aria-checked", "true");
		expect(
			screen.queryByRole("checkbox", { name: "Only when all involved terms appear" }),
		).not.toBeInTheDocument();

		// Unchecking Only mentioned hides Include aliased terms and disables requireAll when Relations is checked.
		fireEvent.click(screen.getByRole("checkbox", { name: "Relations" }));
		fireEvent.click(screen.getByRole("checkbox", { name: "Only mentioned" }));
		expect(screen.getByRole("radio", { name: "Custom" })).toHaveAttribute(
			"aria-checked",
			"true",
		);
		expect(
			screen.queryByRole("checkbox", { name: "Include aliased terms" }),
		).not.toBeInTheDocument();
		expect(
			screen.getByRole("checkbox", { name: "Only when all involved terms appear" }),
		).toBeDisabled();

		// Busy action shows status banner and disables controls; finishing patches values and unlocks.
		fireEvent.click(screen.getByRole("button", { name: "Start AI" }));
		expect(screen.getByRole("status")).toHaveTextContent("Asking AI…");
		expect(screen.getByLabelText("Model")).toBeDisabled();

		fireEvent.click(screen.getByRole("button", { name: "Finish AI" }));
		expect(screen.queryByRole("status")).not.toBeInTheDocument();
		expect(screen.getByLabelText("Model")).toHaveValue("qwen-plus");

		// Failing an action shows banner + field errors, and editing a field clears its error.
		fireEvent.click(screen.getByRole("radio", { name: "Standard" }));
		fireEvent.click(screen.getByRole("button", { name: "Fail action" }));
		expect(screen.getByText("Validation failed")).toBeVisible();
		expect(screen.getByText("Must be <= 20")).toBeVisible();

		fireEvent.change(screen.getByRole("spinbutton", { name: "Keep first" }), {
			target: { value: "3" },
		});
		expect(screen.queryByText("Must be <= 20")).not.toBeInTheDocument();

		fireEvent.click(screen.getByRole("button", { name: "Inspect" }));
		expect(onInspect).toHaveBeenLastCalledWith(expect.objectContaining({ keepFirst: 3 }));
	});

	it("extracts FastAPI 422 field errors under a prefix", () => {
		const errors = parseFastApiFieldErrors(
			{
				detail: [
					{ loc: ["body", "config", "genderEventsKeepFirst"], msg: "Must be <= 20" },
					{ loc: ["body", "other"], msg: "Ignored" },
				],
			},
			["body", "config"],
		);
		expect(errors).toEqual({ genderEventsKeepFirst: "Must be <= 20" });
	});
});
