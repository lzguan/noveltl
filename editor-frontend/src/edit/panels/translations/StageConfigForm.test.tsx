import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import { StageConfigForm } from "./StageConfigForm";

it("renders FormSpec controls and submits updated values independently of field ids", () => {
	const onSave = vi.fn();
	render(
		<StageConfigForm
			config={{ engine: "one", notes: "Keep this draft" }}
			onSave={onSave}
			spec={{
				defaults: { engine: "one", notes: "" },
				nodes: [
					{
						kind: "select",
						id: "engine",
						label: "Engine choice",
						options: [
							{ value: "one", label: "One" },
							{ value: "two", label: "Two" },
						],
					},
					{
						kind: "text",
						id: "notes",
						label: "Custom notes",
						multiline: true,
					},
				],
			}}
		/>,
	);
	fireEvent.change(screen.getByRole("combobox", { name: "Engine choice" }), {
		target: { value: "two" },
	});
	const notes = screen.getByLabelText("Custom notes");
	expect(notes.tagName).toBe("TEXTAREA");
	expect(notes).toHaveValue("Keep this draft");
	fireEvent.change(notes, { target: { value: "Updated" } });
	fireEvent.click(screen.getByRole("button", { name: "Save configuration" }));
	expect(onSave).toHaveBeenCalledWith({ engine: "two", notes: "Updated" });
});
