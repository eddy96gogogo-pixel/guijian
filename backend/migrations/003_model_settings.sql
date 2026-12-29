CREATE TABLE IF NOT EXISTS model_configs (
  capability TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  base_url TEXT,
  model TEXT,
  api_key TEXT,
  options_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capability_profiles (
  capability TEXT PRIMARY KEY,
  supports_stream INTEGER NOT NULL DEFAULT 0,
  supports_json INTEGER NOT NULL DEFAULT 0,
  supports_tools INTEGER NOT NULL DEFAULT 0,
  embedding_dim INTEGER,
  checked_at TEXT NOT NULL,
  raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS task_routes (
  task_class TEXT PRIMARY KEY,
  route TEXT NOT NULL DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS usage_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  capability TEXT NOT NULL,
  provider TEXT NOT NULL,
  cost REAL NOT NULL DEFAULT 0,
  tokens_in INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
