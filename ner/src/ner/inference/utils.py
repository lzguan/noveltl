from collections.abc import Generator

from ner.exceptions import ChunkTooLargeException, TokenDoesNotExistException
from ner.inference.interfaces import Tokenizer
from ner.params import SepPriority


def _chunk_blocks(text: str, separators: dict[str, SepPriority]) -> Generator[tuple[str, int, SepPriority | None]]:
    pos_last_sep = 0
    pos = 0
    while pos < len(text):
        if text[pos] in separators:
            yield text[pos_last_sep : pos + 1], pos_last_sep, separators[text[pos]]
            pos_last_sep = pos + 1
        pos += 1
    if pos > pos_last_sep:
        yield text[pos_last_sep:pos], pos_last_sep, None


def _chunk_paragraph(
    text: str, max_chunk_size: int, start_pos: int, words: list[tuple[str, int]]
) -> Generator[tuple[str, int]]:
    chunk_start_offset = 0
    chunk_cur_offset = 0
    chunk_size = 0
    for word, sz in words:
        if chunk_size + sz > max_chunk_size:
            yield text[chunk_start_offset:chunk_cur_offset], start_pos + chunk_start_offset
            chunk_start_offset = chunk_cur_offset
            chunk_size = 0
        chunk_cur_offset = text.find(word, chunk_cur_offset)
        if chunk_cur_offset == -1:
            raise TokenDoesNotExistException
        chunk_cur_offset += len(word)
        chunk_size += sz
    if chunk_size > 0:
        yield text[chunk_start_offset:], start_pos + chunk_start_offset


def chunk_text(
    text: str,
    separators: dict[str, SepPriority],
    tokenizer: Tokenizer,
    max_chunk_size: int,
    force_chunk: bool = False,
) -> Generator[tuple[str, int]]:
    priority_buffers: dict[SepPriority, tuple[int, int, int]] = {priority: (0, 0, 0) for priority in SepPriority}
    all_buffer: list[str] = []
    all_buffer_size = 0
    all_buffer_start = 0
    all_buffer_end = 0
    yielded = True

    for line, start_pos, priority in _chunk_blocks(text, separators):
        add_to_buffer = True
        words = tokenizer.tokenize_words(line)
        line_size = sum(sz for _, sz in words)
        while all_buffer_size + line_size > max_chunk_size:
            yielded = False
            for prio in SepPriority:
                idx, p_size, p_end = priority_buffers[prio]
                if idx > 0:
                    yield "".join(all_buffer[:idx]), all_buffer_start
                    yielded = True
                    for prio2 in SepPriority:
                        priority_buffers[prio2] = (
                            max(priority_buffers[prio2][0] - idx, 0),
                            max(priority_buffers[prio2][1] - p_size, 0),
                            max(priority_buffers[prio2][2], p_end),
                        )

                    all_buffer = all_buffer[idx:]
                    all_buffer_size = all_buffer_size - p_size
                    all_buffer_start = p_end
                    break
            if not yielded:
                if not force_chunk:
                    raise ChunkTooLargeException
                yield from _chunk_paragraph(line, max_chunk_size, start_pos, words)
                all_buffer_start = start_pos + len(line)
                all_buffer_end = all_buffer_start
                all_buffer = []
                all_buffer_size = 0
                for prio in SepPriority:
                    priority_buffers[prio] = (0, 0, all_buffer_start)
                add_to_buffer = False
                break
        if not add_to_buffer:
            continue
        all_buffer.append(line)
        all_buffer_size = all_buffer_size + line_size
        all_buffer_end = start_pos + len(line)
        if priority is None:
            continue
        for prio in SepPriority:
            if prio >= priority:
                priority_buffers[prio] = (len(all_buffer), all_buffer_size, all_buffer_end)

    if all_buffer:
        yield "".join(all_buffer), all_buffer_start
