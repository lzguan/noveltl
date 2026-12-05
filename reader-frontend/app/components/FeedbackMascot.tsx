import type { MascotConfig, MascotEffect, MascotFrame, MascotMotion } from "../lib/mascot";

const MOTION_CLASSES: Record<MascotMotion, string> = {
	"idle-still": "mascot-idle",
	"idle-sleep": "mascot-idle mascot-motion-sleep",
	"perk-up": "mascot-listening",
	"listening-float": "mascot-float",
	"react-love": "mascot-react-love",
	"react-funny": "mascot-react-funny",
	"react-shocked": "mascot-react-shocked",
	"react-sad": "mascot-react-sad",
	"react-confused": "mascot-react-confused",
	"react-slap": "mascot-react-slap",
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

type FeedbackMascotProps = {
	frame?: MascotFrame | null;
	size?: "sm" | "md";
	config?: MascotConfig | null;
};

export function FeedbackMascot({ frame, size = "md", config }: FeedbackMascotProps) {
	const dimensions = size === "sm" ? "h-10 w-10" : "h-14 w-14";

	if (!config) {
		return <span className={`inline-flex shrink-0 ${dimensions}`} aria-hidden="true" />;
	}

	const activeFrame = frame ?? config.idleFrame;
	const px = size === "sm" ? 40 : 56;
	const motionClass = MOTION_CLASSES[activeFrame.motion] ?? "mascot-idle";
	const effect = activeFrame.effect ?? "none";
	const spriteSrc = config.sprites[activeFrame.pose] ?? config.sprites.idle ?? null;

	return (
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
	);
}
