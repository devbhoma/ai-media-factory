import type {
  Episode,
  PublishJob,
  PublishStatus,
  RenderProgress,
  ScriptDraftRun,
  Snapshot,
} from "@/lib/api";

export type ConnectionStatus = "idle" | "connecting" | "connected" | "reconnecting" | "disconnected";

export type RenderProgressPayload = {
  episode_id: string;
  state: "rendering";
  render_started_at: string | null;
  render_progress: RenderProgress;
  render_retry_at: string | null;
};

export type ScriptDraftCompletedPayload = {
  run: ScriptDraftRun;
  script_id: string;
  episode_id: string;
};

export type ScriptStatusChangedPayload = {
  script_id: string;
  topic_id: string;
  status: string;
  episode_id: string | null;
  episode_state: string | null;
};

export type PublishTerminalPayload = {
  status: PublishStatus;
  job: PublishJob;
  episode_state?: string;
};

export type AnalyticsCollectedPayload = {
  snapshots_added: number;
  recommendations: number;
};

export type RealtimeEventPayloadMap = {
  "research.started": Snapshot;
  "research.completed": Snapshot;
  "research.failed": Snapshot;
  "script_draft.queued": ScriptDraftRun;
  "script_draft.progress": ScriptDraftRun;
  "script_draft.completed": ScriptDraftCompletedPayload;
  "script_draft.failed": ScriptDraftRun;
  "script.status_changed": ScriptStatusChangedPayload;
  "render.queued": Episode;
  "render.progress": RenderProgressPayload;
  "render.completed": Episode;
  "render.failed": Episode;
  "episode.state_changed": Episode;
  "publish.started": PublishStatus;
  "publish.progress": PublishStatus;
  "publish.completed": PublishTerminalPayload;
  "publish.failed": PublishTerminalPayload;
  "analytics.collected": AnalyticsCollectedPayload;
};

export type RealtimeEventType = keyof RealtimeEventPayloadMap;

export type RealtimeEnvelope<K extends RealtimeEventType = RealtimeEventType> = {
  v: number;
  event_id: string;
  type: K;
  timestamp: string;
  channel_id: string;
  entity_type: string;
  entity_id: string;
  payload: RealtimeEventPayloadMap[K];
};

export type AnyRealtimeEvent = {
  [K in RealtimeEventType]: RealtimeEnvelope<K>;
}[RealtimeEventType];

export type WsConnectedPayload = {
  connection_id: string;
  user_id: string;
  channel_id: string;
  server_time: string;
  replayed_count: number;
  resync_required: boolean;
};

export type WsControlMessage =
  | { v: number; type: "ws.connected"; timestamp: string; payload: WsConnectedPayload }
  | { v: number; type: "pong"; timestamp: string; payload: { ts: string } }
  | { v: number; type: "ws.error"; timestamp: string; payload: { detail: string } };
