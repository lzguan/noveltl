export const AppRoutes = {
	ROOT: "/",
	LOGIN: "/login",
	REGISTER: "/register",
	SETTINGS: "/settings",
	EDIT: {
		DASHBOARD: "/edit",
		NOVEL: "/edit/novels/:novelId",
	},
} as const;

export const routeTo = {
	auth: {
		login: (redirect?: string) => {
			if (!redirect) return AppRoutes.LOGIN;
			const qs = new URLSearchParams({ redirect });
			return `${AppRoutes.LOGIN}?${qs.toString()}`;
		},
		register: (code?: string) => {
			if (!code) return AppRoutes.REGISTER;
			const qs = new URLSearchParams({ code });
			return `${AppRoutes.REGISTER}?${qs.toString()}`;
		},
	},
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
