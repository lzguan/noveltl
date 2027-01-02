import argparse
import getpass
import gzip
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import boto3
from botocore.config import Config

KIND = "reader_feedback.v1"
DEFAULT_BUCKET = "analytics"
SLUG_TIMESTAMP_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})(?:\.(\d{1,6}))?Z(?:\.jsonl\.gz)?$"
)


def _parse_until_slug(value: str) -> datetime | None:
    match = SLUG_TIMESTAMP_RE.search(value)
    if match is None:
        return None
    date_part, hour, minute, second, micros = match.groups()
    frac = f".{micros.ljust(6, '0')}" if micros else ""
    try:
        return datetime.fromisoformat(f"{date_part}T{hour}:{minute}:{second}{frac}+00:00")
    except ValueError:
        return None


def _s3_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT_URL"),
        region_name=os.environ.get("S3_REGION"),
        config=Config(
            s3={"addressing_style": os.environ.get("S3_ADDRESSING_STYLE", "auto")}
        ),
    )


def _latest_s3_export_until(bucket: str) -> str | None:
    prefix = f"exports/{KIND}/"
    paginator = _s3_client().get_paginator("list_objects_v2")
    latest: datetime | None = None
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj.get("Key", "")
            if not key.endswith(".jsonl.gz"):
                continue
            ts = _parse_until_slug(key)
            if ts is None:
                continue
            if latest is None or ts > latest:
                latest = ts
    return latest.isoformat() if latest is not None else None


def _login_for_token(api_url: str, username: str, password: str, timeout: float) -> str:
    body = json.dumps({"username": username, "password": password}).encode()
    req = Request(
        f"{api_url}/admin/login",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode())
    token = payload.get("accessToken")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Reader API /admin/login response missing accessToken")
    return token


def _export_feedback(
    api_url: str,
    token: str,
    since: str | None,
    until: str | None,
    timeout: float,
) -> tuple[bytes, str]:
    params: dict[str, str] = {}
    if since:
        params["since"] = since
    if until:
        params["until"] = until
    query = f"?{urlencode(params)}" if params else ""
    req = Request(
        f"{api_url}/admin/feedback/export{query}",
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/x-ndjson",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        export_until = (
            resp.headers.get("X-Export-Until") or until or datetime.now(UTC).isoformat()
        )
        return raw, export_until


def _format_until_slug(export_until: str) -> str:
    try:
        parsed = datetime.fromisoformat(export_until)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H-%M-%S.%fZ")
    except ValueError:
        return "".join(
            ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in export_until
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pull reader feedback NDJSON from reader-backend and write locally or upload to S3."
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("READER_API_URL", ""),
        help="Base URL of reader-backend (or set READER_API_URL)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("READER_ADMIN_TOKEN", ""),
        help="Admin bearer token (default: READER_ADMIN_TOKEN)",
    )
    parser.add_argument(
        "--username",
        default="",
        help="Admin username for /admin/login when --token is not given (prompted interactively if omitted)",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Exclusive lower bound ISO timestamp (or 'auto' to resume from latest S3 export)",
    )
    parser.add_argument(
        "--until", default=None, help="Inclusive upper bound ISO timestamp"
    )
    parser.add_argument(
        "--bucket",
        default=os.environ.get("ANALYTICS_BUCKET", DEFAULT_BUCKET),
        help="Target S3 bucket (default: ANALYTICS_BUCKET or analytics)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Write export to a local path instead of uploading to S3 (.gz writes gzipped NDJSON)",
    )
    parser.add_argument(
        "--timeout", type=float, default=60.0, help="HTTP request timeout in seconds"
    )

    args = parser.parse_args(argv)
    api_url = args.api_url.strip().rstrip("/")
    if not api_url:
        parser.error("Provide --api-url or set READER_API_URL.")

    token = args.token.strip()
    if not token:
        if not sys.stdin.isatty():
            parser.error("Provide --token when running non-interactively.")
        username = args.username.strip() or input("Reader admin username: ").strip()
        password = getpass.getpass("Reader admin password: ")
        if not username or not password:
            parser.error("Both username and password are required.")
        try:
            token = _login_for_token(api_url, username, password, args.timeout)
        except (HTTPError, URLError, RuntimeError) as exc:
            print(f"Failed to authenticate with {api_url}: {exc}", file=sys.stderr)
            return 1

    since = args.since
    if since == "auto":
        since = _latest_s3_export_until(args.bucket)
        if since:
            print(f"resuming from latest S3 export watermark: {since}")

    try:
        ndjson_bytes, export_until = _export_feedback(
            api_url, token, since, args.until, args.timeout
        )
    except (HTTPError, URLError) as exc:
        print(f"Failed to export feedback from {api_url}: {exc}", file=sys.stderr)
        return 1

    row_count = sum(1 for line in ndjson_bytes.splitlines() if line.strip())

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.suffix == ".gz":
            output_path.write_bytes(gzip.compress(ndjson_bytes, mtime=0))
        else:
            output_path.write_bytes(ndjson_bytes)
        print(f"wrote {row_count} row(s) to {output_path} (until={export_until})")
        return 0

    if row_count == 0:
        print(f"no new feedback rows to upload (until={export_until})")
        return 0

    slug = _format_until_slug(export_until)
    key = f"exports/{KIND}/{slug}.jsonl.gz"
    compressed = gzip.compress(ndjson_bytes, mtime=0)
    _s3_client().put_object(
        Bucket=args.bucket,
        Key=key,
        Body=compressed,
        ContentType="application/x-ndjson",
        ContentEncoding="gzip",
    )
    print(
        f"uploaded {row_count} row(s) to s3://{args.bucket}/{key} (until={export_until})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
