async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${text.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

const post = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export interface ServiceStatus {
  version: string;
  data_dir: string;
  db_ready: boolean;
  host: string;
  port: number;
}

export interface Source { id: number; path: string; kind: string; last_synced_at: string | null; }
export interface NoteSummary {
  id: number; source_id: number; rel_path: string; title: string; note_type: string;
  tags: string[]; body: string; word_count: number; deep_status: string;
  created_at: string | null; updated_at: string; deleted_at: string | null;
}
export interface NoteChunk { idx: number; heading: string | null; text: string; char_start: number; char_end: number; }
export interface NoteDetail extends NoteSummary {
  frontmatter: Record<string, unknown>;
  links: string[];
  chunks: NoteChunk[];
}
export interface TranscriptSegment { idx: number; start_s: number; end_s: number; text: string; }
export interface TranscriptResponse { note_id: number; segments: TranscriptSegment[]; has_audio: boolean; }
export interface Topic { id: number; name: string; summary: string; note_ids: number[]; }
export interface Todo { id: number; note_id: number; text: string; due: string | null; done: number; note_title?: string; }
export interface Job { id: number; kind: string; status: string; progress: number; total: number; error: string | null; }
export interface SearchHit { note_id: number; chunk_id: number; score: number; snippet: string; heading: string | null; }
export interface AskResponse { answer: string; citations: { note_id: number; time?: string | null }[]; tool_trace: unknown[]; }
export interface Brief { id: number; kind: string; content: string; created_at: string; }
export interface Approval { id: number; action: string; payload: Record<string, unknown>; status: string; }

export const fetchStatus = () => request<ServiceStatus>("/api/status");

export const fetchSources = () => request<Source[]>("/api/sources");
export const addSource = (path: string) => post<{ id: number; sync: Record<string, number> }>("/api/sources", { path });
export const syncSource = (id: number) => post<Record<string, number>>(`/api/sources/${id}/sync`);

export const fetchNotes = () => request<NoteSummary[]>("/api/notes");
export const fetchNote = (id: number) => request<NoteDetail>(`/api/notes/${id}`);
export const fetchTranscript = (id: number) => request<TranscriptResponse>(`/api/notes/${id}/transcript`);
export const audioUrl = (id: number) => `/api/notes/${id}/audio`;

export const fastOrganize = (sourceId?: number) =>
  post<{ notes_indexed: number; chunks_indexed: number; chunks_embedded: number; links_resolved: number }>(
    "/api/organize/fast", sourceId ? { source_id: sourceId } : {}
  );
export const deepOrganize = () => post<{ job_id: number; note_count: number }>("/api/organize/deep", {});
export const searchNotes = (query: string, limit = 10) => post<SearchHit[]>("/api/search", { query, limit });

export const fetchJobs = () => request<Job[]>("/api/jobs");
export const fetchTodos = () => request<Todo[]>("/api/todos");
export const fetchTopics = () => request<Topic[]>("/api/topics");
export const rebuildTopics = () => post<{ topics: Topic[] }>("/api/topics/rebuild");

export const askQuestion = (question: string) => post<AskResponse>("/api/ask", { question });
export const captureText = (text: string) =>
  post<{ note_id: number; structured: Record<string, unknown>; related: unknown[] }>("/api/capture", { text });

export const generateDailyBrief = () => post<{ brief: string }>("/api/briefs/daily");
export const generateWeeklyBrief = () => post<{ draft: string }>("/api/briefs/weekly");
export const fetchBrief = (kind: string) => request<Brief>(`/api/briefs/${kind}`);

export const fetchApprovals = (status?: string) =>
  request<Approval[]>(status ? `/api/approvals?status=${status}` : "/api/approvals");
export const decideApproval = (id: number, approve: boolean) =>
  post<{ id: number; status: string }>(`/api/approvals/${id}/decide`, { approve });

export const fetchHotWords = () => request<string[]>("/api/hot-words");
export const addHotWord = (word: string) => post<{ added: boolean; words: string[] }>("/api/hot-words", { word });
export const removeHotWord = (word: string) =>
  request<{ removed: boolean; words: string[] }>(`/api/hot-words/${encodeURIComponent(word)}`, { method: "DELETE" });

export const uploadVoice = (file: File, transcode = true) => {
  const form = new FormData();
  form.append("file", file);
  form.append("transcode", String(transcode));
  return request<{ note_id: number; audio_id: number; duration_s: number; segment_count: number }>(
    "/api/voice/upload", { method: "POST", body: form }
  );
};

export interface Finding {
  id: number; kind: string; severity: string; title: string; detail: string;
  suggestion: string; evidence: { source: string; note_id: number; snippet: string }[];
  needs_review: number; status: string;
}
export interface Draft {
  id: number; title: string; body: string; tags: string[]; status: string;
  source_finding_id: number | null; source_note_id: number | null;
}
export interface Conversation { id: number; title: string; updated_at: string; }
export interface ChatMessage { id: number; role: string; content: string; citations: { note_id: number; time?: string | null }[]; }

export const reviewNote = (noteId: number) =>
  post<{ findings: Finding[] }>(`/api/notes/${noteId}/review`);
export const fetchFindings = (noteId: number) => request<Finding[]>(`/api/notes/${noteId}/findings`);
export const updateFinding = (id: number, status: string) =>
  request<{ id: number; status: string }>(`/api/findings/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
  });
export const draftFromFinding = (id: number, requirements = "") =>
  post<{ draft_id: number }>(`/api/findings/${id}/draft`, { requirements });
export const markTechNote = (noteId: number, isTech: boolean) =>
  post<{ note_id: number; is_tech: boolean }>(`/api/notes/${noteId}/tech-mark`, { is_tech: isTech });

export const fetchDrafts = () => request<Draft[]>("/api/drafts");
export const updateDraft = (id: number, patch: { title?: string; body?: string }) =>
  request<Draft>(`/api/drafts/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
  });
