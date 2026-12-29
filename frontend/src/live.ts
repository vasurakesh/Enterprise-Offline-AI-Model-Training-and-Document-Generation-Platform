import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ModelJob, SystemData, SystemSample } from "./api/types";

type LiveEvent =
  | { type: "system_sample"; data: SystemSample }
  | { type: "model_job"; data: ModelJob }
  | { type: "models_changed" };

export function applyEvent(client: QueryClient, event: LiveEvent) {
  if (event.type === "system_sample") {
    client.setQueriesData<SystemData>({ queryKey: ["system"] }, (old) => old && { ...old, latest: event.data });
  } else if (event.type === "model_job") {
    const job = event.data;
    client.setQueryData<ModelJob[]>(["jobs"], (old) => {
      if (!old) return old;
      return old.some((item) => item.id === job.id)
        ? old.map((item) => (item.id === job.id ? job : item))
        : [job, ...old];
    });
    if (job.status === "succeeded") void client.invalidateQueries({ queryKey: ["models"] });
  } else {
    void client.invalidateQueries({ queryKey: ["models"] });
  }
}

/** Keeps one socket open while someone is signed in, and reconnects with growing delays. */
export function useLiveEvents() {
  const client = useQueryClient();
  useEffect(() => {
    let socket: WebSocket;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    let stopped = false;
    const connect = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}/ws/events/`);
      socket.onopen = () => {
        failures = 0;
      };
      socket.onmessage = (message) => applyEvent(client, JSON.parse(message.data as string) as LiveEvent);
      socket.onclose = (event) => {
        if (stopped) return;
        // 4403: an administrator changed this account, so load the new permissions.
        if (event.code === 4403) void client.invalidateQueries({ queryKey: ["me"] });
        timer = setTimeout(connect, Math.min(30000, 1000 * 2 ** failures++));
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket.close();
    };
  }, [client]);
}
