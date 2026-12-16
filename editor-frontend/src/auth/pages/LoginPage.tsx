import { useMemo, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";

import { loginForAccessTokenTokenPost } from "@/api/endpoints/default/default";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { AppRoutes } from "@/routes";

export function LoginPage() {
	const navigate = useNavigate();
	const [searchParams] = useSearchParams();
	const { status, refreshUser } = useAuth();
	const [username, setUsername] = useState("");
	const [password, setPassword] = useState("");
	const [isSubmitting, setIsSubmitting] = useState(false);
	const [errorMessage, setErrorMessage] = useState<string | null>(null);

	const redirectTarget = useMemo(() => {
		const redirect = searchParams.get("redirect");
		if (!redirect || !redirect.startsWith("/") || redirect.startsWith("//")) {
			return AppRoutes.EDIT.DASHBOARD;
		}
		return redirect;
	}, [searchParams]);

	if (status === "loading") {
		return null;
	}

	if (status === "authenticated") {
		return <Navigate to={redirectTarget} replace />;
	}

	const handleSubmit = async (event: React.SubmitEvent<HTMLFormElement>) => {
		event.preventDefault();
		setIsSubmitting(true);
		setErrorMessage(null);

		try {
			const response = await loginForAccessTokenTokenPost({
				username: username.trim(),
				password,
			});

			if (response.status !== 200) {
				setErrorMessage(
					apiErrorMessage(
						response.data,
						"Login failed. Check your username and password and try again.",
					),
				);
				return;
			}

			const user = await refreshUser();
			if (!user) {
				setErrorMessage("Signed in, but failed to load your account. Please try again.");
				return;
			}

			navigate(redirectTarget, { replace: true });
		} catch (err: unknown) {
			setErrorMessage(requestErrorMessage(err));
		} finally {
			setIsSubmitting(false);
		}
	};

	return (
		<main className="flex min-h-screen items-center justify-center bg-background px-4 py-10">
			<Card className="w-full max-w-md">
				<CardHeader className="pb-5">
					<CardTitle className="text-2xl">Sign In</CardTitle>
					<CardDescription>
						Enter your credentials to access the translation workspace.
					</CardDescription>
				</CardHeader>
				<CardContent className="pt-6">
					<form className="space-y-5" onSubmit={handleSubmit}>
						<div className="space-y-2">
							<Label htmlFor="username">Username</Label>
							<Input
								id="username"
								autoComplete="username"
								value={username}
								onChange={(event) => setUsername(event.target.value)}
								placeholder="your_username"
								required
							/>
						</div>
						<div className="space-y-2">
							<Label htmlFor="password">Password</Label>
							<Input
								id="password"
								type="password"
								autoComplete="current-password"
								value={password}
								onChange={(event) => setPassword(event.target.value)}
								placeholder="&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;"
								required
							/>
						</div>

						{errorMessage ? (
							<div className="rounded-xl border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
								{errorMessage}
							</div>
						) : null}

						<Button
							type="submit"
							className="w-full"
							disabled={
								isSubmitting ||
								username.trim().length === 0 ||
								password.length === 0
							}
						>
							{isSubmitting ? "Signing In..." : "Sign In"}
						</Button>

						<p className="text-center text-sm text-muted-foreground">
							Have an invite code?{" "}
							<Link
								to={AppRoutes.REGISTER}
								className="font-medium text-foreground underline underline-offset-4 hover:opacity-80"
							>
								Create an account
							</Link>
						</p>
					</form>
				</CardContent>
			</Card>
		</main>
	);
}
