import api, { formatApiErrorDetail } from "@/lib/api";

/** Upload a file to `/api/uploads` and return a stored path/URL for CMS fields. */
export async function uploadImageFile(file, folder = "misc") {
  const fd = new FormData();
  fd.append("file", file);
  const encodedFolder = encodeURIComponent(folder || "misc");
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

export function uploadImageErrorMessage(err) {
  return formatApiErrorDetail(err?.response?.data?.detail) || "Upload failed";
}
