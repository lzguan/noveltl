import type { ReactNode } from "react";
import { Link } from "react-router";
import { useSiteConfig } from "../root";
import { SettingsBar } from "./SettingsBar";

export function SiteHeader({ extra }: { extra?: ReactNode }) {
	const site = useSiteConfig();
	return (
		<header className="border-b border-line">
			<div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3 px-4 py-3">
				<Link
					to="/"
					className="inline-flex items-center gap-2 font-semibold text-ink no-underline"
				>
					{site.logoUrl ? (
						<img
							src={site.logoUrl}
							alt=""
							width={24}
							height={24}
							className="h-6 w-6 object-contain"
						/>
					) : null}
					<span>{site.name}</span>
				</Link>
				<div className="flex flex-wrap items-center justify-center gap-3">
					<SettingsBar />
					{extra}
				</div>
			</div>
		</header>
	);
}
