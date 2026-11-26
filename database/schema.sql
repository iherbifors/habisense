CREATE TABLE IF NOT EXISTS habit_events (
    id INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    habit_type TEXT NOT NULL CHECK (habit_type IN ('leg_shaking', 'nail_biting', 'face_touching', 'hand_to_face')),
    side TEXT NOT NULL CHECK (side IN ('left', 'right', 'unknown')),
    started_at TEXT NOT NULL,
    detected_at TEXT,
    ended_at TEXT,
    last_observed_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL CHECK (duration_seconds >= 0),
    repetition_count INTEGER NOT NULL CHECK (repetition_count >= 0),
    detection_score REAL CHECK (detection_score BETWEEN 0 AND 1),
    score_type TEXT CHECK (score_type IN ('rule_score', 'ml_probability')),
    status TEXT NOT NULL CHECK (status IN ('active', 'ended', 'unobservable', 'reclassified')),
    end_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK ((status = 'active') = (ended_at IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_habit_events_started ON habit_events (started_at, id);
CREATE INDEX IF NOT EXISTS idx_habit_events_type_started ON habit_events (habit_type, started_at, id);
CREATE INDEX IF NOT EXISTS idx_habit_events_active ON habit_events (event_id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    event_id TEXT UNIQUE REFERENCES habit_events(event_id),
    kind TEXT NOT NULL CHECK (kind IN ('habit', 'test')),
    habit_type TEXT,
    side TEXT,
    mode TEXT NOT NULL CHECK (mode IN ('dry_run', 'ntfy')),
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'sending', 'sent', 'mocked', 'failed', 'uncertain', 'suppressed', 'cancelled'
    )),
    attempts INTEGER NOT NULL DEFAULT 0,
    reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    next_attempt_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications (created_at, id);
CREATE INDEX IF NOT EXISTS idx_notifications_habit_created ON notifications (habit_type, created_at, id);
CREATE INDEX IF NOT EXISTS idx_notifications_pending ON notifications (next_attempt_at, id) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS alert_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    policy_json TEXT NOT NULL
);
