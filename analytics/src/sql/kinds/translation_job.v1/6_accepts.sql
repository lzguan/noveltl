SELECT
    (j->>'accept_id')::UUID AS accept_id,
    (j->>'job_id')::UUID AS job_id,
    (j->>'stage_id')::UUID AS stage_id,
    (j->>'stage_num')::INTEGER AS stage_num,
    (j->>'source_chapter_id')::UUID AS source_chapter_id,
    (j->>'target_novel_id')::UUID AS target_novel_id,
    (j->>'target_chapter_id')::UUID AS target_chapter_id,
    (j->>'target_chapter_num')::INTEGER AS target_chapter_num,
    (j->>'target_chapter_content_id')::UUID AS target_chapter_content_id,
    (j->>'created_at')::TIMESTAMPTZ AS created_at
FROM records
WHERE j->>'type' = 'accept'
