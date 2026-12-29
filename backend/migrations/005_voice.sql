CREATE TABLE IF NOT EXISTS audio_assets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER REFERENCES notes(id) ON DELETE CASCADE,
  file_path TEXT NOT NULL,
  original_name TEXT,
  mime TEXT,
  duration_s REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  expires_at TEXT
);

CREATE TABLE IF NOT EXISTS transcript_segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  audio_id INTEGER REFERENCES audio_assets(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  start_s REAL NOT NULL,
  end_s REAL NOT NULL,
  text TEXT NOT NULL,
  UNIQUE(note_id, idx)
);

CREATE TABLE IF NOT EXISTS hot_words (
  word TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tts_cache (
  text_hash TEXT NOT NULL,
  voice TEXT NOT NULL,
  file_path TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (text_hash, voice)
);

CREATE INDEX IF NOT EXISTS idx_segments_note ON transcript_segments(note_id);
CREATE INDEX IF NOT EXISTS idx_audio_note ON audio_assets(note_id);
