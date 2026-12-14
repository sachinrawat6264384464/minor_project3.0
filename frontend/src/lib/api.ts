export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function getAuthHeaders(extraHeaders: Record<string, string> = {}): Record<string, string> {
  const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
  const headers: Record<string, string> = {
    "ngrok-skip-browser-warning": "true",
    ...extraHeaders,
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

async function parseErrorResponse(response: Response): Promise<never> {
  const errorData = await response.json().catch(() => ({}));
  let errMsg = `API Request failed with status ${response.status}`;
  if (typeof errorData.detail === "string") {
    errMsg = errorData.detail;
  } else if (Array.isArray(errorData.detail)) {
    errMsg = errorData.detail.map((e: any) => e.msg || e.message || JSON.stringify(e)).join(", ");
  } else if (errorData.message) {
    errMsg = errorData.message;
  }
  throw new ApiError(errMsg, response.status);
}

export async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = getAuthHeaders({
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  });

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    return parseErrorResponse(response);
  }

  return response.json();
}

export async function apiUpload<T>(
  endpoint: string,
  formData: FormData
): Promise<T> {
  const headers = getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    method: "POST",
    headers,
    body: formData,
  });

  if (!response.ok) {
    return parseErrorResponse(response);
  }

  return response.json();
}
