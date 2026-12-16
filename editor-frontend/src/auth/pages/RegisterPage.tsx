import { useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";

import { registerUserRegisterPost } from "@/api/endpoints/default/default";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { AppRoutes } from "@/routes";

export function RegisterPage() {
	const navigate = useNavigate();
	const [searchParams] = useSearchParams();
	const { status, setAuthenticatedUser } = useAuth();
	const [inviteCode, setInviteCode] = useState(() => searchParams.get("code") ?? "");
	const [username, setUsername] = useState("");
	const [password, setPassword] = useState("");
	const [confirmPassword, setConfirmPassword] = useState("");
	const [isSubmitting, setIsSubmitting] = useState(false);
	const [errorMessage, setErrorMessage] = useState<string | null>(null);

	if (status === "loading") {
		return null;
	}

	if (status === "authenticated") {
		return <Navigate to={AppRoutes.EDIT.DASHBOARD} replace />;
	}

	const trimmedUsername = username.trim();
	const trimmedCode = inviteCode.trim();

	const handleSubmit = async (event: React.SubmitEvent<HTMLFormElement>) => {
		event.preventDefault();
		if (trimmedUsername.length < 3) {
			setErrorMessage("Username must be at least 3 characters long.");
			return;
		}
		if (password !== confirmPassword) {
			setErrorMessage("Passwords do not match.");
			return;
		}

		setIsSubmitting(true);
		setErrorMessage(null);

		try {
			const response = await registerUserRegisterPost({
				userName: trimmedUsername,
				userPassword: password,
				inviteCode: trimmedCode,
			});

			if (response.status !== 200) {
				setErrorMessage(
					apiErrorMessage(
						response.data,
						"Registration failed. Check your invite code and try again.",
					),
				);
				return;
			}

			setAuthenticatedUser(response.data);
			navigate(AppRoutes.EDIT.DASHBOARD, { replace: true });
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
					<CardTitle className="text-2xl">Create Account</CardTitle>
					<CardDescription>
						Use an invite code from an administrator to join the translation workspace.
					</CardDescription>
				</CardHeader>
				<CardContent className="pt-6">
					<form className="space-y-5" onSubmit={handleSubmit}>
						<div className="space-y-2">
							<Label htmlFor="invite-code">Invite code</Label>
							<Input
								id="invite-code"
								autoComplete="off"
								value={inviteCode}
								onChange={(event) => setInviteCode(event.target.value)}
								placeholder="Paste your invite code"
								required
							/>
						</div>
						<div className="space-y-2">
							<Label htmlFor="username">Username</Label>
							<Input
								id="username"
								autoComplete="username"
								value={username}
								onChange={(event) => setUsername(event.target.value)}
								placeholder="your_username"
								minLength={3}
								required
							/>
						</div>
						<div className="space-y-2">
							<Label htmlFor="password">Password</Label>
							<Input
								id="password"
								type="password"
								autoComplete="new-password"
								value={password}
								onChange={(event) => setPassword(event.target.value)}
								placeholder="&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;"
								required
							/>
						</div>
						<div className="space-y-2">
							<Label htmlFor="confirm-password">Confirm password</Label>
							<Input
								id="confirm-password"
								type="password"
								autoComplete="new-password"
								value={confirmPassword}
								onChange={(event) => setConfirmPassword(event.target.value)}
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
								trimmedCode.length === 0 ||
								trimmedUsername.length < 3 ||
								password.length === 0 ||
								confirmPassword.length === 0
							}
						>
							{isSubmitting ? "Creating Account..." : "Create Account"}
						</Button>

						<p className="text-center text-sm text-muted-foreground">
							Already have an account?{" "}
							<Link
								to={AppRoutes.LOGIN}
								className="font-medium text-foreground underline underline-offset-4 hover:opacity-80"
							>
								Sign in
							</Link>
						</p>
					</form>
				</CardContent>
			</Card>
		</main>
	);
}