export const acceptDraft = (id: number) => post<{ note_id: number }>(`/api/drafts/${id}/accept`);
export const rejectDraft = (id: number) => post<{ status: string }>(`/api/drafts/${id}/reject`);

export const fetchConversations = () => request<Conversation[]>("/api/conversations");
export const createConversation = (title = "新对话") => post<Conversation>("/api/conversations", { title });
export const fetchMessages = (id: number) => request<ChatMessage[]>(`/api/conversations/${id}/messages`);

export function streamChat(
  conversationId: number, content: string, mode: string,
  onDelta: (delta: string) => void, onDone: () => void
): () => void {
  const controller = new AbortController();
  fetch(`/api/conversations/${conversationId}/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content, mode }),
    signal: controller.signal,
  }).then(async (res) => {
    const reader = res.body?.getReader();
    if (!reader) { onDone(); return; }
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() ?? "";
      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (data === "[DONE]") { onDone(); return; }
        try { onDelta(JSON.parse(data).delta ?? ""); } catch { /* ignore */ }
      }
    }
    onDone();
  }).catch(() => onDone());
  return () => controller.abort();
}

export const fetchVoiceRealtimeStatus = () =>
  request<{ available: boolean; reason: string }>("/api/voice-realtime/status");

export interface ModelConfigEntry {
  capability: string; kind: string; base_url: string | null; model: string | null;
  has_api_key: boolean; options: Record<string, unknown>;
  profile: { supports_stream: boolean; supports_json: boolean; supports_tools: boolean; embedding_dim: number | null; checked_at: string } | null;
}
export interface ModelSettings {
  tier: string; allow_external: boolean; monthly_budget: number | null; month_spend: number;
  routes: Record<string, string>; runtime_ready: boolean; blocking_reason: string;
  configs: ModelConfigEntry[];
}
export interface HardwareInfo {
  arch: string; avx2: boolean; avx512: boolean; memory_gb: number; disk_free_gb: number;
  recommended: { id: string; capability: string; name: string; size_gb: number; min_memory_gb: number; est_tokens_per_s: number }[];
}

export const fetchModelSettings = () => request<ModelSettings>("/api/settings/models");
export const putModelConfig = (capability: string, body: { kind: string; base_url?: string | null; model?: string | null; api_key?: string | null }) =>
  request<ModelConfigEntry>(`/api/settings/models/${capability}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
export const putRuntimeSettings = (body: { tier?: string; allow_external?: boolean; monthly_budget?: number }) =>
  request<{ tier: string; allow_external: boolean; monthly_budget: number | null; month_spend: number }>("/api/settings/runtime", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
export const probeModel = (body: { capability: string; base_url?: string; model?: string; api_key?: string }) =>
  post<{ ok: boolean; supports_stream?: boolean; supports_json?: boolean; supports_tools?: boolean; embedding_dim?: number; error?: string }>("/api/settings/probe", body);
export const fetchHardware = () => request<HardwareInfo>("/api/settings/hardware");

export interface ReviewQueueItem { note_id: number; title: string; note_type: string; reviewed: boolean; open_findings: number; }
export interface ScheduleInfo { daily_enabled: boolean; daily_time: string; weekly_enabled: boolean; weekly_time: string; last_daily: string; last_weekly: string; }
export interface LocalModelsInfo {
  dir: string; ready: boolean;
  llama_server: { path: string; exists: boolean };
  model: { path: string; exists: boolean };
  files: { name: string; size_mb: number }[];
}

export const uploadImage = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return request<{ note_id: number; title: string; text_length: number }>("/api/images/upload", { method: "POST", body: form });
};
export const fetchReviewQueue = () => request<ReviewQueueItem[]>("/api/review/queue");
export const reviewBatch = (noteIds: number[]) =>
  post<{ results: { note_id: number; ok: boolean; findings?: number; error?: string }[] }>("/api/review/batch", { note_ids: noteIds });
export const exportNotes = (path: string) => post<{ path: string; exported: number }>("/api/export", { path });
export const backupNow = (path: string) => post<{ path: string; notes_exported: number }>("/api/backup", { path });
export const fetchLocalModels = () => request<LocalModelsInfo>("/api/settings/local-models");
export const fetchSchedule = () => request<ScheduleInfo>("/api/settings/schedule");
export const putSchedule = (body: { daily_enabled?: boolean; daily_time?: string; weekly_enabled?: boolean; weekly_time?: string }) =>
  request<ScheduleInfo>("/api/settings/schedule", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
export const putRoute = (taskClass: string, route: string) =>
  request<{ task_class: string; route: string }>("/api/settings/routes", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task_class: taskClass, route }),
  });

