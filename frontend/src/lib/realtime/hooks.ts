"use client";

import { useEffect, useRef } from "react";
import type { AutomationRun, Episode, PublishStatus, ScriptDraftRun, Snapshot, StoryRun } from "@/lib/api";
import { useRealtimeClient } from "@/lib/realtime/context";
import type {
  PublishTerminalPayload,
  RealtimeEnvelope,
  RealtimeEventType,
  RenderProgressPayload,
  ScriptDraftCompletedPayload,
  ScriptStatusChangedPayload,
  StoryChangedPayload,
} from "@/lib/realtime/types";

export function useRealtimeEvent<K extends RealtimeEventType>(
  types: K | readonly K[],
  handler: (event: RealtimeEnvelope<K>) => void,
): void {
  const client = useRealtimeClient();
  const handlerRef = useRef(handler);
  handlerRef.current = handler;

  const key = Array.isArray(types) ? types.join(",") : String(types);

  useEffect(() => {
    const list = (key ? key.split(",") : []) as K[];
    const unsubs = list.map((type) =>
      client.onEvent(type, (event) => {
        handlerRef.current(event);
      }),
    );
    return () => {
      unsubs.forEach((unsub) => unsub());
    };
  }, [client, key]);
}

export function useRealtimeReconnect(onResync: () => void): void {
  const client = useRealtimeClient();
  const resyncRef = useRef(onResync);
  resyncRef.current = onResync;

  useEffect(() => {
    return client.onReconnect(() => {
      resyncRef.current();
    });
  }, [client]);
}

export function useResearchUpdates(options: {
  onSnapshot?: (snapshot: Snapshot, type: "research.started" | "research.completed" | "research.failed") => void;
  onResync?: () => void;
}): void {
  const { onSnapshot, onResync } = options;
  useRealtimeEvent(
    ["research.started", "research.completed", "research.failed"] as const,
    (event) => {
      onSnapshot?.(event.payload, event.type);
    },
  );
  useRealtimeReconnect(() => {
    onResync?.();
  });
}

export function useScriptDraftUpdates(options: {
  onRun?: (run: ScriptDraftRun) => void;
  onCompleted?: (payload: ScriptDraftCompletedPayload) => void;
  onScriptStatus?: (payload: ScriptStatusChangedPayload) => void;
  onResync?: () => void;
}): void {
  const { onRun, onCompleted, onScriptStatus, onResync } = options;

  useRealtimeEvent(["script_draft.queued", "script_draft.progress", "script_draft.failed"] as const, (event) => {
    onRun?.(event.payload);
  });

  useRealtimeEvent("script_draft.completed", (event) => {
    onRun?.(event.payload.run);
    onCompleted?.(event.payload);
  });

  useRealtimeEvent("script.status_changed", (event) => {
    onScriptStatus?.(event.payload);
  });

  useRealtimeReconnect(() => {
    onResync?.();
  });
}

export function useEpisodeUpdates(options: {
  episodeId?: string;
  onProgress?: (payload: RenderProgressPayload) => void;
  onEpisode?: (episode: Episode, type: "render.queued" | "render.completed" | "render.failed" | "episode.state_changed") => void;
  onResync?: () => void;
}): void {
  const { episodeId, onProgress, onEpisode, onResync } = options;

  useRealtimeEvent("render.progress", (event) => {
    if (episodeId && event.payload.episode_id !== episodeId) return;
    onProgress?.(event.payload);
  });

  useRealtimeEvent(
    ["render.queued", "render.completed", "render.failed", "episode.state_changed"] as const,
    (event) => {
      if (episodeId && event.payload.id !== episodeId) return;
      onEpisode?.(event.payload, event.type);
    },
  );

  useRealtimeReconnect(() => {
    onResync?.();
  });
}

export function usePublishUpdates(options: {
  episodeId?: string;
  onStatus?: (status: PublishStatus) => void;
  onCompleted?: (payload: PublishTerminalPayload) => void;
  onFailed?: (payload: PublishTerminalPayload) => void;
  onResync?: () => void;
}): void {
  const { episodeId, onStatus, onCompleted, onFailed, onResync } = options;

  useRealtimeEvent(["publish.started", "publish.progress"] as const, (event) => {
    if (episodeId && event.payload.episode_id !== episodeId) return;
    onStatus?.(event.payload);
  });

  useRealtimeEvent("publish.completed", (event) => {
    if (episodeId && event.payload.status.episode_id !== episodeId) return;
    onStatus?.(event.payload.status);
    onCompleted?.(event.payload);
  });

  useRealtimeEvent("publish.failed", (event) => {
    if (episodeId && event.payload.status.episode_id !== episodeId) return;
    onStatus?.(event.payload.status);
    onFailed?.(event.payload);
  });

  useRealtimeReconnect(() => {
    onResync?.();
  });
}

/** Story generation runs and story edits; refreshes on reconnect so nothing is missed while offline. */
export function useStoryUpdates(options: {
  topicId?: string;
  onRun?: (run: StoryRun) => void;
  onStory?: (payload: StoryChangedPayload) => void;
  onResync?: () => void;
}): void {
  const { topicId, onRun, onStory, onResync } = options;

  useRealtimeEvent(
    ["story_run.queued", "story_run.progress", "story_run.completed", "story_run.failed"] as const,
    (event) => {
      if (topicId && event.payload.topic_id !== topicId) return;
      onRun?.(event.payload);
    },
  );

  useRealtimeEvent("story.changed", (event) => {
    if (topicId && event.payload.story.topic_id !== topicId) return;
    onStory?.(event.payload);
  });

  useRealtimeReconnect(() => {
    onResync?.();
  });
}

export function useAutomationUpdates(options: { onRun?: (run: AutomationRun) => void; onResync?: () => void }): void {
  const { onRun, onResync } = options;
  useRealtimeEvent(["automation.started", "automation.completed", "automation.failed"] as const, (event) => {
    onRun?.(event.payload);
  });
  useRealtimeReconnect(() => {
    onResync?.();
  });
}
