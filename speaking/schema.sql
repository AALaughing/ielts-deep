CREATE TABLE IF NOT EXISTS speaking_topics (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'custom',
    source_id TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (source, source_id)
);

CREATE TABLE IF NOT EXISTS speaking_assets (
    id TEXT PRIMARY KEY,
    relative_path TEXT NOT NULL UNIQUE,
    mime TEXT NOT NULL,
    source_url TEXT,
    kind TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS speaking_questions (
    id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL REFERENCES speaking_topics(id) ON DELETE CASCADE,
    part INTEGER NOT NULL CHECK (part IN (1, 2, 3)),
    prompt TEXT NOT NULL,
    cue_json TEXT NOT NULL DEFAULT '[]',
    reference_json TEXT NOT NULL DEFAULT '{}',
    prompt_asset_id TEXT REFERENCES speaking_assets(id) ON DELETE SET NULL,
    source_url TEXT,
    source_date TEXT,
    is_custom INTEGER NOT NULL DEFAULT 0 CHECK (is_custom IN (0, 1)),
    starred INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1)),
    review_pending INTEGER NOT NULL DEFAULT 0 CHECK (review_pending IN (0, 1)),
    personal_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_speaking_questions_part_topic
    ON speaking_questions(part, topic_id);
CREATE INDEX IF NOT EXISTS idx_speaking_questions_review
    ON speaking_questions(starred, review_pending);

CREATE TABLE IF NOT EXISTS speaking_sets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS speaking_sessions (
    id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('practice', 'mock')),
    status TEXT NOT NULL CHECK (status IN ('draft', 'running', 'completed', 'aborted')),
    parent_id TEXT REFERENCES speaking_sessions(id) ON DELETE SET NULL,
    plan_json TEXT NOT NULL DEFAULT '{}',
    state_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_speaking_sessions_status_created
    ON speaking_sessions(status, created_at);

CREATE TABLE IF NOT EXISTS speaking_answers (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES speaking_sessions(id) ON DELETE CASCADE,
    question_id TEXT REFERENCES speaking_questions(id) ON DELETE SET NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    question_snapshot_json TEXT NOT NULL,
    input_type TEXT NOT NULL CHECK (input_type IN ('text', 'audio')),
    draft_text TEXT NOT NULL DEFAULT '',
    submitted_text TEXT NOT NULL DEFAULT '',
    audio_path TEXT,
    duration_ms INTEGER,
    transcript_raw TEXT,
    transcript_corrected TEXT,
    prep_notes TEXT NOT NULL DEFAULT '',
    asr_segments_json TEXT NOT NULL DEFAULT '[]',
    asr_metadata_json TEXT NOT NULL DEFAULT '{}',
    submitted_at TEXT,
    UNIQUE (session_id, ordinal)
);

CREATE TABLE IF NOT EXISTS speaking_reports (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL UNIQUE REFERENCES speaking_sessions(id) ON DELETE CASCADE,
    input_snapshot_json TEXT NOT NULL,
    report_json TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS speaking_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES speaking_sessions(id) ON DELETE CASCADE,
    answer_id TEXT REFERENCES speaking_answers(id) ON DELETE SET NULL,
    report_id TEXT REFERENCES speaking_reports(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_speaking_messages_session
    ON speaking_messages(session_id, created_at);
