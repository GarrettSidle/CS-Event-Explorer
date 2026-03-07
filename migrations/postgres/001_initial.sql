-- CS Event Explorer — PostgreSQL initial schema
-- Match/team/player metadata and round-level data.

-- Teams (HLTV)
CREATE TABLE IF NOT EXISTS teams (
    id         BIGSERIAL PRIMARY KEY,
    hltv_id    INTEGER NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Players (Steam identity)
CREATE TABLE IF NOT EXISTS players (
    id         BIGSERIAL PRIMARY KEY,
    steam_id   BIGINT NOT NULL UNIQUE,
    name       TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Matches
CREATE TABLE IF NOT EXISTS matches (
    id              BIGSERIAL PRIMARY KEY,
    hltv_match_id   INTEGER NOT NULL,
    hltv_demo_id    INTEGER NOT NULL UNIQUE,
    game_version    TEXT NOT NULL,  -- 'cs2' | 'csgo'
    map_name        TEXT NOT NULL,
    server_name     TEXT,
    team_a_id       BIGINT NOT NULL REFERENCES teams(id),
    team_b_id       BIGINT NOT NULL REFERENCES teams(id),
    score_a         SMALLINT NOT NULL DEFAULT 0,
    score_b         SMALLINT NOT NULL DEFAULT 0,
    total_rounds     SMALLINT NOT NULL,
    overtime         BOOLEAN NOT NULL DEFAULT FALSE,
    duration_ticks   INTEGER,
    duration_seconds NUMERIC(12,2),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (hltv_match_id, hltv_demo_id)
);

CREATE INDEX IF NOT EXISTS idx_matches_hltv_demo_id ON matches(hltv_demo_id);
CREATE INDEX IF NOT EXISTS idx_matches_game_version ON matches(game_version);

-- Match roster (player participation per match)
CREATE TABLE IF NOT EXISTS match_players (
    id         BIGSERIAL PRIMARY KEY,
    match_id   BIGINT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    player_id  BIGINT NOT NULL REFERENCES players(id),
    team_id    BIGINT NOT NULL REFERENCES teams(id),
    side       TEXT NOT NULL,  -- 'CT' | 'T' (per half; can vary by half in real data — simplified here)
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (match_id, player_id)
);

CREATE INDEX IF NOT EXISTS idx_match_players_match_id ON match_players(match_id);

-- Rounds (one row per round per match)
CREATE TABLE IF NOT EXISTS rounds (
    id            BIGSERIAL PRIMARY KEY,
    match_id      BIGINT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    round_num     SMALLINT NOT NULL,
    winner_side   TEXT,       -- 'CT' | 'T' | NULL (e.g. draw/time)
    end_reason    TEXT,       -- elimination | bomb_explode | defuse | time
    start_tick    INTEGER,
    end_tick      INTEGER,
    duration_ticks INTEGER,
    bomb_planted  BOOLEAN NOT NULL DEFAULT FALSE,
    bomb_site     TEXT,       -- 'A' | 'B' | NULL
    ct_eq_val     INTEGER,    -- CT economy value (total or average)
    t_eq_val      INTEGER,    -- T economy value
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (match_id, round_num)
);

CREATE INDEX IF NOT EXISTS idx_rounds_match_id ON rounds(match_id);

-- Idempotency: which demos we have already processed
CREATE TABLE IF NOT EXISTS processed_demos (
    id            BIGSERIAL PRIMARY KEY,
    demo_id       INTEGER NOT NULL UNIQUE,  -- HLTV demo ID
    match_id      BIGINT NOT NULL REFERENCES matches(id),
    status        TEXT NOT NULL DEFAULT 'ok',  -- 'ok' | 'failed' | 'partial'
    error_message TEXT,
    game_version  TEXT NOT NULL,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_processed_demos_demo_id ON processed_demos(demo_id);
CREATE INDEX IF NOT EXISTS idx_processed_demos_status ON processed_demos(status);
