import "./App.css";
import { Navigate, Outlet, Route, Routes } from "react-router-dom";
import { AppRoutes } from "./routes";
import { AppShell } from "./components/navigation/AppShell";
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

function App() {
	return (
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
									<Suspense fallback={<div>Loading...</div>}>
										<EditDashboardPage />
									</Suspense>
								}
							/>
							<Route
								path={AppRoutes.SETTINGS}
								element={
									<Suspense fallback={<div>Loading...</div>}>
										<SettingsPage />
									</Suspense>
								}
							/>
						</Route>
						<Route
							path={AppRoutes.EDIT.NOVEL}
							element={
								<Suspense fallback={<div>Loading...</div>}>
									<EditNovelPage />
								</Suspense>
							}
						/>
					</Route>
				</Route>
			</Routes>
		</AuthProvider>
	);
}

export { App };
