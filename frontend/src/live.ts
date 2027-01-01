import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { StyleProfile } from "./api/styles";
import type { DocumentDetail, DocumentRow, DocumentStatus, IndexStatus, ModelJob, Page, SystemData, SystemSample } from "./api/types";

interface DocumentProgress {
  id: number;
  version: number;
  status: DocumentStatus;
  step: string;
  progress: number;
}

interface IndexProgress {
  id: number;
  status: IndexStatus;
  passages: number;
}

type StyleProgress = Pick<StyleProfile, "id" | "analysis" | "analysis_progress">;

type LiveEvent =
  | { type: "style_profile"; data: StyleProgress }
  | { type: "document_index"; data: IndexProgress }
  | { type: "document"; data: DocumentProgress }
  | { type: "system_sample"; data: SystemSample }
  | { type: "model_job"; data: ModelJob }
  | { type: "models_changed" };

let refresh: ReturnType<typeof setTimeout> | undefined;

function applyDocument(client: QueryClient, { id, version, ...change }: DocumentProgress) {
  const update = <T extends DocumentRow>(row: T): T =>
    row.id === id && row.latest?.number === version ? { ...row, latest: { ...row.latest, ...change } } : row;
  client.setQueriesData<Page<DocumentRow>>({ queryKey: ["documents"] }, (old) => old && { ...old, results: old.results.map(update) });
  client.setQueryData<DocumentRow>(["document", id], (old) => old && update(old));
  if (change.status !== "ready" && change.status !== "failed") return;
  reloadLists(client);
}

/** Many documents can finish together, so the lists are loaded again at most once a second. */
function reloadLists(client: QueryClient) {
  refresh ??= setTimeout(() => {
    refresh = undefined;
    for (const key of ["documents", "document", "document-versions", "knowledge-bases", "search-index", "connections"])
      void client.invalidateQueries({ queryKey: [key] });
  }, 1000);
}

function applyIndex(client: QueryClient, { id, status, passages }: IndexProgress) {
  client.setQueryData<DocumentDetail>(["document", id], (old) => old && { ...old, search_index: { error: "", is_partial: false, ...old.search_index, status, passages } });
  if (status === "ready" || status === "failed") reloadLists(client);
}

function applyStyle(client: QueryClient, data: StyleProgress) {
  client.setQueryData<StyleProfile[]>(["styles"], (old) => old?.map((row) => (row.id === data.id ? { ...row, ...data } : row)));
  client.setQueryData<StyleProfile>(["styles", data.id], (old) => old && { ...old, ...data });
  if (data.analysis === "idle" || data.analysis === "failed") void client.invalidateQueries({ queryKey: ["styles"] });
}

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
  } else if (event.type === "document") {
    applyDocument(client, event.data);
  } else if (event.type === "style_profile") {
    applyStyle(client, event.data);
  } else if (event.type === "document_index") {
    applyIndex(client, event.data);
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
