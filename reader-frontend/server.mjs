import { createRequestHandler } from "@react-router/express";
import compression from "compression";
import express from "express";
import path from "node:path";
import { pathToFileURL } from "node:url";

process.env.NODE_ENV ??= "production";

const port = Number.parseInt(process.env.PORT ?? "3000", 10);
const host = process.env.HOST;
const buildPath = path.resolve(process.argv[2] ?? "./build/server/index.js");
const build = await import(pathToFileURL(buildPath).href);
const assetsBuildDirectory = path.resolve(path.dirname(buildPath), "..", "client");
const publicPath = build.publicPath ?? "/";

const app = express();
app.disable("x-powered-by");
// Trust the immediate reverse proxy (Caddy) so X-Forwarded-Proto/Host produce the
// real https:// request.url origin required by React Router's action CSRF check.
app.set("trust proxy", 1);
app.use(compression());
app.use(
	path.posix.join(publicPath, "assets"),
	express.static(path.join(assetsBuildDirectory, "assets"), {
		immutable: true,
		maxAge: "1y",
	}),
);
app.use(publicPath, express.static(assetsBuildDirectory, { maxAge: "1h" }));
app.use(express.static("public", { maxAge: "1h" }));
app.all(
	"*",
	createRequestHandler({
		build,
		mode: process.env.NODE_ENV,
	}),
);

function onListen() {
	console.log(`[reader-frontend] listening on http://${host ?? "0.0.0.0"}:${port}`);
}

const server = host ? app.listen(port, host, onListen) : app.listen(port, onListen);

for (const signal of ["SIGTERM", "SIGINT"]) {
	process.once(signal, () => {
		server.close((error) => {
			if (error) console.error(error);
		});
	});
}
