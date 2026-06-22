import api, { formatApiErrorDetail } from "@/lib/api";

export const MAX_VIDEO_BYTES = 60 * 1024 * 1024;

export function validateVideoFile(file) {
  if (!file) return "No file selected";
  if (file.size > MAX_VIDEO_BYTES) {
    return "Video must be 60 MB or smaller";
  }
  const ct = (file.type || "").toLowerCase();
  const name = (file.name || "").toLowerCase();
  const allowed =
    ct.startsWith("video/") ||
    /\.(mp4|webm|mov|m4v|avi)$/i.test(name);
  if (!allowed) {
    return "Use MP4, WebM, MOV, or M4V video";
  }
  return null;
}

/** Upload a video to `/api/uploads` (max 60 MB) and return stored path/URL. */
export async function uploadVideoFile(file, folder = "destinations/videos") {
  const err = validateVideoFile(file);
  if (err) throw new Error(err);

  const fd = new FormData();
  fd.append("file", file);
  const encodedFolder = encodeURIComponent(folder || "destinations/videos");
  const { data } = await api.post(`/uploads?folder=${encodedFolder}`, fd, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return (
    data.url ||
    (data.path ? `/api/files/${String(data.path).replace(/^\//, "")}` : "") ||
    data.path ||
    data.storage_path ||
    ""
  );
}

export function uploadVideoErrorMessage(err) {
  return formatApiErrorDetail(err?.response?.data?.detail) || err?.message || "Upload failed";
}
