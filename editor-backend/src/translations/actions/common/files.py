import zlib
from collections.abc import AsyncIterable, AsyncIterator
from uuid import UUID

from src.files.access import fetch_file, insert_file, upload_file
from src.files.async_storage import AsyncObjectStore
from src.files.config import file_store_settings
from src.files.models import StoredFile
from src.translations.actions.actions import ActionTaskContext

_DECOMPRESS_CHUNK_SIZE = 1024 * 1024
_GZIP_WBITS = 16 + zlib.MAX_WBITS


async def _compress_gzip(chunks: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
    compressor = zlib.compressobj(wbits=_GZIP_WBITS)
    async for chunk in chunks:
        if not chunk:
            continue
        compressed = compressor.compress(chunk)
        if compressed:
            yield compressed
    tail = compressor.flush()
    if tail:
        yield tail


async def _decompress_gzip(
    chunks: AsyncIterable[bytes],
    *,
    max_chunk_size: int = _DECOMPRESS_CHUNK_SIZE,
) -> AsyncIterator[bytes]:
    seen_bytes = False
    decompressor = zlib.decompressobj(wbits=_GZIP_WBITS)
    async for chunk in chunks:
        if not chunk:
            continue
        seen_bytes = True
        pending = chunk
        while pending:
            if decompressor.eof:
                decompressor = zlib.decompressobj(wbits=_GZIP_WBITS)
            out = decompressor.decompress(pending, max_chunk_size)
            if out:
                yield out
            while decompressor.unconsumed_tail:
                out = decompressor.decompress(decompressor.unconsumed_tail, max_chunk_size)
                if out:
                    yield out
            if decompressor.eof:
                tail = decompressor.flush()
                if tail:
                    yield tail
                pending = decompressor.unused_data
            else:
                pending = b""

    if seen_bytes:
        tail = decompressor.flush()
        if tail:
            yield tail
        if not decompressor.eof:
            raise ValueError("Truncated gzip stream")


async def store_lines(context: ActionTaskContext, store: AsyncObjectStore, lines: AsyncIterable[bytes]) -> UUID:
    await context.db.commit()
    uploaded = await upload_file(
        store,
        _compress_gzip(lines),
        storage_name=file_store_settings.FILE_STORE_NAME,
        bucket=file_store_settings.S3_BUCKET,
        namespace="translations",
        content_type="application/jsonl",
        content_encoding="gzip",
    )
    file_id = await insert_file(context.db, uploaded)
    await context.db.commit()
    return file_id


async def fetch_stored_file(store: AsyncObjectStore, stored_file: StoredFile) -> AsyncIterator[bytes]:
    raw_chunks = fetch_file(store, stored_file)
    # Kept for backward compatibility with pre-gzip artifacts (content_encoding=None).
    if stored_file.content_encoding is None:
        async for chunk in raw_chunks:
            yield chunk
        return
    if stored_file.content_encoding == "gzip":
        async for chunk in _decompress_gzip(raw_chunks):
            yield chunk
        return
    raise ValueError(f"Unsupported content_encoding: {stored_file.content_encoding!r}")
