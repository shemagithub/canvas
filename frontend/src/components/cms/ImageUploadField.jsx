import { useRef, useState } from "react";
import { Image as ImageIcon, SpinnerGap } from "@phosphor-icons/react";
import { toast } from "sonner";
import { fileImageSrcFromStored } from "@/lib/api";
import { uploadImageErrorMessage, uploadImageFile } from "@/lib/uploadImage";

/**
 * Image field with file upload + paste URL/path — used across admin CMS and CRUD forms.
 */
export default function ImageUploadField({
  value = "",
  onChange,
  uploadFolder = "misc",
  label,
  hint = "JPEG, PNG, WebP or GIF — max 10 MB. Upload fills the field below; you can also paste an image URL or storage path.",
  testId,
  uploadLabel = "Upload image",
  placeholder = "/api/files/… or paste image URL",
  showLabel = true,
  bordered = true,
}) {
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);

  const handleFile = async (file) => {
    if (!file) return;
    setUploading(true);
    try {
      const stored = await uploadImageFile(file, uploadFolder);
      if (!stored) {
        toast.error("Upload did not return a file URL");
        return;
      }
      onChange(stored);
      toast.success("Image uploaded");
    } catch (err) {
      toast.error(uploadImageErrorMessage(err));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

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
            <ImageIcon size={16} className="text-neutral-600" />
          )}
          <span>{uploading ? "Uploading…" : uploadLabel}</span>
          <input
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp,image/gif"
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
        <div className="relative h-40 w-full max-w-[280px] shrink-0 overflow-hidden rounded-sm border border-neutral-200 bg-white">
          {value ? (
            <img
              src={fileImageSrcFromStored(value)}
              alt=""
              className="h-full w-full object-cover"
              onError={(ev) => {
                ev.currentTarget.style.display = "none";
              }}
            />
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 bg-neutral-100/90 text-neutral-400">
              <ImageIcon size={28} weight="duotone" className="opacity-60" />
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
