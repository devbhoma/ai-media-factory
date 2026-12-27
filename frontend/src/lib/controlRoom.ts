import { api } from "@/lib/api";

export type TaskStatus = "waiting" | "running" | "paused" | "done" | "failed" | "stopped";
export type TaskAction = "pause" | "resume" | "stop" | "restart" | "retry" | "first" | "now" | "delete";

export type WorkTask = {
  id: string;
  kind: string;
  label: string;
  lane: "heavy" | "upload" | "light";
  title: string;
  show: { id: string; name: string | null } | null;
  status: TaskStatus;
  request: string | null;
  progress: { label?: string; percent?: number | null; detail?: string };
  attempt: number;
  silent: boolean;
  place: number | null;
  not_before: string | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
  error: string;
  actions: TaskAction[];
  link: string | null;
  interruptible: boolean;
};

export type TaskDetail = WorkTask & { history: Array<{ at: string; text: string }>; log: string; crashes: number; auto_retries: number };

export type OlderFailure = { id: string; kind: string; label: string; title: string; error: string; updated_at: string; link: string };

export type WorkerAction = "start" | "stop" | "restart" | "force";
export type Worker = {
  name: "heavy" | "side";
  label: string;
  does: string;
  status: "working" | "idle" | "stopping" | "stopped" | "starting" | "silent" | "off";
  wanted: string;
  heartbeat_at: string | null;
  started_at: string | null;
  actions: WorkerAction[];
  old_code: boolean;
};
export type Workers = { separate: boolean; rows: Worker[] };

export type Overview = {
  at: string;
  mode: "queue" | "inline" | "celery";
  paused: boolean;
  counts: { running: number; waiting: number; paused: number; needs_you: number; failed: number };
  tasks: WorkTask[];
  older: OlderFailure[];
  workers: Workers;
};

export type PeriodicJob = {
  name: string;
  label: string;
  lane: string;
  warning: string;
  paused: boolean;
  status: string;
  error: string;
  last_run_at: string | null;
  next_run_at: string | null;
};

export type SystemInfo = {
  workers: Workers;
  periodic: PeriodicJob[];
  youtube: { connected: boolean; ends_at: string | null; known: boolean; soon: boolean };
  storage: { ok: boolean; path: string; free_gb: number | null; message?: string };
  memory_gb: number | null;
  ai: { enabled: boolean; running: boolean; model: string; installed: boolean };
  actions: Array<{ id: string; who: string; action: string; target: string; at: string }>;
};

export type Plan = {
  on: boolean;
  days: number[];
  times: string[];
  rule?: string;
  check_script: boolean;
  check_video: boolean;
  make: boolean;
  source?: "joined" | "prepared";
};
export type Format = "short" | "long";
export type PlannedSlot = {
  at: string;
  weekday: string;
  booked: boolean;
  episode_id: string | null;
  title: string | null;
  other_show: boolean;
  format: Format;
};
export type Clash = {
  a: { id: string; name: string; format: Format };
  b: { id: string; name: string; format: Format };
  when: string;
  can_take_turns: boolean;
};
export type ScheduledShow = {
  id: string;
  name: string;
  short: Plan;
  long: Plan;
  joinable: number;
  join_needs: number;
  note: string;
  spare: number;
  week: PlannedSlot[];
};
export type ScheduleView = {
  shows: ScheduledShow[];
  clashes: Clash[];
  totals: { shorts_a_week: number; long_a_week: number; minutes_a_week: number };
};
export type Effect = { shorts_a_week: number; long_a_week: number; minutes_a_week: number; clashes: Clash[] };

export type SlotAction = "retry" | "another" | "skip" | "use" | "hold" | "release";
/** The video that is being made for a coming publish time. */
export type SlotWork = {
  id: string;
  status: "making" | "yours" | "ready" | "leaving" | "stuck" | "booked" | "skipped" | "missed";
  note: string;
  steps_done: number;
  title: string | null;
  topic_id: string | null;
  href: string;
  actions: SlotAction[];
};

export type ProductionView = {
  steps: string[];
  slots: Array<PlannedSlot & { show: { id: string; name: string }; makes_itself: boolean; work: SlotWork | null }>;
  making: Array<{ id: string; title: string; show: string | null; steps_done: number; stage: string; stage_label: string; needs_you: boolean; href: string }>;
  booked: number;
  empty: number;
  days: number;
};

const post = <T,>(path: string, body?: unknown) =>
  api<T>(`/api/control-room${path}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const getOverview = () => api<Overview>("/api/control-room");
export const getSystem = () => api<SystemInfo>("/api/control-room/system");
export const getSchedule = () => api<ScheduleView>("/api/control-room/schedule");
export const getProduction = () => api<ProductionView>("/api/control-room/production");
export const actOnSlot = (id: string, action: SlotAction) => post<ProductionView>(`/production/${id}/${action}`);
export const getTask = (id: string) => api<TaskDetail>(`/api/control-room/tasks/${id}`);
export const actOnTask = (id: string, action: TaskAction) => post<{ task: TaskDetail | null }>(`/tasks/${id}/${action}`);
export const setPaused = (paused: boolean) => post<{ paused: boolean }>(paused ? "/pause-all" : "/resume-all");
export const actOnWorker = (name: string, action: WorkerAction) => post<Workers>(`/workers/${name}/${action}`);
export const actOnJob = (name: string, action: "run" | "pause" | "resume") => post<{ periodic: PeriodicJob[] }>(`/jobs/${name}/${action}`);
export const previewSchedule = (id: string, body: Partial<Record<Format, Plan>>) => post<Effect>(`/schedule/${id}/preview`, body);
export const saveSchedule = (id: string, body: Partial<Record<Format, Plan>>) =>
  api<ScheduleView>(`/api/control-room/schedule/${id}`, { method: "PUT", body: JSON.stringify(body) });
export const takeTurns = (first: string, second: string, save: boolean) =>
  post<{ shows: Array<{ id: string; name: string; rule: string }> }>("/schedule/take-turns", { first, second, save });

/** "4 min", "1 h 10 min" */
export function howLong(from: string | null, to?: string | null): string {
  if (!from) return "";
  const minutes = Math.max(0, Math.round(((to ? new Date(to).getTime() : Date.now()) - new Date(from).getTime()) / 60_000));
  return minuteText(minutes);
}

export function minuteText(minutes: number): string {
  if (minutes < 1) return "less than 1 min";
  if (minutes < 60) return `${minutes} min`;
  const rest = minutes % 60;
  if (minutes >= 1440) return `${Math.round(minutes / 1440)} days`;
  return rest ? `${Math.floor(minutes / 60)} h ${rest} min` : `${Math.floor(minutes / 60)} h`;
}
