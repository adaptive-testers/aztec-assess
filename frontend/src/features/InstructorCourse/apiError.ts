import axios from "axios";

interface FormatApiErrorOptions {
  hideDetailOnStatuses?: number[];
}

function formatRetryAfter(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  if (seconds < 60) return `${Math.ceil(seconds)}s`;
  const mins = Math.ceil(seconds / 60);
  return `${mins}m`;
}

export function formatApiError(
  err: unknown,
  fallback: string,
  options?: FormatApiErrorOptions,
): string {
  if (!(err instanceof axios.AxiosError)) return fallback;
  if (err.response?.status === 404) {
    const data = err.response?.data;
    if (data && typeof data === "object" && !Array.isArray(data)) {
      const payload = data as Record<string, unknown>;
      if (typeof payload.detail === "string" && payload.detail.trim()) return payload.detail;
    }
    return "Requested resource was not found.";
  }
  if (options?.hideDetailOnStatuses?.includes(err.response?.status ?? -1)) {
    return fallback;
  }
  const data = err.response?.data;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const payload = data as Record<string, unknown>;
    if (err.response?.status === 429) {
      const detail =
        typeof payload.detail === "string"
          ? payload.detail
          : "AI request limit reached.";
      const retryRaw = payload.retry_after;
      if (typeof retryRaw === "number") {
        const retryText = formatRetryAfter(retryRaw);
        if (retryText) return `${detail} Try again in ${retryText}.`;
      }
      return detail;
    }
    if (typeof payload.detail === "string") return payload.detail;
    const parts: string[] = [];
    for (const [key, value] of Object.entries(payload)) {
      if (key === "detail") continue;
      if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
        parts.push(`${key}: ${(value as string[]).join(" ")}`);
      } else if (typeof value === "string") {
        parts.push(`${key}: ${value}`);
      }
    }
    if (parts.length > 0) return parts.join("; ");
  }
  return (err.response?.data as { message?: string })?.message ?? err.message ?? fallback;
}
