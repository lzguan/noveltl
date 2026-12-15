import { fireEvent, render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RunnerPanel } from "./RunnerPanel";

const cases = [
	["Label source", "label-source-form"],
	["Annotation", "annotation-form"],
	["Map", "map-form"],
	["Filter", "filter-form"],
	["Group", "group-form"],
] as const;

const activeForms = new Set<string>();

function ActivityProbe({ testId }: { testId: string }) {
	useEffect(() => {
		activeForms.add(testId);
		return () => {
			activeForms.delete(testId);
		};
	}, [testId]);
	return <div data-testid={testId} />;
}

vi.mock("../components/runnerForms/AnnotationRunnerForm", () => ({
	AnnotationRunnerForm: () => <ActivityProbe testId="annotation-form" />,
}));
vi.mock("../components/runnerForms/FilterRunnerForm", () => ({
	FilterRunnerForm: () => <ActivityProbe testId="filter-form" />,
}));
vi.mock("../components/runnerForms/GroupRunnerForm", () => ({
	GroupRunnerForm: () => <ActivityProbe testId="group-form" />,
}));
vi.mock("../components/runnerForms/LabelSourceRunnerForm", () => ({
	LabelSourceRunnerForm: () => <ActivityProbe testId="label-source-form" />,
}));
vi.mock("../components/runnerForms/MapRunnerForm", () => ({
	MapRunnerForm: () => <ActivityProbe testId="map-form" />,
}));

describe("RunnerPanel", () => {
	beforeEach(() => activeForms.clear());

	it.each(cases)("shows and activates only the %s runner form", (operation, testId) => {
		render(<RunnerPanel novelId="novel-1" />);
		fireEvent.click(screen.getByRole("radio", { name: operation }));

		for (const [, candidateId] of cases) {
			const form = screen.getByTestId(candidateId);
			if (candidateId === testId) {
				expect(form).toBeVisible();
				expect(activeForms.has(candidateId)).toBe(true);
			} else {
				expect(form).not.toBeVisible();
				expect(activeForms.has(candidateId)).toBe(false);
			}
		}
	});
});
