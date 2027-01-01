// Talking to the server of table/api.md.

export class ApiError extends Error {
  /** status 0 means the server could not be reached. */
  constructor(status, detail) {
    super(detail || `status ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

function detailOf(data) {
  if (!data || data.detail == null) return null;
  const d = data.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {
    return d.map((item) => (item && typeof item === "object" ? item.msg || JSON.stringify(item) : String(item))).join("; ");
  }
  return typeof d === "object" ? JSON.stringify(d) : String(d);
}

async function call(method, path, body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, null);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new ApiError(response.status, detailOf(data));
  if (data === null) throw new ApiError(response.status, "the answer was not JSON");
  return data;
}

const q = (session) => `session=${encodeURIComponent(session)}`;

export const api = {
  start: (name) => call("POST", "/api/session", { name }),
  act: (session, action, amount) => call("POST", "/api/action",
    amount == null ? { session, action } : { session, action, amount }),
  next: (session) => call("POST", "/api/next", { session }),
  state: (session) => call("GET", `/api/state?${q(session)}`),
  hands: (session) => call("GET", `/api/hands?${q(session)}`),
  hand: (session, number) => call("GET", `/api/hands/${encodeURIComponent(number)}?${q(session)}`),
};
