"use client";

import { api, createWsTicket, getToken, getWsBaseUrl } from "@/lib/api";
import type {
  AnyRealtimeEvent,
  ConnectionStatus,
  RealtimeEnvelope,
  RealtimeEventType,
  WsControlMessage,
} from "@/lib/realtime/types";

const HEARTBEAT_INTERVAL_MS = 25_000;
const PONG_TIMEOUT_MS = 10_000;
const STABLE_CONNECTION_MS = 5_000;
const BASE_BACKOFF_MS = 1_000;
const MAX_BACKOFF_MS = 30_000;
const RELEASE_GRACE_MS = 150;
const MAX_SEEN_IDS = 500;

export type EventListener<K extends RealtimeEventType = RealtimeEventType> = (
  event: RealtimeEnvelope<K>,
) => void;
export type StatusListener = (snapshot: ConnectionSnapshot) => void;
export type ReconnectListener = (reason: "reconnected" | "resync_required") => void;

export type ConnectionSnapshot = {
  status: ConnectionStatus;
  lastConnectedAt: number | null;
};

const REALTIME_ENABLED = process.env.NEXT_PUBLIC_REALTIME_ENABLED !== "false";

export class RealtimeClient {
  private socket: WebSocket | null = null;
  private status: ConnectionStatus = "idle";
  private lastConnectedAt: number | null = null;
  private lastEventId: string | null = null;

  private refCount = 0;
  private releaseTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private pongTimer: ReturnType<typeof setTimeout> | null = null;
  private stableTimer: ReturnType<typeof setTimeout> | null = null;

  private attempt = 0;
  private connecting = false;
  private manualDisconnect = false;
  private hasConnectedOnce = false;
  private pendingReconnectResync = false;
  private browserListenersBound = false;

  private readonly seenOrder: string[] = [];
  private readonly seenSet = new Set<string>();
  private readonly entityTimestamps = new Map<string, number>();

  private readonly eventListeners = new Map<string, Set<(event: AnyRealtimeEvent) => void>>();
  private readonly statusListeners = new Set<StatusListener>();
  private readonly reconnectListeners = new Set<ReconnectListener>();

  getSnapshot(): ConnectionSnapshot {
    return { status: this.status, lastConnectedAt: this.lastConnectedAt };
  }

  acquire(): void {
    if (typeof window === "undefined" || !REALTIME_ENABLED) return;
    if (this.releaseTimer) {
      clearTimeout(this.releaseTimer);
      this.releaseTimer = null;
    }
    this.refCount += 1;
    this.manualDisconnect = false;
    this.bindBrowserListeners();
    if (this.refCount === 1 || (!this.socket && !this.connecting)) {
      void this.connect();
    }
  }

  release(): void {
    if (typeof window === "undefined") return;
    this.refCount = Math.max(0, this.refCount - 1);
    if (this.refCount > 0) return;
    if (this.releaseTimer) clearTimeout(this.releaseTimer);
    this.releaseTimer = setTimeout(() => {
      this.releaseTimer = null;
      if (this.refCount === 0) {
        this.teardown(false);
      }
    }, RELEASE_GRACE_MS);
  }

  disconnect(): void {
    this.refCount = 0;
    if (this.releaseTimer) {
      clearTimeout(this.releaseTimer);
      this.releaseTimer = null;
    }
    this.lastEventId = null;
    this.hasConnectedOnce = false;
    this.pendingReconnectResync = false;
    this.seenOrder.length = 0;
    this.seenSet.clear();
    this.entityTimestamps.clear();
    this.teardown(true);
  }

