import axios from "axios";

export function formatApiError(err: unknown, fallback: string): string {
  if (!(err instanceof axios.AxiosError)) return fallback;
  if (err.response?.status === 404) return "Course not found.";
  const data = err.response?.data;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const payload = data as Record<string, unknown>;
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