export const transcribeAudio = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return request<{ text: string; segments: { start: number; end: number; text: string }[] }>(
    "/api/asr/transcribe", { method: "POST", body: form }
  );
};

export interface RuntimeStatus { chat_ready: boolean; asr_ready: boolean; tts_ready: boolean; blocking_reason: string; }
export const fetchRuntimeStatus = () => request<RuntimeStatus>("/api/settings/runtime-status");

export const updateTranscript = (noteId: number, texts: string[]) =>
  request<{ note_id: number; segments: TranscriptSegment[] }>(`/api/notes/${noteId}/transcript`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texts }),
  });

export interface RealtimeSettings {
  provider: "batch" | "self_hosted" | "cloud";
  transport: "ws" | "webrtc";
  cloud_endpoint: string;
  cloud_model: string;
  has_cloud_api_key: boolean;
  self_hosted_endpoint: string;
  asr_ready: boolean;
  webrtc_available: boolean;
}
export const fetchRealtimeSettings = () => request<RealtimeSettings>("/api/realtime/settings");
export const putRealtimeSettings = (body: Partial<{
  provider: string; transport: string; cloud_endpoint: string; cloud_model: string;
  cloud_api_key: string; self_hosted_endpoint: string;
}>) =>
  request<RealtimeSettings>("/api/realtime/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
