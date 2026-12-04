import { serveBrandAsset } from "../lib/brand.server";
import { getBrandDir } from "../lib/site.server";
import type { Route } from "./+types/brand.$";

export async function loader({ params }: Route.LoaderArgs) {
	return serveBrandAsset(getBrandDir(), params["*"], import.meta.env.DEV);
}
