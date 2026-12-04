function svgDataUrl(faceMarkup, blink = true) {
	const blinkCss = blink
		? "@keyframes b{0%,92%,100%{transform:scaleY(1)}96%{transform:scaleY(.15)}}.e{transform-box:fill-box;transform-origin:center;animation:b 4.5s ease-in-out infinite}"
		: "";
	const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none"><style>${blinkCss}</style><path d="M24 5C19 13 11 19.5 11 28.5C11 36.2 16.8 42 24 42C31.2 42 37 36.2 37 28.5C37 19.5 29 13 24 5Z" fill="#27272A" stroke="#FAF8F5" stroke-width="2.5" stroke-linejoin="round"/><path d="M17 18C18.5 15.2 21 12.2 23.5 9.2" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round" opacity="0.35"/>${faceMarkup}</svg>`;
	return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

const INKY_SPRITES = {
	idle: svgDataUrl(
		'<g class="e"><circle cx="19" cy="27.5" r="2.4" fill="#FAF8F5"/><circle cx="29" cy="27.5" r="2.4" fill="#FAF8F5"/></g><path d="M20.5 33C22 35 26 35 27.5 33" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
	),
	listening: svgDataUrl(
		'<g class="e"><circle cx="19" cy="27.5" r="2.4" fill="#FAF8F5"/><circle cx="29" cy="27.5" r="2.4" fill="#FAF8F5"/></g><circle cx="24" cy="33.5" r="2" fill="#FAF8F5"/>',
	),
	happy: svgDataUrl(
		'<g class="e"><path d="M16.5 27.5C17.6 25.4 20.4 25.4 21.5 27.5" stroke="#FAF8F5" stroke-width="2.4" stroke-linecap="round"/><path d="M26.5 27.5C27.6 25.4 30.4 25.4 31.5 27.5" stroke="#FAF8F5" stroke-width="2.4" stroke-linecap="round"/></g><path d="M20 32.5C21.8 35 26.2 35 28 32.5" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
	),
	love: svgDataUrl(
		'<g class="e"><path d="M16.5 27.5C17.6 25.4 20.4 25.4 21.5 27.5" stroke="#FAF8F5" stroke-width="2.4" stroke-linecap="round"/><path d="M26.5 27.5C27.6 25.4 30.4 25.4 31.5 27.5" stroke="#FAF8F5" stroke-width="2.4" stroke-linecap="round"/></g><path d="M20 32.5C21.8 35 26.2 35 28 32.5" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
	),
	funny: svgDataUrl(
		'<g class="e"><path d="M16.5 26L21 27.5L16.5 29" stroke="#FAF8F5" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M31.5 26L27 27.5L31.5 29" stroke="#FAF8F5" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></g><path d="M19.5 32.5Q24 37 28.5 32.5Z" fill="#FAF8F5"/>',
	),
	shocked: svgDataUrl(
		'<circle cx="19" cy="27" r="3.1" fill="#FAF8F5"/><circle cx="29" cy="27" r="3.1" fill="#FAF8F5"/><ellipse cx="24" cy="34" rx="2.6" ry="3.2" fill="#FAF8F5"/>',
		false,
	),
	sad: svgDataUrl(
		'<g class="e"><circle cx="19" cy="28" r="2.2" fill="#FAF8F5"/><circle cx="29" cy="28" r="2.2" fill="#FAF8F5"/><circle cx="31.5" cy="31.5" r="1.4" fill="#60A5FA"/></g><path d="M20.5 35C22 33 26 33 27.5 35" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
	),
	confused: svgDataUrl(
		'<g class="e"><circle cx="19" cy="27" r="2.8" fill="#FAF8F5"/><circle cx="29" cy="28" r="1.8" fill="#FAF8F5"/></g><path d="M20.5 34L27.5 32.5" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
	),
	slap: svgDataUrl(
		'<path d="M16.5 25.5L21 29M21 25.5L16.5 29M27 25.5L31.5 29M31.5 25.5L27 29" stroke="#FAF8F5" stroke-width="2.1" stroke-linecap="round"/><path d="M20 34Q22 32 24 34T28 34" stroke="#FAF8F5" stroke-width="2" stroke-linecap="round"/>',
		false,
	),
};

const INKY = {
	id: "inky",
	name: "Inky",
	prompt: "Feedback",
	sprites: INKY_SPRITES,
	idleFrame: { pose: "idle", motion: "idle-still", effect: "none" },
	clickedFrame: { pose: "listening", motion: "listening-float", effect: "none" },
	async onOpen(ctx) {
		await ctx.show({ pose: "listening", motion: "perk-up", effect: "perk-bang" }, 420);
	},
	async onEmoji(ctx, emoji) {
		if (emoji === "slap") {
			await ctx.show({ pose: "slap", motion: "react-slap", effect: "slap-impact" }, 720);
			return;
		}
		if (emoji === "love") {
			await ctx.show({ pose: "love", motion: "react-love", effect: "hearts" }, 850);
			return;
		}
		if (emoji === "funny") {
			await ctx.show({ pose: "funny", motion: "react-funny", effect: "none" }, 820);
			return;
		}
		if (emoji === "shocked") {
			await ctx.show({ pose: "shocked", motion: "react-shocked", effect: "perk-bang" }, 820);
			return;
		}
		if (emoji === "sad") {
			await ctx.show({ pose: "sad", motion: "react-sad", effect: "sweatdrop" }, 850);
			return;
		}
		await ctx.show({ pose: "confused", motion: "react-confused", effect: "sweatdrop" }, 850);
	},
	async onNoteSent(ctx) {
		await ctx.show({ pose: "happy", motion: "react-love", effect: "hearts" }, 850);
	},
};

export function getMascot() {
	return INKY;
}
