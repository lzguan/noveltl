export type SiteConfig = {
	name: string;
	logoUrl: string | null;
	faviconUrl: string | null;
	mascotModuleUrl: string;
};

export const DEFAULT_SITE_NAME = "NovelTL Reader";
export const DEFAULT_MASCOT_MODULE_URL = "/mascot/inky.mjs";
