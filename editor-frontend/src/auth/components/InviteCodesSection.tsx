import { useCallback, useState } from "react";
import {
	AlertCircleIcon,
	BanIcon,
	CheckIcon,
	CopyIcon,
	LinkIcon,
	PlusIcon,
	TicketIcon,
	XIcon,
} from "lucide-react";

import {
	deleteInviteCodeInviteCodesInviteCodeIdDelete,
	getInviteCodesInviteCodesGet,
	mintInviteCodeInviteCodesPost,
} from "@/api/endpoints/default/default";
import type { CreatedInviteCode, InviteCodeSummary } from "@/api/models";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
	Card,
	CardAction,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
} from "@/components/ui/card";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import {
	Empty,
	EmptyContent,
	EmptyDescription,
	EmptyHeader,
	EmptyTitle,
} from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { routeTo } from "@/routes";

type ExpiryPreset = "never" | "24h" | "7d" | "30d";

function computeExpiresAt(preset: ExpiryPreset): string | null {
	const hoursByPreset: Record<Exclude<ExpiryPreset, "never">, number> = {
		"24h": 24,
		"7d": 24 * 7,
		"30d": 24 * 30,
	};
	if (preset === "never") return null;
	return new Date(Date.now() + hoursByPreset[preset] * 60 * 60 * 1000).toISOString();
}

function getInviteStatus(invite: InviteCodeSummary): {
	label: string;
	variant: "default" | "secondary" | "destructive" | "outline";
	active: boolean;
} {
	if (invite.revokedAt) {
		return { label: "Revoked", variant: "destructive", active: false };
	}
	if (invite.expiresAt && new Date(invite.expiresAt).getTime() <= Date.now()) {
		return { label: "Expired", variant: "secondary", active: false };
	}
	if (
		invite.maxUses !== null &&
		invite.maxUses !== undefined &&
		invite.usesCount >= invite.maxUses
	) {
		return { label: "Used up", variant: "secondary", active: false };
	}
	return { label: "Active", variant: "default", active: true };
}

function formatDate(iso: string) {
	return new Date(iso).toLocaleDateString(undefined, {
		year: "numeric",
		month: "short",
		day: "numeric",
	});
}

function InviteCodesSkeleton() {
	return (
		<div className="space-y-3">
			{Array.from({ length: 2 }).map((_, i) => (
				<div key={i} className="space-y-2 rounded-lg border p-4">
					<Skeleton className="h-5 w-40" />
					<Skeleton className="h-4 w-64" />
				</div>
			))}
		</div>
	);
}

