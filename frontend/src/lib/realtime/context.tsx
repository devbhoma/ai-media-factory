"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import {
  getRealtimeClient,
  type ConnectionSnapshot,
  type RealtimeClient,
} from "@/lib/realtime/client";

type RealtimeStatusValue = ConnectionSnapshot & {
  reconnectNow: () => void;
};

const RealtimeClientContext = createContext<RealtimeClient | null>(null);
const RealtimeStatusContext = createContext<RealtimeStatusValue>({
  status: "idle",
  lastConnectedAt: null,
  reconnectNow: () => {},
});

export function WebSocketProvider({ children }: { children: React.ReactNode }) {
  const client = useMemo(() => getRealtimeClient(), []);
  const [snapshot, setSnapshot] = useState<ConnectionSnapshot>(() => client.getSnapshot());

  useEffect(() => {
    setSnapshot(client.getSnapshot());
    const unsubStatus = client.onStatus(setSnapshot);
    client.acquire();
    return () => {
      unsubStatus();
      client.release();
    };
  }, [client]);

  const statusValue = useMemo<RealtimeStatusValue>(
    () => ({
      status: snapshot.status,
      lastConnectedAt: snapshot.lastConnectedAt,
      reconnectNow: () => client.reconnectNow(),
    }),
    [client, snapshot.lastConnectedAt, snapshot.status],
  );

  return (
    <RealtimeClientContext.Provider value={client}>
      <RealtimeStatusContext.Provider value={statusValue}>
        {children}
      </RealtimeStatusContext.Provider>
    </RealtimeClientContext.Provider>
  );
}

export function useRealtimeClient(): RealtimeClient {
  const client = useContext(RealtimeClientContext);
  return client ?? getRealtimeClient();
}

export function useConnectionStatus(): RealtimeStatusValue {
  return useContext(RealtimeStatusContext);
}
