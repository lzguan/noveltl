import { type RouteConfig, index, route } from "@react-router/dev/routes";

export default [
	index("routes/home.tsx"),
	route("healthz", "routes/healthz.ts"),
	route("brand/*", "routes/brand.$.ts"),
	route("settings", "routes/settings.ts"),
	route("admin", "routes/admin.ts"),
	route("admin/login", "routes/admin.login.tsx"),
	route("admin/dashboard", "routes/admin.dashboard.tsx"),
	route("admin/feedback", "routes/admin.feedback.tsx"),
	route("novel/:novelId", "routes/novel.tsx"),
	route("novel/:novelId/:chapterNum", "routes/chapter.tsx"),
	route("*", "routes/not-found.tsx"),
] satisfies RouteConfig;
