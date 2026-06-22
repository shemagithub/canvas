import { useRef, useState } from "react";
import { FilmStrip, SpinnerGap } from "@phosphor-icons/react";
import { toast } from "sonner";
import { fileImageSrcFromStored } from "@/lib/api";
import { uploadVideoErrorMessage, uploadVideoFile, validateVideoFile } from "@/lib/uploadVideo";

function isExternalVideoUrl(value) {
  const v = String(value || "").trim();
  return /^https?:\/\//i.test(v);
}

function isEmbeddableUrl(value) {
  return /youtube\.com|youtu\.be|vimeo\.com/i.test(String(value || ""));
}

/**
 * Destination video field — upload (max 60 MB) or paste YouTube/Vimeo/direct MP4 link.
 */
export default function VideoUploadField({
  value = "",
  onChange,
  uploadFolder = "destinations/videos",
  label = "Promo video",
  hint = "MP4, WebM, or MOV — max 60 MB. Or paste a YouTube, Vimeo, or direct video URL.",
  testId,
  uploadLabel = "Upload video",
  placeholder = "https://youtube.com/… or /api/files/…",
  showLabel = true,
  bordered = true,
}) {
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);

  const handleFile = async (file) => {
    if (!file) return;
    const validation = validateVideoFile(file);
    if (validation) {
      toast.error(validation);
      return;
    }
    setUploading(true);
    try {
      const stored = await uploadVideoFile(file, uploadFolder);
      if (!stored) {
        toast.error("Upload did not return a file URL");
        return;
      }
      onChange(stored);
      toast.success("Video uploaded");
    } catch (err) {
      toast.error(uploadVideoErrorMessage(err));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const previewSrc = isExternalVideoUrl(value)
    ? value
    : value
      ? fileImageSrcFromStored(value)
      : "";

  const wrapperClass = bordered
    ? "space-y-3 rounded-sm border border-dashed border-neutral-300 bg-neutral-50/80 p-3 sm:p-4"
    : "space-y-3";

  return (
    <div className={wrapperClass} data-testid={testId}>
      {showLabel && label ? (
        <label className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.2em] text-neutral-500">
          {label}
        </label>
      ) : null}

      <div className="flex min-h-[44px] flex-wrap items-center gap-2">
        <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-xs font-semibold uppercase tracking-wider text-neutral-800 shadow-sm transition hover:bg-neutral-50 sm:min-h-0">
          {uploading ? (
            <SpinnerGap size={16} className="animate-spin text-[#E60000]" />
          ) : (
            <FilmStrip size={16} className="text-neutral-600" />
          )}
          <span>{uploading ? "Uploading…" : uploadLabel}</span>
          <input
            ref={fileRef}
            type="file"
            accept="video/mp4,video/webm,video/quicktime,video/x-m4v,.mp4,.webm,.mov,.m4v"
            className="sr-only"
            disabled={uploading}
            data-testid={testId ? `${testId}-file` : undefined}
            onChange={(e) => handleFile(e.target.files?.[0])}
          />
        </label>
        {value ? (
          <button
            type="button"
            className="min-h-[44px] rounded-sm border border-neutral-300 bg-white px-3 py-2 text-xs font-semibold uppercase tracking-wider text-neutral-700 hover:bg-neutral-100 sm:min-h-0"
            onClick={() => onChange("")}
            data-testid={testId ? `${testId}-clear` : undefined}
          >
            Remove
          </button>
        ) : null}
      </div>

      <div className="flex min-h-[160px] flex-col gap-2 sm:flex-row sm:items-stretch">
        <div className="relative flex h-40 w-full max-w-[280px] shrink-0 items-center justify-center overflow-hidden rounded-sm border border-neutral-200 bg-black">
          {value && previewSrc && !isEmbeddableUrl(value) ? (
            <video
              src={previewSrc}
              className="h-full w-full object-contain"
              controls
              preload="metadata"
            />
          ) : value && isEmbeddableUrl(value) ? (
            <div className="px-3 text-center text-[10px] font-semibold uppercase tracking-wider text-white/80">
              External embed link
            </div>
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 bg-neutral-100/90 text-neutral-400">
              <FilmStrip size={28} weight="duotone" className="opacity-60" />
              <span className="px-2 text-center text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
                Preview
              </span>
            </div>
          )}
        </div>
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="min-h-[44px] min-w-0 flex-1 self-stretch rounded-sm border border-neutral-300 bg-white px-3 py-2 font-mono text-[11px] text-neutral-700 focus:border-[#E60000] focus:outline-none sm:min-h-0"
          data-testid={testId ? `${testId}-url` : undefined}
        />
      </div>

      {hint ? <p className="text-[11px] leading-relaxed text-neutral-500">{hint}</p> : null}
    </div>
  );
}
