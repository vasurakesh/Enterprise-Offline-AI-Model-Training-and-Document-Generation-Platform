import { ApiError, api, send } from "./client";

const CHUNK = 8 * 1024 * 1024;
const ATTEMPTS = 5;

interface Upload {
  id: string;
  received: number;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Uploads in chunks. A dropped connection resumes from the last byte the server confirmed. */
export async function uploadFile(file: File, onProgress: (sent: number) => void, signal?: AbortSignal, endpoint = "/uploads/") {
  const upload = await api.post<Upload>(endpoint, { filename: file.name, size: file.size });
  let offset = 0;
  let failures = 0;
  while (offset < file.size) {
    try {
      const response = await send("PUT", `${endpoint}${upload.id}/chunk/`, {
        body: file.slice(offset, offset + CHUNK),
        headers: { "Content-Type": "application/octet-stream", "Upload-Offset": String(offset) },
        signal,
      });
      offset = ((await response.json()) as Upload).received;
      failures = 0;
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.status === 409) {
        // The server already has more than we thought: a lost answer, not lost data.
        offset = (error.body as Upload).received;
      } else if (error.status === 0 || error.status >= 500) {
        if (++failures >= ATTEMPTS) throw error;
        await wait(1000 * 2 ** (failures - 1));
      } else throw error;
    }
    onProgress(offset);
  }
  return upload.id;
}
