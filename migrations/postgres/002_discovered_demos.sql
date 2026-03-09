-- Store demo discovery in matches: add hltv_match_url, allow rows with only discovery data (nullable teams/map).

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'matches' AND column_name = 'hltv_match_url') THEN
    ALTER TABLE matches ADD COLUMN hltv_match_url TEXT;
  END IF;
END $$;

-- Allow "discovered only" rows (no teams/map until parsed)
ALTER TABLE matches ALTER COLUMN game_version DROP NOT NULL;
ALTER TABLE matches ALTER COLUMN map_name DROP NOT NULL;
ALTER TABLE matches ALTER COLUMN team_a_id DROP NOT NULL;
ALTER TABLE matches ALTER COLUMN team_b_id DROP NOT NULL;
ALTER TABLE matches ALTER COLUMN total_rounds DROP NOT NULL;

-- Defaults so we can omit when inserting discovered row
ALTER TABLE matches ALTER COLUMN game_version SET DEFAULT 'unknown';

-- Remove separate table if it existed from a previous 002
DROP TABLE IF EXISTS discovered_demos;
