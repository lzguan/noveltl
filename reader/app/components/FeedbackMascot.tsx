import type { MascotConfig, MascotEffect, MascotFrame, MascotMotion } from "../lib/mascot";

export type { MascotConfig, MascotFrame };

const MOTION_CLASSES: Record<MascotMotion, string> = {
	"idle-still": "mascot-idle",
	"idle-sleep": "mascot-idle mascot-motion-sleep",
	"sword-fly": "mascot-motion-sword-fly",
	"perk-up": "mascot-listening",
	"listening-float": "inky-mascot",
	"arrogant-glare": "mascot-motion-arrogant",
	"react-love": "inky-react-love",
	"react-funny": "inky-react-funny",
	"react-shocked": "inky-react-shocked",
	"react-sad": "inky-react-sad",
	"react-confused": "inky-react-confused",
	"react-slap": "mascot-react-slap",
	"dodge-sidestep": "mascot-motion-dodge",
	"pole-bonk": "mascot-motion-pole-bonk",
	"tumble-off": "mascot-motion-tumble",
	"fly-back-in": "mascot-motion-fly-in",
	hidden: "mascot-motion-hidden",
};

function MascotOverlay({ effect }: { effect: MascotEffect }) {
	if (effect === "none") return null;

	if (effect === "sleep-zzz") {
		return (
			<span className="mascot-overlay mascot-effect-zzz" aria-hidden="true">
				<span className="mascot-z mascot-z-1">z</span>
				<span className="mascot-z mascot-z-2">Z</span>
			</span>
		);
	}

	if (effect === "perk-bang") {
		return (
			<span className="mascot-overlay mascot-effect-bang" aria-hidden="true">
				!
			</span>
		);
	}

	if (effect === "hearts") {
		return (
			<span className="mascot-overlay mascot-effect-hearts" aria-hidden="true">
				<span className="mascot-heart mascot-heart-1">♥</span>
				<span className="mascot-heart mascot-heart-2">♥</span>
			</span>
		);
	}

	if (effect === "sweatdrop") {
		return (
			<svg
				viewBox="0 0 16 20"
				className="mascot-overlay mascot-effect-sweat"
				aria-hidden="true"
				fill="none"
			>
				<path
					d="M8 2C8 2 13 9.5 13 13C13 15.8 10.8 18 8 18C5.2 18 3 15.8 3 13C3 9.5 8 2 8 2Z"
					fill="#60A5FA"
					stroke="#1E1E24"
					strokeWidth="1.8"
				/>
				<path
					d="M6.3 11.5C6 13 6.5 14.3 7.5 14.8"
					stroke="#FFFFFF"
					strokeWidth="1.4"
					strokeLinecap="round"
				/>
			</svg>
		);
	}

	if (effect === "slap-impact") {
		return (
			<svg
				viewBox="0 0 32 32"
				className="mascot-overlay mascot-effect-slap"
				aria-hidden="true"
				fill="none"
			>
				<path
					d="M16 2L19 11L29 8L22 16L30 23L20 22L18 30L13 21L4 25L10 16L3 10L12 11Z"
					fill="#FACC15"
					stroke="#EF4444"
					strokeWidth="2"
					strokeLinejoin="round"
				/>
			</svg>
		);
	}

	if (effect === "sword-wind") {
		return (
			<svg
				viewBox="0 0 64 28"
				className="mascot-overlay mascot-effect-wind"
				aria-hidden="true"
				fill="none"
			>
				<path
					d="M8 6L30 13M20 15L48 24M6 17L24 23"
					stroke="currentColor"
					strokeWidth="2"
					strokeLinecap="round"
					opacity="0.45"
				/>
			</svg>
		);
	}

	if (effect === "pole-slam") {
		return (
			<span className="mascot-overlay mascot-effect-pole" aria-hidden="true">
				<svg viewBox="0 0 84 36" className="h-full w-full overflow-visible" fill="none">
					<rect
						x="-4"
						y="14"
						width="88"
						height="9"
						rx="4"
						fill="#94A3B8"
						stroke="#18181B"
						strokeWidth="2.2"
					/>
					<path d="M0 17H80" stroke="#E2E8F0" strokeWidth="1.8" strokeLinecap="round" />
					<path d="M0 21H80" stroke="#64748B" strokeWidth="1.4" strokeLinecap="round" />
					<path
						d="M36 2L39 11L49 8L42 16L50 23L40 22L38 31L32 22L22 25L29 16L22 9L32 11Z"
						fill="#FDE047"
						stroke="#DC2626"
						strokeWidth="2"
						strokeLinejoin="round"
					/>
				</svg>
			</span>
		);
	}

	if (effect === "falling-stars") {
		return (
			<span className="mascot-overlay mascot-effect-stars" aria-hidden="true">
				<span className="mascot-star mascot-star-1">★</span>
				<span className="mascot-star mascot-star-2">✦</span>
				<span className="mascot-star mascot-star-3">★</span>
			</span>
		);
	}

	return <span className="mascot-overlay mascot-effect-aura" aria-hidden="true" />;
}

type FeedbackMascotProps = {
	frame?: MascotFrame | null;
	size?: "sm" | "md";
	config?: MascotConfig | null;
};

export function FeedbackMascot({ frame, size = "md", config }: FeedbackMascotProps) {
	const isLarge = config?.size === "lg";
	const dimensions = isLarge
		? size === "sm"
			? "h-11 w-11"
			: "h-16 w-16"
		: size === "sm"
			? "h-10 w-10"
			: "h-14 w-14";

	if (!config) {
		return <span className={`inline-flex shrink-0 ${dimensions}`} aria-hidden="true" />;
	}

	const activeFrame = frame ?? config.idleFrame;
	const px = isLarge ? (size === "sm" ? 44 : 64) : size === "sm" ? 40 : 56;
	const motionClass = MOTION_CLASSES[activeFrame.motion] ?? "mascot-idle";
	const effect = activeFrame.effect ?? "none";
	const spriteSrc =
		activeFrame.pose === "hidden"
			? null
			: (config.sprites[activeFrame.pose] ?? config.sprites.idle ?? null);

	return (
		<span className="relative inline-flex shrink-0 items-center justify-center">
			{activeFrame.bubble ? (
				<span
					key={`bubble:${activeFrame.seq ?? 0}:${activeFrame.bubble}`}
					role="status"
					className="mascot-bubble pointer-events-none absolute bottom-full left-0 z-30 mb-2 w-max max-w-[14rem] rounded-lg border border-ink/25 bg-page px-2.5 py-1 text-left text-[11px] leading-snug font-medium text-ink shadow-md"
				>
					{activeFrame.bubble}
				</span>
			) : null}

			<span
				data-mascot-id={config.id}
				data-mascot-pose={activeFrame.pose}
				className={`relative inline-flex shrink-0 items-center justify-center ${dimensions}`}
				aria-hidden="true"
			>
				<MascotOverlay effect={effect} />
				<span
					key={`motion:${config.id}:${activeFrame.pose}:${activeFrame.motion}:${activeFrame.seq ?? 0}`}
					className={`${motionClass} relative z-10 inline-flex h-full w-full items-center justify-center`}
				>
					{spriteSrc ? (
						<img
							src={spriteSrc}
							alt=""
							width={px}
							height={px}
							className="h-full w-full object-contain select-none"
						/>
					) : (
						<span className="block h-full w-full" />
					)}
				</span>
			</span>
		</span>
	);
}
