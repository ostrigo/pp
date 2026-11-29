-- Схема БД Poodle's Plate (итоговая, с учётом всех миграций).
-- Приложение применяет миграции из migrations/ по порядку и хранит версию
-- в PRAGMA user_version; этот файл — та же схема для быстрого просмотра.
-- Все даты дня — TEXT 'YYYY-MM-DD' в часовом поясе пользователя,
-- все метки времени — UTC в ISO-8601.

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    display_name  TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id          INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    sex              TEXT,
    birth_date       TEXT,
    height_cm        REAL,
    start_weight_kg  REAL,
    goal_weight_kg   REAL,
    goal_date        TEXT,
    activity_level   TEXT    NOT NULL DEFAULT 'moderate',
    goal_type        TEXT    NOT NULL DEFAULT 'loss',
    calorie_adjust_pct REAL  NOT NULL DEFAULT 20,
    kcal_target      INTEGER,
    protein_g        INTEGER,
    fat_g            INTEGER,
    carbs_g          INTEGER,
    water_ml_target  INTEGER NOT NULL DEFAULT 2500,
    glass_ml         INTEGER NOT NULL DEFAULT 250,
    steps_target     INTEGER NOT NULL DEFAULT 10000,
    timezone         TEXT    NOT NULL DEFAULT 'Europe/Moscow',
    theme            TEXT    NOT NULL DEFAULT 'light',
    language         TEXT    NOT NULL DEFAULT 'ru',
    plan_start_date  TEXT
);

CREATE TABLE IF NOT EXISTS ai_requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at        TEXT    NOT NULL,
    model             TEXT,
    input_text        TEXT,
    request_json      TEXT,
    raw_response      TEXT,
    http_status       INTEGER,
    parsed_ok         INTEGER NOT NULL DEFAULT 0,
    error             TEXT,
    latency_ms        INTEGER,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER
);

CREATE TABLE IF NOT EXISTS meals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day           TEXT    NOT NULL,
    eaten_at      TEXT    NOT NULL,
    title         TEXT    NOT NULL,
    meal_type     TEXT    NOT NULL DEFAULT 'snack'
                  CHECK (meal_type IN ('breakfast', 'lunch', 'dinner', 'snack')),
    source_text   TEXT,
    photo_mime    TEXT,
    photo_data    BLOB,
    total_kcal    REAL    NOT NULL DEFAULT 0,
    total_protein REAL    NOT NULL DEFAULT 0,
    total_fat     REAL    NOT NULL DEFAULT 0,
    total_carbs   REAL    NOT NULL DEFAULT 0,
    ai_request_id INTEGER REFERENCES ai_requests (id) ON DELETE SET NULL,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS meal_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    meal_id        INTEGER NOT NULL REFERENCES meals (id) ON DELETE CASCADE,
    name           TEXT    NOT NULL,
    grams          REAL    NOT NULL DEFAULT 0,
    kcal           REAL    NOT NULL DEFAULT 0,
    protein        REAL    NOT NULL DEFAULT 0,
    fat            REAL    NOT NULL DEFAULT 0,
    carbs          REAL    NOT NULL DEFAULT 0,
    edited_by_user INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS body_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id   INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day       TEXT    NOT NULL,
    weight_kg REAL,
    waist_cm  REAL,
    created_at TEXT   NOT NULL,
    UNIQUE (user_id, day)
);

CREATE TABLE IF NOT EXISTS daily_logs (
    user_id        INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day            TEXT    NOT NULL,
    water_ml       INTEGER NOT NULL DEFAULT 0,
    steps          INTEGER NOT NULL DEFAULT 0,
    day_started_at TEXT,
    PRIMARY KEY (user_id, day)
);

CREATE INDEX IF NOT EXISTS idx_meals_user_day ON meals (user_id, day);
CREATE INDEX IF NOT EXISTS idx_body_logs_user_day ON body_logs (user_id, day);
CREATE INDEX IF NOT EXISTS idx_ai_requests_user_created ON ai_requests (user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id);
