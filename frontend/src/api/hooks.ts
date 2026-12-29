import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { api } from "./client";
import type { Capability, Me, Model, ModelDetail, ModelJob } from "./types";

export const useMe = () =>
  useQuery({ queryKey: ["me"], queryFn: () => api.get<Me>("/auth/me/"), staleTime: Infinity, retry: false });

export function useCan() {
  const { data } = useMe();
  return (capability: Capability) => data?.capabilities.includes(capability) ?? false;
}

export const useModels = () =>
  useQuery({ queryKey: ["models"], queryFn: () => api.get<Model[]>("/models/") });

export const useModel = (id: number | null) =>
  useQuery({
    queryKey: ["models", id],
    queryFn: () => api.get<ModelDetail>(`/models/${id}/`),
    enabled: id !== null,
  });

export const useJobs = (enabled: boolean) =>
  useQuery({
    queryKey: ["jobs"],
    queryFn: async () => (await api.get<{ results: ModelJob[] }>("/model-jobs/")).results,
    enabled,
    // The socket delivers progress. Polling covers a socket that is down.
    refetchInterval: (query) =>
      query.state.data?.some((job) => job.status === "queued" || job.status === "running") ? 5000 : false,
  });

/** Runs a change, reports the result, and refreshes the lists it affects. */
export function useAction<T, V = void>(
  run: (value: V) => Promise<T>,
  options: { done?: string; refresh?: string[]; onSuccess?: (result: T) => void } = {},
) {
  const client = useQueryClient();
  const { message } = App.useApp();
  return useMutation({
    mutationFn: run,
    onSuccess: async (result) => {
      await Promise.all((options.refresh ?? []).map((key) => client.invalidateQueries({ queryKey: [key] })));
      if (options.done) message.success(options.done);
      options.onSuccess?.(result);
    },
    onError: (error) => message.error(error.message, 6),
  });
}
