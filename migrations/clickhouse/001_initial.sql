-- CS Event Explorer — ClickHouse initial schema
-- High-volume events and per-round stats (columnar).

-- Kill events (one row per kill)
CREATE TABLE IF NOT EXISTS kill_events (
    match_id      UInt64,
    round_num     UInt16,
    tick          Int32,
    attacker_id   UInt64,   -- player id (FK to PostgreSQL players.id or match_players)
    victim_id     UInt64,
    assister_id   UInt64,
    weapon        LowCardinality(String),
    headshot      UInt8,
    wallbang      UInt8,
    through_smoke UInt8,
    blind_kill    UInt8,
    no_scope      UInt8,
    trade_kill    UInt8,
    created_at    DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, tick)
SETTINGS index_granularity = 8192;

-- Bomb events (plant / defuse / explode)
CREATE TABLE IF NOT EXISTS bomb_events (
    match_id    UInt64,
    round_num   UInt16,
    event_type  LowCardinality(String),  -- 'plant' | 'defuse' | 'explode'
    tick        Int32,
    site        LowCardinality(Nullable(String)),  -- 'A' | 'B'
    player_id   UInt64,
    created_at  DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, tick)
SETTINGS index_granularity = 8192;

-- Utility events (flash, HE, Molotov)
CREATE TABLE IF NOT EXISTS utility_events (
    match_id        UInt64,
    round_num       UInt16,
    tick            Int32,
    event_type      LowCardinality(String),  -- 'flash' | 'he' | 'molotov'
    damage          Int32,
    enemies_flashed UInt8,
    attacker_id     UInt64,
    victim_id       UInt64,
    created_at      DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, tick)
SETTINGS index_granularity = 8192;

-- Per-player per-round stats (aggregates)
CREATE TABLE IF NOT EXISTS player_round_stats (
    match_id         UInt64,
    round_num        UInt16,
    player_id        UInt64,
    kills            UInt8,
    deaths           UInt8,
    assists          UInt8,
    damage           Int32,
    utility_damage   Int32,
    enemies_flashed  UInt8,
    first_kill       UInt8,
    first_death      UInt8,
    created_at       DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, player_id)
SETTINGS index_granularity = 8192;

-- Clutch situations (1vN and outcome)
CREATE TABLE IF NOT EXISTS clutch_events (
    match_id       UInt64,
    round_num      UInt16,
    player_id      UInt64,
    enemies_alive  UInt8,
    outcome        LowCardinality(String),  -- 'won' | 'lost'
    created_at     DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, player_id)
SETTINGS index_granularity = 8192;

-- Round state snapshots (alive counts, money, bomb at key ticks)
CREATE TABLE IF NOT EXISTS round_state_snapshots (
    match_id     UInt64,
    round_num    UInt16,
    tick         Int32,
    ct_alive     UInt8,
    t_alive      UInt8,
    ct_money     Int32,
    t_money      Int32,
    bomb_status  LowCardinality(Nullable(String)),  -- 'carried' | 'planted' | 'defused' | 'exploded' | NULL
    bomb_site    LowCardinality(Nullable(String)),   -- 'A' | 'B'
    created_at   DateTime64(3) DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (match_id, round_num, tick)
SETTINGS index_granularity = 8192;
