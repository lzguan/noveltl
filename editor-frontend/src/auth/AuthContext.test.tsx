import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider, RequireAuth, useAuth } from "./AuthContext";

function LocationProbe() {
	const location = useLocation();
	return <div data-testid="location">{`${location.pathname}${location.search}`}</div>;
}

function ProtectedContent() {
	const { user, logout } = useAuth();
	return (
		<div>
			<span data-testid="username">{user?.userName}</span>
			<button type="button" onClick={() => void logout()}>
				Logout
			</button>
		</div>
	);
}

function renderApp(initialEntry: string) {
	return render(
		<MemoryRouter initialEntries={[initialEntry]}>
			<AuthProvider>
				<Routes>
					<Route path="/login" element={<LocationProbe />} />
					<Route element={<RequireAuth />}>
						<Route path="/edit/novels/:novelId" element={<ProtectedContent />} />
					</Route>
				</Routes>
			</AuthProvider>
		</MemoryRouter>,
	);
}

describe("AuthProvider and RequireAuth", () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it("redirects unauthenticated users to /login with the original redirect path", async () => {
		const fetchMock = vi.fn().mockResolvedValue(
			new Response(JSON.stringify({ detail: "Could not validate credentials" }), {
				status: 401,
				headers: { "Content-Type": "application/json" },
			}),
		);
		vi.stubGlobal("fetch", fetchMock);

		renderApp("/edit/novels/novel-1?chapter-id=ch-2");

		await waitFor(() => {
			expect(screen.getByTestId("location")).toHaveTextContent(
				"/login?redirect=%2Fedit%2Fnovels%2Fnovel-1%3Fchapter-id%3Dch-2",
			);
		});
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/users/me",
			expect.objectContaining({ credentials: "include" }),
		);
	});

	it("renders protected routes for authenticated users", async () => {
		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(
				new Response(
					JSON.stringify({ userId: "u-1", userName: "alice", userType: "user" }),
					{ status: 200, headers: { "Content-Type": "application/json" } },
				),
			);
		vi.stubGlobal("fetch", fetchMock);

		renderApp("/edit/novels/novel-1");

		await waitFor(() => {
			expect(screen.getByTestId("username")).toHaveTextContent("alice");
		});
	});

	it("calls POST /api/logout and transitions to unauthenticated on logout", async () => {
		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(
				new Response(
					JSON.stringify({ userId: "u-1", userName: "alice", userType: "user" }),
					{ status: 200, headers: { "Content-Type": "application/json" } },
				),
			)
			.mockResolvedValueOnce(new Response(null, { status: 204 }));
		vi.stubGlobal("fetch", fetchMock);

		renderApp("/edit/novels/novel-1");

		await waitFor(() => {
			expect(screen.getByTestId("username")).toHaveTextContent("alice");
		});

		await act(async () => {
			screen.getByRole("button", { name: "Logout" }).click();
		});

		await waitFor(() => {
			expect(screen.getByTestId("location")).toHaveTextContent(
				"/login?redirect=%2Fedit%2Fnovels%2Fnovel-1",
			);
		});
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/logout",
			expect.objectContaining({ method: "POST", credentials: "include" }),
		);
	});
});
