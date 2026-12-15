import { Activity, useState } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { useLoadEffect } from "./useLoadEffect";

function deferred<T>() {
	let resolve!: (value: T) => void;
	const promise = new Promise<T>((res) => {
		resolve = res;
	});
	return { promise, resolve };
}

function Loader({ onLoad }: { onLoad: () => Promise<void> }) {
	const [loadedCount, setLoadedCount] = useState(0);
	useLoadEffect(async () => {
		await onLoad();
		setLoadedCount((count) => count + 1);
	});
	return <div>Loaded {loadedCount}</div>;
}

function ActivityHarness({
	initialMode = "visible",
	onLoad,
}: {
	initialMode?: "visible" | "hidden";
	onLoad: () => Promise<void>;
}) {
	const [mode, setMode] = useState<"visible" | "hidden">(initialMode);
	const [instanceKey, setInstanceKey] = useState(0);
	return (
		<div>
			<button onClick={() => setMode((m) => (m === "visible" ? "hidden" : "visible"))}>
				Toggle
			</button>
			<button onClick={() => setInstanceKey((k) => k + 1)}>Remount</button>
			<Activity mode={mode}>
				<Loader key={instanceKey} onLoad={onLoad} />
			</Activity>
		</div>
	);
}

describe("useLoadEffect", () => {
	it("loads once when visible and skips refetch across Activity hide/show", async () => {
		const onLoad = vi.fn().mockResolvedValue(undefined);
		render(<ActivityHarness initialMode="hidden" onLoad={onLoad} />);

		expect(onLoad).not.toHaveBeenCalled();

		fireEvent.click(screen.getByRole("button", { name: "Toggle" }));
		await waitFor(() => expect(screen.getByText("Loaded 1")).toBeVisible());
		expect(onLoad).toHaveBeenCalledTimes(1);

		fireEvent.click(screen.getByRole("button", { name: "Toggle" }));
		fireEvent.click(screen.getByRole("button", { name: "Toggle" }));
		expect(screen.getByText("Loaded 1")).toBeVisible();
		expect(onLoad).toHaveBeenCalledTimes(1);

		fireEvent.click(screen.getByRole("button", { name: "Remount" }));
		await waitFor(() => expect(screen.getByText("Loaded 1")).toBeVisible());
		expect(onLoad).toHaveBeenCalledTimes(2);
	});

	it("retries when hidden before the initial load settles", async () => {
		const first = deferred<void>();
		const second = deferred<void>();
		let calls = 0;
		const onLoad = vi.fn(() => {
			calls += 1;
			return calls === 1 ? first.promise : second.promise;
		});

		render(<ActivityHarness initialMode="visible" onLoad={onLoad} />);
		expect(onLoad).toHaveBeenCalledTimes(1);

		fireEvent.click(screen.getByRole("button", { name: "Toggle" }));
		await act(async () => {
			first.resolve();
			await first.promise;
		});

		fireEvent.click(screen.getByRole("button", { name: "Toggle" }));
		expect(onLoad).toHaveBeenCalledTimes(2);

		await act(async () => {
			second.resolve();
			await second.promise;
		});
		expect(screen.getByText("Loaded 2")).toBeVisible();
	});
});
