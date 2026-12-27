const JSON_HEADERS = { "Content-Type": "application/json" };

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request(method, path, body, options = {}) {
  const init = { method, headers: {}, ...options };
  if (body !== undefined) {
    init.headers = { ...JSON_HEADERS, ...(init.headers || {}) };
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch (err) {
    throw new ApiError("无法连接服务，请确认启动窗口仍在运行。", 0);
  }
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError(`服务器返回了无法解析的响应（HTTP ${response.status}）`, response.status);
  }
  if (!payload || payload.ok !== true) {
    throw new ApiError(payload?.error?.message || `请求失败（HTTP ${response.status}）`, response.status);
  }
  return payload.data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body = {}) => request("POST", path, body),
  put: (path, body = {}) => request("PUT", path, body),
  delete: (path) => request("DELETE", path),
  async upload(path, file, fields = {}) {
    const form = new FormData();
    form.append("file", file);
    for (const [key, value] of Object.entries(fields)) {
      form.append(key, String(value));
    }
    let response;
    try {
      response = await fetch(path, { method: "POST", body: form });
    } catch {
      throw new ApiError("无法连接服务，请确认启动窗口仍在运行。", 0);
    }
    let payload = null;
    try {
      payload = await response.json();
    } catch {
      throw new ApiError(`服务器返回了无法解析的响应（HTTP ${response.status}）`, response.status);
    }
    if (!payload || payload.ok !== true) {
      throw new ApiError(payload?.error?.message || `上传失败（HTTP ${response.status}）`, response.status);
    }
    return payload.data;
  },
};
