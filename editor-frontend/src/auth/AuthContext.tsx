import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { logoutLogoutPost, readUserMeUsersMeGet } from "@/api/endpoints/default/default";
import type { User } from "@/api/models";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { routeTo } from "@/routes";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

type AuthContextValue = {
	status: AuthStatus;
	user: User | null;
	setAuthenticatedUser: (user: User) => void;
	refreshUser: () => Promise<User | null>;
	logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
	const [status, setStatus] = useState<AuthStatus>("loading");
	const [user, setUser] = useState<User | null>(null);
	const authRequest = useLatestRequest();

	const refreshUser = useCallback(
		() =>
			authRequest.run(async (signal) => {
				try {
					const res = await readUserMeUsersMeGet({ signal });
					if (signal.aborted) return null;
					if (res.status === 200) {
						setUser(res.data);
						setStatus("authenticated");
						return res.data;
					}
				} catch (err) {
					if (signal.aborted) return null;
					console.error("Failed to fetch user session", err);
				}
				setUser(null);
				setStatus("unauthenticated");
				return null;
			}),
		[authRequest],
	);

	useLoadEffect(refreshUser);

	const setAuthenticatedUser = useCallback(
		(nextUser: User) => {
			authRequest.abort();
			setUser(nextUser);
			setStatus("authenticated");
		},
		[authRequest],
	);

	const logout = useCallback(async () => {
		authRequest.abort();
		try {
			await logoutLogoutPost();
		} catch (err) {
			console.error("Logout request failed", err);
		} finally {
			setUser(null);
			setStatus("unauthenticated");
		}
	}, [authRequest]);

	const value = useMemo<AuthContextValue>(
		() => ({
			status,
			user,
			setAuthenticatedUser,
			refreshUser,
			logout,
		}),
		[status, user, setAuthenticatedUser, refreshUser, logout],
	);

	return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
	const context = useContext(AuthContext);
	if (context === null) {
		throw new Error("useAuth must be used within an AuthProvider");
	}
	return context;
}

export function RequireAuth() {
	const { status } = useAuth();
	const location = useLocation();

	if (status === "loading") {
		return (
			<div className="flex h-screen items-center justify-center text-sm text-muted-foreground">
				Loading...
			</div>
		);
	}

	if (status === "unauthenticated") {
		const redirect = `${location.pathname}${location.search}`;
		return <Navigate to={routeTo.auth.login(redirect)} replace />;
	}

	return <Outlet />;
}