export function InviteCodesSection() {
	const [codes, setCodes] = useState<InviteCodeSummary[]>([]);
	const [loading, setLoading] = useState(true);
	const [loadError, setLoadError] = useState<string | null>(null);
	const [actionError, setActionError] = useState<string | null>(null);
	const [revokingId, setRevokingId] = useState<string | null>(null);

	const [createOpen, setCreateOpen] = useState(false);
	const [note, setNote] = useState("");
	const [maxUsesInput, setMaxUsesInput] = useState("1");
	const [expiryPreset, setExpiryPreset] = useState<ExpiryPreset>("7d");
	const [creating, setCreating] = useState(false);
	const [createError, setCreateError] = useState<string | null>(null);

	const [newlyCreated, setNewlyCreated] = useState<CreatedInviteCode | null>(null);
	const [copiedKind, setCopiedKind] = useState<"code" | "link" | null>(null);
	const listRequest = useLatestRequest();

	const loadCodes = useCallback(
		() =>
			listRequest.run(async (signal, isLatest) => {
				setLoading(true);
				setLoadError(null);
				try {
					const resp = await getInviteCodesInviteCodesGet({ signal });
					if (signal.aborted) return;
					if (resp.status !== 200) {
						setLoadError(apiErrorMessage(resp.data, "Failed to load invite codes."));
						return;
					}
					setCodes(resp.data);
				} catch (err: unknown) {
					if (!signal.aborted) {
						setLoadError(requestErrorMessage(err));
					}
				} finally {
					if (isLatest()) {
						setLoading(false);
					}
				}
			}),
		[listRequest],
	);

	useLoadEffect(loadCodes);

	function handleOpenCreate() {
		setNote("");
		setMaxUsesInput("1");
		setExpiryPreset("7d");
		setCreateError(null);
		setCreateOpen(true);
	}

	async function handleCreateSubmit(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		const trimmedMax = maxUsesInput.trim();
		let maxUses: number | null = null;
		if (trimmedMax.length > 0) {
			const parsed = Number.parseInt(trimmedMax, 10);
			if (!Number.isFinite(parsed) || parsed < 1 || String(parsed) !== trimmedMax) {
				setCreateError(
					"Max uses must be a whole number of at least 1, or empty for unlimited.",
				);
				return;
			}
			maxUses = parsed;
		}

		setCreating(true);
		setCreateError(null);
		try {
			const resp = await mintInviteCodeInviteCodesPost({
				note: note.trim() || null,
				maxUses,
				expiresAt: computeExpiresAt(expiryPreset),
			});
			if (resp.status !== 201) {
				setCreateError(apiErrorMessage(resp.data, "Failed to create invite code."));
				return;
			}
			setNewlyCreated(resp.data);
			setCopiedKind(null);
			setCodes((current) => [resp.data, ...current]);
			setCreateOpen(false);
		} catch (err: unknown) {
			setCreateError(requestErrorMessage(err));
		} finally {
			setCreating(false);
		}
	}

	async function handleRevoke(inviteCodeId: string) {
		setRevokingId(inviteCodeId);
		setActionError(null);
		try {
			const resp = await deleteInviteCodeInviteCodesInviteCodeIdDelete(inviteCodeId);
			if (resp.status !== 200) {
				setActionError(apiErrorMessage(resp.data, "Failed to revoke invite code."));
				return;
			}
			setCodes((current) =>
				current.map((item) => (item.inviteCodeId === inviteCodeId ? resp.data : item)),
			);
			if (newlyCreated?.inviteCodeId === inviteCodeId) {
				setNewlyCreated(null);
			}
		} catch (err: unknown) {
			setActionError(requestErrorMessage(err));
		} finally {
			setRevokingId(null);
		}
	}

	async function handleCopy(kind: "code" | "link", text: string) {
		try {
			await navigator.clipboard.writeText(text);
			setCopiedKind(kind);
		} catch (err: unknown) {
			setActionError(requestErrorMessage(err));
		}
	}

	const inviteLink =
		newlyCreated !== null
			? `${window.location.origin}${routeTo.auth.register(newlyCreated.code)}`
			: null;

	return (
		<>
			<Card>
				<CardHeader>
					<CardTitle>Invite codes</CardTitle>
					<CardDescription>
						Generate registration codes to invite new users without opening public
						signup.
					</CardDescription>
					<CardAction>
						<Button size="sm" onClick={handleOpenCreate}>
							<PlusIcon data-icon="inline-start" />
							Create invite
						</Button>
					</CardAction>
				</CardHeader>

				<CardContent className="space-y-4">
					{newlyCreated !== null && inviteLink !== null && (
						<Alert>
							<TicketIcon />
							<AlertTitle className="flex items-center justify-between gap-2">
								<span>Invite code created — copy it now</span>
								<Button
									type="button"
									variant="ghost"
									size="icon-xs"
									aria-label="Dismiss new invite code"
									onClick={() => setNewlyCreated(null)}
								>
									<XIcon className="size-3.5" />
								</Button>
							</AlertTitle>
							<AlertDescription className="mt-2 space-y-2">
								<p className="text-xs text-muted-foreground">
									This code is shown only once. Share the code or direct invite
									link out of band.
								</p>
								<div className="flex flex-wrap items-center gap-2">
									<code className="rounded bg-muted px-2 py-1 font-mono text-xs text-foreground">
										{newlyCreated.code}
									</code>
									<Button
										type="button"
										variant="outline"
										size="xs"
										onClick={() => void handleCopy("code", newlyCreated.code)}
									>
										{copiedKind === "code" ? (
											<CheckIcon className="size-3.5" />
										) : (
											<CopyIcon className="size-3.5" />
										)}
										{copiedKind === "code" ? "Copied code" : "Copy code"}
									</Button>
									<Button
										type="button"
										variant="outline"
										size="xs"
										onClick={() => void handleCopy("link", inviteLink)}
									>
										{copiedKind === "link" ? (
											<CheckIcon className="size-3.5" />
										) : (
											<LinkIcon className="size-3.5" />
										)}
										{copiedKind === "link" ? "Copied link" : "Copy invite link"}
									</Button>
								</div>
							</AlertDescription>
						</Alert>
					)}

					{actionError !== null && (
						<Alert variant="destructive">
							<AlertCircleIcon />
							<AlertDescription>{actionError}</AlertDescription>
						</Alert>
					)}

					{loading && <InviteCodesSkeleton />}

					{!loading && loadError !== null && (
						<Alert variant="destructive">
							<AlertCircleIcon />
							<AlertDescription className="flex flex-wrap items-center justify-between gap-2">
								<span>{loadError}</span>
								<Button
									type="button"
									variant="outline"
									size="xs"
									onClick={() => void loadCodes()}
								>
									Retry
								</Button>
							</AlertDescription>
						</Alert>
					)}

					{!loading && loadError === null && codes.length === 0 && (
						<Empty>
							<EmptyHeader>
								<EmptyTitle>No invite codes</EmptyTitle>
								<EmptyDescription>
									Create an invite code to allow a new user to register.
								</EmptyDescription>
							</EmptyHeader>
							<EmptyContent>
								<Button size="sm" onClick={handleOpenCreate}>
									<PlusIcon data-icon="inline-start" />
									Create invite
								</Button>
							</EmptyContent>
						</Empty>
					)}

					{!loading && loadError === null && codes.length > 0 && (
						<div className="space-y-2.5">
							{codes.map((invite) => {
								const state = getInviteStatus(invite);
								const usageText =
									invite.maxUses === null || invite.maxUses === undefined
										? `${invite.usesCount} used (unlimited)`
										: `${invite.usesCount} / ${invite.maxUses} used`;
								return (
									<div
										key={invite.inviteCodeId}
										className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3.5"
									>
										<div className="min-w-0 space-y-1">
											<div className="flex flex-wrap items-center gap-2">
												<code className="font-mono text-xs font-medium">
													{invite.codePrefix}…
												</code>
												<Badge variant={state.variant}>{state.label}</Badge>
												{invite.note && (
													<span className="truncate text-sm font-medium">
														{invite.note}
													</span>
												)}
											</div>
											<div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
												<span>{usageText}</span>
												<span>Created {formatDate(invite.createdAt)}</span>
												{invite.expiresAt && (
													<span>
														Expires {formatDate(invite.expiresAt)}
													</span>
												)}
											</div>
										</div>
										{state.active && (
											<Button
												type="button"
												variant="outline"
												size="xs"
												disabled={revokingId === invite.inviteCodeId}
												onClick={() =>
													void handleRevoke(invite.inviteCodeId)
												}
											>
												<BanIcon className="size-3.5" />
												{revokingId === invite.inviteCodeId
													? "Revoking..."
													: "Revoke"}
											</Button>
										)}
									</div>
								);
							})}
						</div>
					)}
				</CardContent>
			</Card>

			<Dialog open={createOpen} onOpenChange={setCreateOpen}>
				<DialogContent className="sm:max-w-md">
					<DialogHeader>
						<DialogTitle>Create invite code</DialogTitle>
						<DialogDescription>
							Configure how many accounts can register with this code and when it
							expires.
						</DialogDescription>
					</DialogHeader>
					<form className="space-y-4" onSubmit={handleCreateSubmit}>
						<div className="space-y-2">
							<Label htmlFor="invite-note">Label (optional)</Label>
							<Input
								id="invite-note"
								value={note}
								onChange={(event) => setNote(event.target.value)}
								placeholder="e.g. For Alice"
								maxLength={128}
							/>
						</div>
						<div className="grid grid-cols-2 gap-3">
							<div className="space-y-2">
								<Label htmlFor="invite-max-uses">Max uses</Label>
								<Input
									id="invite-max-uses"
									type="number"
									min={1}
									value={maxUsesInput}
									onChange={(event) => setMaxUsesInput(event.target.value)}
									placeholder="Unlimited"
								/>
							</div>
							<div className="space-y-2">
								<Label htmlFor="invite-expiry">Expires</Label>
								<Select
									value={expiryPreset}
									onValueChange={(value) => {
										if (
											value === "never" ||
											value === "24h" ||
											value === "7d" ||
											value === "30d"
										) {
											setExpiryPreset(value);
										}
									}}
								>
									<SelectTrigger id="invite-expiry" className="w-full">
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										<SelectItem value="24h">In 24 hours</SelectItem>
										<SelectItem value="7d">In 7 days</SelectItem>
										<SelectItem value="30d">In 30 days</SelectItem>
										<SelectItem value="never">Never</SelectItem>
									</SelectContent>
								</Select>
							</div>
						</div>

						{createError !== null && (
							<Alert variant="destructive">
								<AlertCircleIcon />
								<AlertDescription>{createError}</AlertDescription>
							</Alert>
						)}

						<DialogFooter>
							<Button
								type="button"
								variant="outline"
								onClick={() => setCreateOpen(false)}
								disabled={creating}
							>
								Cancel
							</Button>
							<Button type="submit" disabled={creating}>
								{creating ? "Creating..." : "Create invite"}
							</Button>
						</DialogFooter>
					</form>
				</DialogContent>
			</Dialog>
		</>
	);
}
