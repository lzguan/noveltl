export const AppRoutes = {
	ROOT: "/",
	LOGIN: "/login",
	SETTINGS: "/settings",
	EDIT: {
		DASHBOARD: "/edit",
		NOVEL: "/edit/novels/:novelId",
	},
} as const;

export const routeTo = {
	edit: {
		dashboard: () => "/edit",
		novel: (novelId: string, params?: { chapterId?: string }) => {
			const base = `/edit/novels/${novelId}`;
			const qs = new URLSearchParams();
			if (params?.chapterId) qs.set("chapter-id", params.chapterId);
			const query = qs.toString();
			return query ? `${base}?${query}` : base;
		},
	},
};
