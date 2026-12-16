import "./App.css";
import { Link, Navigate, Outlet, Route, Routes } from "react-router-dom";
import { AppRoutes } from "./routes";
import { AppShell } from "./components/navigation/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LoadingState } from "./components/ui/loading-state";
import { Button } from "./components/ui/button";
import {
	Empty,
	EmptyContent,
	EmptyDescription,
	EmptyHeader,
	EmptyTitle,
} from "./components/ui/empty";
import { Suspense, lazy } from "react";
import { AuthProvider, RequireAuth } from "./auth/AuthContext";
import { LoginPage } from "./auth/pages/LoginPage";
import { RegisterPage } from "./auth/pages/RegisterPage";
import { LanguagesProvider } from "./languages/LanguagesContext";

const EditNovelPage = lazy(() =>
	import("./edit/pages/EditNovelPage").then((mod) => ({ default: mod.EditNovelPage })),
);
const EditDashboardPage = lazy(() =>
	import("./projects/pages/EditDashboardPage").then((mod) => ({
		default: mod.EditDashboardPage,
	})),
);
const SettingsPage = lazy(() =>
	import("./settings/pages/SettingsPage").then((mod) => ({ default: mod.SettingsPage })),
);

function NotFoundPage() {
	return (
		<main className="flex min-h-screen items-center justify-center bg-background p-6">
			<Empty className="max-w-md border">
				<EmptyHeader>
					<EmptyTitle>Page not found</EmptyTitle>
					<EmptyDescription>
						The page you&apos;re looking for doesn&apos;t exist or may have moved.
					</EmptyDescription>
				</EmptyHeader>
				<EmptyContent>
					<Button asChild size="sm">
						<Link to={AppRoutes.EDIT.DASHBOARD}>Back to novels</Link>
					</Button>
				</EmptyContent>
			</Empty>
		</main>
	);
}

function App() {
	return (
		<ErrorBoundary>
			<AuthProvider>
				<Routes>
					<Route
						path={AppRoutes.ROOT}
						element={<Navigate to={AppRoutes.EDIT.DASHBOARD} replace />}
					/>
					<Route path={AppRoutes.LOGIN} element={<LoginPage />} />
					<Route path={AppRoutes.REGISTER} element={<RegisterPage />} />
					<Route element={<RequireAuth />}>
						<Route
							element={
								<LanguagesProvider>
									<Outlet />
								</LanguagesProvider>
							}
						>
							<Route element={<AppShell />}>
								<Route
									path={AppRoutes.EDIT.DASHBOARD}
									element={
										<Suspense fallback={<LoadingState className="h-full" />}>
											<EditDashboardPage />
										</Suspense>
									}
								/>
								<Route
									path={AppRoutes.SETTINGS}
									element={
										<Suspense fallback={<LoadingState className="h-full" />}>
											<SettingsPage />
										</Suspense>
									}
								/>
							</Route>
							<Route
								path={AppRoutes.EDIT.NOVEL}
								element={
									<Suspense fallback={<LoadingState className="h-screen" />}>
										<EditNovelPage />
									</Suspense>
								}
							/>
						</Route>
					</Route>
					<Route path="*" element={<NotFoundPage />} />
				</Routes>
			</AuthProvider>
		</ErrorBoundary>
	);
}

export { App };
