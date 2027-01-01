/** A small wrapper around fetch: same-origin cookies, the CSRF header, and readable errors. */

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public fields: Record<string, string[]> = {},
    public body: unknown = null,
  ) {
    super(message);
  }
}

function cookie(name: string): string {
  const found = document.cookie.split("; ").find((part) => part.startsWith(`${name}=`));
  return found ? decodeURIComponent(found.slice(name.length + 1)) : "";
}

export async function toError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Not JSON, for example an error page from Nginx.
  }
  const fields: Record<string, string[]> = {};
  let message = "";
  if (body && typeof body === "object") {
    for (const [key, value] of Object.entries(body)) {
      const texts = (Array.isArray(value) ? value : [value]).filter((item) => typeof item === "string");
      if (key === "detail" || key === "non_field_errors") message = texts.join(" ");
      else if (texts.length) fields[key] = texts;
    }
  }
  message ||= Object.values(fields).flat().join(" ");
  message ||=
    response.status >= 500 ? "The server is not responding properly. Try again in a moment." : `Request failed (${response.status}).`;
  return new ApiError(message, response.status, fields, body);
}

export async function send(method: string, path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (method !== "GET") headers.set("X-CSRFToken", cookie("csrftoken"));
  let response: Response;
  try {
    response = await fetch(BASE + path, { ...init, method, headers, credentials: "same-origin" });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("The server can't be reached.", 0);
  }
  if (!response.ok) throw await toError(response);
  return response;
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(
    method,
    path,
    body === undefined ? {} : { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } },
  );
  const text = await response.text(); // empty for 202 and 204
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  get: <T>(path: string) => json<T>("GET", path),
  post: <T>(path: string, body?: unknown) => json<T>("POST", path, body),
  patch: <T>(path: string, body: unknown) => json<T>("PATCH", path, body),
  delete: <T>(path: string) => json<T>("DELETE", path),
};
