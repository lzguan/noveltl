function parseResponseBody(res: Response, body: string | null): unknown {
	if (!body) return {};
	try {
		return JSON.parse(body);
	} catch {
		const contentType = res.headers.get("content-type") ?? "";
		const trimmed = body.trim();
		if (contentType.toLowerCase().startsWith("text/plain") && trimmed.length > 0) {
			return { detail: trimmed };
		}
		return {
			detail: res.statusText || `Request failed (HTTP ${res.status}).`,
		};
	}
}

export const customFetch = async <T>(url: string, options: RequestInit): Promise<T> => {
	const res = await fetch(url, {
		...options,
		credentials: "include",
	});

	const body = [204, 205, 304].includes(res.status) ? null : await res.text();
	const data = parseResponseBody(res, body);

	return { status: res.status, data, headers: res.headers } as T;
};
