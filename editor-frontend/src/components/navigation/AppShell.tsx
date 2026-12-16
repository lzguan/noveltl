import { Link, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { type ThemePreference, useTheme } from "@/lib/theme";
import { AppRoutes, routeTo } from "@/routes";
import {
	ChevronDownIcon,
	LogInIcon,
	LogOutIcon,
	MonitorIcon,
	MoonIcon,
	SettingsIcon,
	SunIcon,
	UserIcon,
} from "lucide-react";

function isThemePreference(value: string): value is ThemePreference {
	return value === "light" || value === "dark" || value === "system";
}

function UserMenu() {
	const { user, logout } = useAuth();
	const { theme, setTheme } = useTheme();
	const navigate = useNavigate();

	async function handleLogout() {
		await logout();
		navigate(AppRoutes.LOGIN, { replace: true });
	}

	if (!user) {
		return (
			<Button asChild variant="outline" size="sm" className="h-7 px-2.5 text-xs">
				<Link to={AppRoutes.LOGIN}>
					<LogInIcon data-icon="inline-start" className="size-3.5" />
					Login
				</Link>
			</Button>
		);
	}

	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button
					variant="ghost"
					size="sm"
					className="h-7 gap-1.5 px-2 text-xs text-muted-foreground hover:text-foreground"
				>
					<UserIcon data-icon="inline-start" className="size-3.5" />
					{user.userName}
					<ChevronDownIcon className="size-3 opacity-50" />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end" className="w-48">
				<DropdownMenuLabel>{user.userName}</DropdownMenuLabel>
				<DropdownMenuSeparator />
				<DropdownMenuItem asChild>
					<Link to={AppRoutes.SETTINGS}>
						<SettingsIcon className="size-4" />
						Settings
					</Link>
				</DropdownMenuItem>
				<DropdownMenuSeparator />
				<DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
					Theme
				</DropdownMenuLabel>
				<DropdownMenuRadioGroup
					value={theme}
					onValueChange={(value) => {
						if (isThemePreference(value)) setTheme(value);
					}}
				>
					<DropdownMenuRadioItem value="light">
						<SunIcon className="size-4" />
						Light
					</DropdownMenuRadioItem>
					<DropdownMenuRadioItem value="dark">
						<MoonIcon className="size-4" />
						Dark
					</DropdownMenuRadioItem>
					<DropdownMenuRadioItem value="system">
						<MonitorIcon className="size-4" />
						System
					</DropdownMenuRadioItem>
				</DropdownMenuRadioGroup>
				<DropdownMenuSeparator />
				<DropdownMenuItem onClick={() => void handleLogout()}>
					<LogOutIcon className="size-4" />
					Log Out
				</DropdownMenuItem>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

function AppShell() {
	return (
		<div className="flex h-screen flex-col bg-background">
			<header className="shrink-0 border-b bg-sidebar/95 backdrop-blur">
				<div className="mx-auto flex h-11 w-full max-w-6xl items-center justify-between gap-3 px-6">
					<Link
						to={routeTo.edit.dashboard()}
						className="shrink-0 text-sm font-semibold tracking-tight"
					>
						NovelTL
					</Link>
					<UserMenu />
				</div>
			</header>

			<div className="flex-1 min-h-0 overflow-hidden">
				<Outlet />
			</div>
		</div>
	);
}

export { AppShell, UserMenu };
