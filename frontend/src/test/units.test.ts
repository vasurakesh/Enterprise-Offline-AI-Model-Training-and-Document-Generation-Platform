import { QueryClient } from "@tanstack/react-query";
import { expect, test, vi } from "vitest";
import { readLines } from "../api/generate";
import { uploadFile } from "../api/upload";
import { bytes } from "../format";
import { applyEvent } from "../live";
import { suggestName, topLevel } from "../pages/Import";

test("reads JSON lines split at any byte, even inside a character", async () => {
  const raw = new TextEncoder().encode('{"type":"token","text":"नमस्ते"}\n{"type":"error","detail":"x"}\n');
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of raw) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  const events = [];
  for await (const event of readLines(stream)) events.push(event);
  expect(events).toEqual([
    { type: "token", text: "नमस्ते" },
    { type: "error", detail: "x" },
  ]);
});

test("an upload resumes from the offset the server reports", async () => {
  const file = new File([new Uint8Array(9 * 1024 * 1024)], "a.gguf");
  const chunk = 8 * 1024 * 1024;
  const offsets: string[] = [];
  const replies = [
    new Response(JSON.stringify({ id: "u", received: chunk }), { status: 409 }), // the first answer was lost
    new Response(JSON.stringify({ id: "u", received: file.size })),
  ];
  vi.stubGlobal("fetch", async (_: string, init: RequestInit) => {
    if (init.method === "POST") return new Response(JSON.stringify({ id: "u", received: 0 }));
    offsets.push(new Headers(init.headers).get("Upload-Offset")!);
    return replies.shift()!;
  });
  expect(await uploadFile(file, () => undefined)).toBe("u");
  expect(offsets).toEqual(["0", String(chunk)]);
});

test("live job events update the list in place", () => {
  const client = new QueryClient();
  const job = { id: 1, status: "running", progress: 5 };
  client.setQueryData(["jobs"], [job]);
  applyEvent(client, { type: "model_job", data: { ...job, progress: 50 } as never });
  applyEvent(client, { type: "model_job", data: { ...job, id: 2 } as never });
  expect(client.getQueryData<{ id: number; progress: number }[]>(["jobs"])!.map((j) => [j.id, j.progress])).toEqual([
    [2, 5],
    [1, 50],
  ]);
});

test("folder imports use only top-level files and a valid name", () => {
  const make = (path: string) => {
    const file = new File(["x"], path.split("/").pop()!);
    Object.defineProperty(file, "webkitRelativePath", { value: path });
    return file;
  };
  const files = topLevel([make("My Model (1)/config.json"), make("My Model (1)/onnx/model.onnx"), make("My Model (1)/.git")]);
  expect(files.map((file) => file.name)).toEqual(["config.json"]);
  expect(suggestName(files[0]!)).toBe("My-Model-1-");
  expect(bytes(1536)).toBe("1.5 KB");
});