  reconnectNow(): void {
    if (typeof window === "undefined" || !REALTIME_ENABLED) return;
    this.manualDisconnect = false;
    this.attempt = 0;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      try {
        this.socket.close(1000, "Manual reconnect");
      } catch {
        /* ignore */
      }
      this.socket = null;
    }
    void this.connect();
  }

  onEvent<K extends RealtimeEventType>(type: K, listener: EventListener<K>): () => void {
    let set = this.eventListeners.get(type);
    if (!set) {
      set = new Set();
      this.eventListeners.set(type, set);
    }
    const wrapped = listener as (event: AnyRealtimeEvent) => void;
    set.add(wrapped);
    return () => {
      set?.delete(wrapped);
      if (set && set.size === 0) {
        this.eventListeners.delete(type);
      }
    };
  }

  onStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  onReconnect(listener: ReconnectListener): () => void {
    this.reconnectListeners.add(listener);
    return () => {
      this.reconnectListeners.delete(listener);
    };
  }

  private setStatus(next: ConnectionStatus): void {
    if (this.status === next) return;
    this.status = next;
    const snap = this.getSnapshot();
    this.statusListeners.forEach((listener) => {
      try {
        listener(snap);
      } catch {
        /* isolate subscriber errors */
      }
    });
  }

  private async connect(): Promise<void> {
    if (typeof window === "undefined" || !REALTIME_ENABLED) return;
    if (this.manualDisconnect || this.refCount <= 0) return;
    if (this.connecting) return;
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const token = getToken();
    if (!token) {
      this.setStatus("disconnected");
      return;
    }
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      this.setStatus("disconnected");
      return;
    }

    this.connecting = true;
    this.setStatus(this.hasConnectedOnce ? "reconnecting" : "connecting");

    let ticket: string;
    try {
      const issued = await createWsTicket();
      ticket = issued.ticket;
    } catch {
      this.connecting = false;
      if (!this.manualDisconnect && this.refCount > 0) {
        this.scheduleReconnect();
      }
      return;
    }

    if (this.manualDisconnect || this.refCount <= 0) {
      this.connecting = false;
      return;
    }

    const params = new URLSearchParams({ ticket });
    if (this.lastEventId) {
      params.set("last_event_id", this.lastEventId);
    }
    const url = `${getWsBaseUrl()}/api/ws?${params.toString()}`;

    let ws: WebSocket;
    try {
      ws = new WebSocket(url);
    } catch {
      this.connecting = false;
      this.scheduleReconnect();
      return;
    }

    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) return;
      this.connecting = false;
      this.startHeartbeat(ws);
      this.stableTimer = setTimeout(() => {
        this.attempt = 0;
      }, STABLE_CONNECTION_MS);
    };

    ws.onmessage = (event: MessageEvent) => {
      if (this.socket !== ws || typeof event.data !== "string") return;
      this.handleRawMessage(event.data);
    };

    ws.onerror = () => {
      // Browser fires onclose immediately after onerror; reconnect handled there.
    };

    ws.onclose = (event: CloseEvent) => {
      if (this.socket !== ws) return;
      this.socket = null;
      this.connecting = false;
      this.clearConnectionTimers();

      if (this.manualDisconnect || this.refCount <= 0) {
        this.setStatus("disconnected");
        return;
      }

      if (event.code === 4401) {
        // A rejected socket ticket (expired, already used, lost by Redis) is not proof the login
        // ended. Ask the API: if the session is really gone, api() signs out; otherwise retry.
        this.setStatus("disconnected");
        api("/api/auth/me").then(
          () => this.scheduleReconnect(),
          (error: unknown) => {
            if (error instanceof Error && error.message === "Login required") this.manualDisconnect = true;
            else this.scheduleReconnect();
          },
        );
        return;
      }

      if (this.hasConnectedOnce) {
        this.pendingReconnectResync = true;
      }
      this.scheduleReconnect();
    };
  }

  private handleRawMessage(raw: string): void {
    let parsed: WsControlMessage | AnyRealtimeEvent;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return;
    }
    if (!parsed || typeof parsed !== "object" || !("type" in parsed)) return;

    if (parsed.type === "pong") {
      if (this.pongTimer) {
        clearTimeout(this.pongTimer);
        this.pongTimer = null;
      }
      return;
    }

    if (parsed.type === "ws.connected") {
      const wasReconnect = this.pendingReconnectResync;
      this.pendingReconnectResync = false;
      this.hasConnectedOnce = true;
      this.lastConnectedAt = Date.now();
      this.setStatus("connected");

      const resyncRequired = Boolean(parsed.payload?.resync_required);
      if (resyncRequired || wasReconnect) {
        const reason = resyncRequired ? "resync_required" : "reconnected";
        this.reconnectListeners.forEach((listener) => {
          try {
            listener(reason);
          } catch {
            /* isolate listener errors */
          }
        });
      }
      return;
    }

    if (parsed.type === "ws.error") {
      return;
    }

    const event = parsed as AnyRealtimeEvent;
    if (!event.event_id) return;

    if (this.seenSet.has(event.event_id)) {
      return;
    }
    this.rememberEventId(event.event_id);
    this.lastEventId = event.event_id;

    // Monotonic timestamp guard per entity to drop out-of-order stale updates
    if (event.entity_type && event.entity_id && event.timestamp) {
      const entityKey = `${event.entity_type}:${event.entity_id}`;
      const ts = Date.parse(event.timestamp);
      if (!Number.isNaN(ts)) {
        const prev = this.entityTimestamps.get(entityKey);
        if (prev !== undefined && ts < prev) {
          return;
        }
        this.entityTimestamps.set(entityKey, ts);
      }
    }

    this.dispatch(event);
  }

  private dispatch(event: AnyRealtimeEvent): void {
    const exact = this.eventListeners.get(event.type);
    if (exact) {
      exact.forEach((listener) => {
        try {
          listener(event);
        } catch {
          /* isolate listener errors */
        }
      });
    }
    const wildcard = this.eventListeners.get("*");
    if (wildcard) {
      wildcard.forEach((listener) => {
        try {
          listener(event);
        } catch {
          /* isolate listener errors */
        }
      });
    }
  }

  private rememberEventId(id: string): void {
    this.seenSet.add(id);
    this.seenOrder.push(id);
    if (this.seenOrder.length > MAX_SEEN_IDS) {
      const evicted = this.seenOrder.shift();
      if (evicted) this.seenSet.delete(evicted);
    }
  }

  private startHeartbeat(ws: WebSocket): void {
    this.clearConnectionTimers();
    this.heartbeatTimer = setInterval(() => {
      if (this.socket !== ws || ws.readyState !== WebSocket.OPEN) return;
      try {
        ws.send(JSON.stringify({ type: "ping", ts: new Date().toISOString() }));
      } catch {
        return;
      }
      if (this.pongTimer) clearTimeout(this.pongTimer);
      this.pongTimer = setTimeout(() => {
        if (this.socket === ws) {
          try {
            ws.close(4408, "Heartbeat timeout");
          } catch {
            /* ignore */
          }
        }
      }, PONG_TIMEOUT_MS);
    }, HEARTBEAT_INTERVAL_MS);
  }

  private scheduleReconnect(): void {
    if (this.manualDisconnect || this.refCount <= 0) {
      this.setStatus("disconnected");
      return;
    }
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      this.setStatus("disconnected");
      return;
    }
    this.setStatus(this.hasConnectedOnce ? "reconnecting" : "disconnected");
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    const base = Math.min(BASE_BACKOFF_MS * Math.pow(2, this.attempt), MAX_BACKOFF_MS);
    const jitter = Math.floor(Math.random() * 500);
    this.attempt = Math.min(this.attempt + 1, 10);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.connect();
    }, base + jitter);
  }

  private clearConnectionTimers(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
    if (this.pongTimer) {
      clearTimeout(this.pongTimer);
      this.pongTimer = null;
    }
    if (this.stableTimer) {
      clearTimeout(this.stableTimer);
      this.stableTimer = null;
    }
  }

  private teardown(manual: boolean): void {
    this.manualDisconnect = manual;
    this.connecting = false;
    this.clearConnectionTimers();
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.unbindBrowserListeners();
    if (this.socket) {
      const ws = this.socket;
      this.socket = null;
      try {
        ws.close(1000, manual ? "Logged out" : "Client unmounted");
      } catch {
        /* ignore */
      }
    }
    this.setStatus("disconnected");
  }

  private readonly handleOnline = () => {
    if (this.manualDisconnect || this.refCount <= 0) return;
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      this.attempt = 0;
      if (this.reconnectTimer) {
        clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
      }
      void this.connect();
    }
  };

  private readonly handleOffline = () => {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.setStatus("disconnected");
  };

  private readonly handleVisibility = () => {
    if (typeof document === "undefined" || document.visibilityState !== "visible") return;
    if (this.manualDisconnect || this.refCount <= 0) return;
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      this.attempt = 0;
      if (this.reconnectTimer) {
        clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
      }
      void this.connect();
    } else {
      // Probe liveness immediately after laptop wake / background tab resume
      try {
        this.socket.send(JSON.stringify({ type: "ping", ts: new Date().toISOString() }));
      } catch {
        /* handled by onclose */
      }
    }
  };

  private bindBrowserListeners(): void {
    if (this.browserListenersBound || typeof window === "undefined") return;
    this.browserListenersBound = true;
    window.addEventListener("online", this.handleOnline);
    window.addEventListener("offline", this.handleOffline);
    document.addEventListener("visibilitychange", this.handleVisibility);
  }

  private unbindBrowserListeners(): void {
    if (!this.browserListenersBound || typeof window === "undefined") return;
    this.browserListenersBound = false;
    window.removeEventListener("online", this.handleOnline);
    window.removeEventListener("offline", this.handleOffline);
    document.removeEventListener("visibilitychange", this.handleVisibility);
  }
}

let singletonClient: RealtimeClient | null = null;

export function getRealtimeClient(): RealtimeClient {
  if (!singletonClient) {
    singletonClient = new RealtimeClient();
  }
  return singletonClient;
}
