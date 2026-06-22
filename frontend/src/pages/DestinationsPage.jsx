import { useEffect, useState } from "react";
import api, { API_BASE, fileImageSrcFromStored, formatAxiosError } from "@/lib/api";
import {
  defaultDestinationsSections,
  parseDestinationsSections,
  serializeDestinationsSections,
} from "@/lib/destinationCmsDefaults";
import { PageHeader } from "@/components/PageHeader";
import ImageUploadField from "@/components/cms/ImageUploadField";
import VideoUploadField from "@/components/cms/VideoUploadField";
import { useConfirm } from "@/contexts/ConfirmDialogContext";
import { uploadImageErrorMessage, uploadImageFile } from "@/lib/uploadImage";
import { toast } from "sonner";

const PAGE_KEY = "destinations";

const emptyDoc = {
  key: PAGE_KEY,
  title: "Visit Rwanda",
  content: "",
  seo_title: "",
  seo_description: "",
  is_published: true,
};

const emptyDestination = {
  title: "",
  slug: "",
  description: "",
  location: "",
  duration: "",
  highlights: "",
  price_amount: 0,
  price_amount_max: "",
  price_currency: "USD",
  price_suffix: "/person",
  cover_image: "",
  video_url: "",
  display_order: 0,
  is_published: true,
};

export default function DestinationsPage() {
  const confirm = useConfirm();
  const [doc, setDoc] = useState(null);
  const [sections, setSections] = useState(defaultDestinationsSections);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingItemId, setSavingItemId] = useState(null);
  const [uploadingHero, setUploadingHero] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const [cmsRes, destRes] = await Promise.all([
          api.get("/cms_pages"),
          api.get("/destinations"),
        ]);
        const rows = Array.isArray(cmsRes.data) ? cmsRes.data : [];
        const found = rows.find((p) => String(p.key || "").toLowerCase() === PAGE_KEY);
        if (!cancelled) {
          if (found) {
            setDoc({
              id: found.id,
              key: found.key || PAGE_KEY,
              title: found.title ?? "",
              content: found.content ?? "",
              seo_title: found.seo_title ?? "",
              seo_description: found.seo_description ?? "",
              is_published: !!found.is_published,
            });
            setSections(parseDestinationsSections(found.content));
          } else {
            setDoc({ ...emptyDoc });
            setSections(defaultDestinationsSections());
          }
          setItems(Array.isArray(destRes.data) ? destRes.data : []);
        }
      } catch (e) {
        if (!cancelled) {
          toast.error(formatAxiosError(e));
          setDoc({ ...emptyDoc });
          setSections(defaultDestinationsSections());
          setItems([]);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const updateDoc = (k, v) => setDoc((d) => ({ ...d, [k]: v }));
  const patchSection = (sectionKey, patch) => {
    setSections((prev) => ({
      ...prev,
      [sectionKey]: { ...prev[sectionKey], ...patch },
    }));
  };

  const save = async () => {
    if (!doc) return;
    setSaving(true);
    try {
      const payload = {
        key: PAGE_KEY,
        title: doc.title,
        content: serializeDestinationsSections(sections),
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success("Destinations page saved");
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDoc({ ...doc, id: data.id });
        toast.success("Destinations page created");
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSaving(false);
    }
  };

  const saveItem = async (item, index) => {
    if (!item.title?.trim()) {
      toast.error("Destination title is required");
      return;
    }
    setSavingItemId(item.id ?? `new-${index}`);
    try {
      const payload = {
        title: item.title.trim(),
        slug: item.slug?.trim() || undefined,
        description: item.description ?? "",
        location: item.location ?? "",
        duration: item.duration ?? "",
        highlights: item.highlights ?? "",
        price_amount: Number(item.price_amount) || 0,
        price_amount_max: (() => {
          const raw = item.price_amount_max;
          if (raw === null || raw === undefined || String(raw).trim() === "") return null;
          const n = Number(raw);
          return Number.isFinite(n) && n > 0 ? n : null;
        })(),
        price_currency: "USD",
        price_suffix: item.price_suffix?.trim() || "/person",
        cover_image: item.cover_image?.trim() || null,
        video_url: item.video_url?.trim() || null,
        display_order: Number(item.display_order) || 0,
        is_published: item.is_published !== false,
      };
      if (item.id) {
        await api.put(`/destinations/${item.id}`, payload);
        toast.success("Destination updated");
      } else {
        const { data } = await api.post("/destinations", payload);
        setItems((prev) => prev.map((c, i) => (i === index ? { ...c, id: data.id, slug: data.slug } : c)));
        toast.success("Destination created");
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSavingItemId(null);
    }
  };

  const deleteItem = async (item, index) => {
    if (!item.id) {
      setItems((prev) => prev.filter((_, i) => i !== index));
      return;
    }
    if (
      !(await confirm({
        title: "Delete destination",
        message: `Delete “${item.title}”? This action cannot be undone.`,
        confirmLabel: "Delete",
      }))
    ) {
      return;
    }
    try {
      await api.delete(`/destinations/${item.id}`);
      setItems((prev) => prev.filter((c) => c.id !== item.id));
      toast.success("Destination deleted");
    } catch (e) {
      toast.error(formatAxiosError(e));
    }
  };

  const updateItem = (index, patch) => {
    setItems((prev) => prev.map((c, i) => (i === index ? { ...c, ...patch } : c)));
  };

  const uploadHeroImage = async (file) => {
    if (!file) return;
    setUploadingHero(true);
    try {
      const path = await uploadImageFile(file, "destinations/hero");
      if (!path) {
        toast.error("Upload did not return a file URL");
        return;
      }
      const images = [...(sections.hero.images || []), path];
      patchSection("hero", { images });
      toast.success("Hero image added");
    } catch (e) {
      toast.error(uploadImageErrorMessage(e));
    } finally {
      setUploadingHero(false);
    }
  };

  const addHeroImageUrl = (url) => {
    const trimmed = String(url || "").trim();
    if (!trimmed) return;
    const images = [...(sections.hero.images || []), trimmed];
    patchSection("hero", { images });
    toast.success("Hero image added");
  };

  const removeHeroImage = (index) => {
    const images = (sections.hero.images || []).filter((_, i) => i !== index);
    patchSection("hero", { images });
  };

  const moveHeroImage = (index, direction) => {
    const images = [...(sections.hero.images || [])];
    const next = index + direction;
    if (next < 0 || next >= images.length) return;
    [images[index], images[next]] = [images[next], images[index]];
    patchSection("hero", { images });
  };

  if (loading || !doc) {
    return <div className="text-xs text-neutral-500 font-mono">Loading...</div>;
  }

  const publicUrl = `${API_BASE}/public/cms-page/${PAGE_KEY}`;

  return (
    <div data-testid="destinations-cms-page">
      <PageHeader
        title="Destinations page"
        description="Manage Rwanda tourism packages shown on the public /destinations page — images, prices, descriptions, and package bookings."
      />
      <p className="-mt-2 mb-4 max-w-3xl text-xs text-neutral-500 font-mono break-all">
        {publicUrl}
      </p>

      <div className="space-y-6 max-w-4xl">
        <SectionCard title="Page & SEO">
          <Field label="Page title" value={doc.title} onChange={(v) => updateDoc("title", v)} />
          <Field label="SEO title" value={doc.seo_title} onChange={(v) => updateDoc("seo_title", v)} />
          <TextArea label="SEO description" value={doc.seo_description} onChange={(v) => updateDoc("seo_description", v)} rows={3} />
          <label className="flex items-center gap-2 cursor-pointer select-none">
            <input type="checkbox" checked={!!doc.is_published} onChange={(e) => updateDoc("is_published", e.target.checked)} />
            <span className="text-sm font-medium text-neutral-800">Published on marketing site</span>
          </label>
        </SectionCard>

        <SectionCard title="Hero">
          <Field label="Eyebrow" value={sections.hero.eyebrow} onChange={(v) => patchSection("hero", { eyebrow: v })} />
          <TwoCol>
            <Field label="Headline line 1" value={sections.hero.titleLine1} onChange={(v) => patchSection("hero", { titleLine1: v })} />
            <Field label="Headline line 2 (accent)" value={sections.hero.titleLine2} onChange={(v) => patchSection("hero", { titleLine2: v })} />
          </TwoCol>
          <TextArea label="Subtitle" value={sections.hero.subtitle} onChange={(v) => patchSection("hero", { subtitle: v })} rows={3} />
          <TwoCol>
            <Field label="Primary button text" value={sections.hero.primaryButtonText} onChange={(v) => patchSection("hero", { primaryButtonText: v })} />
            <Field label="Primary button link" value={sections.hero.primaryButtonLink} onChange={(v) => patchSection("hero", { primaryButtonLink: v })} />
          </TwoCol>
          <TwoCol>
            <Field label="Secondary button text" value={sections.hero.secondaryButtonText} onChange={(v) => patchSection("hero", { secondaryButtonText: v })} />
            <Field label="Secondary button link" value={sections.hero.secondaryButtonLink} onChange={(v) => patchSection("hero", { secondaryButtonLink: v })} />
          </TwoCol>
          <HeroImagesEditor
            images={sections.hero.images || []}
            slideshowSeconds={sections.hero.slideshowSeconds ?? 6}
            uploading={uploadingHero}
            onUpload={uploadHeroImage}
            onAddUrl={addHeroImageUrl}
            onRemove={removeHeroImage}
            onMove={moveHeroImage}
            onSlideshowSeconds={(v) => patchSection("hero", { slideshowSeconds: Math.max(3, Number(v) || 6) })}
          />
        </SectionCard>

        <SectionCard title="Packages grid heading">
          <TwoCol>
            <Field label="Heading line 1" value={sections.grid.headingLine1} onChange={(v) => patchSection("grid", { headingLine1: v })} />
            <Field label="Heading line 2 (accent)" value={sections.grid.headingLine2} onChange={(v) => patchSection("grid", { headingLine2: v })} />
          </TwoCol>
          <TextArea label="Subtitle (when packages are loaded)" value={sections.grid.subtitle ?? ""} onChange={(v) => patchSection("grid", { subtitle: v })} rows={2} />
          <TextArea label="Fallback subtitle (no packages yet)" value={sections.grid.subtitleFallback} onChange={(v) => patchSection("grid", { subtitleFallback: v })} rows={2} />
        </SectionCard>

        <SectionCard title="Destination packages">
          <p className="text-xs text-neutral-500 mb-4">
            Each package appears in the grid on <code className="font-mono">/destinations</code>. Guests book via “Book package” (saved to destination bookings in the database).
          </p>
          <div className="space-y-4">
            {items.map((item, i) => (
              <div key={item.id ?? `new-${i}`} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
                <div className="flex justify-between items-center gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Package {i + 1}</span>
                  <div className="flex gap-2">
                    <button type="button" className="text-xs font-semibold uppercase text-[#E60000]" disabled={savingItemId != null} onClick={() => saveItem(item, i)}>
                      {savingItemId === (item.id ?? `new-${i}`) ? "Saving…" : item.id ? "Update" : "Create"}
                    </button>
                    <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => deleteItem(item, i)}>Delete</button>
                  </div>
                </div>
                <Field label="Title" value={item.title} onChange={(v) => updateItem(i, { title: v })} />
                <Field label="Slug (optional)" value={item.slug || ""} onChange={(v) => updateItem(i, { slug: v })} />
                <TextArea label="Description" value={item.description || ""} onChange={(v) => updateItem(i, { description: v })} rows={4} />
                <TwoCol>
                  <Field label="Location" value={item.location || ""} onChange={(v) => updateItem(i, { location: v })} />
                  <Field label="Duration" value={item.duration || ""} onChange={(v) => updateItem(i, { duration: v })} />
                </TwoCol>
                <TextArea label="Highlights (one per line)" value={item.highlights || ""} onChange={(v) => updateItem(i, { highlights: v })} rows={4} />
                <TwoCol>
                  <Field
                    label="Price from"
                    value={String(item.price_amount ?? 0)}
                    onChange={(v) => updateItem(i, { price_amount: v })}
                    placeholder="100"
                  />
                  <Field
                    label="Price to (optional range)"
                    value={item.price_amount_max === null || item.price_amount_max === undefined ? "" : String(item.price_amount_max)}
                    onChange={(v) => updateItem(i, { price_amount_max: v })}
                    placeholder="120"
                  />
                </TwoCol>
                <TwoCol>
                  <Field label="Price suffix" value={item.price_suffix || "/person"} onChange={(v) => updateItem(i, { price_suffix: v })} />
                </TwoCol>
                <p className="text-[11px] leading-relaxed text-neutral-500 -mt-2">
                  Set an optional upper price to show a range on the website (e.g. from 100–120). Bookings use the lower price for estimates.
                </p>
                <ImageUploadField
                  label="Cover image"
                  value={item.cover_image ?? ""}
                  onChange={(v) => updateItem(i, { cover_image: v })}
                  uploadFolder="destinations"
                  testId={`destination-cover-${i}`}
                  bordered={false}
                />
                <VideoUploadField
                  value={item.video_url ?? ""}
                  onChange={(v) => updateItem(i, { video_url: v })}
                  uploadFolder="destinations/videos"
                  testId={`destination-video-${i}`}
                  bordered={false}
                />
                <TwoCol>
                  <Field label="Display order" value={String(item.display_order ?? 0)} onChange={(v) => updateItem(i, { display_order: Number(v) || 0 })} />
                  <label className="flex items-center gap-2 cursor-pointer select-none pt-6">
                    <input type="checkbox" checked={item.is_published !== false} onChange={(e) => updateItem(i, { is_published: e.target.checked })} />
                    <span className="text-sm text-neutral-800">Published on website</span>
                  </label>
                </TwoCol>
              </div>
            ))}
          </div>
          <button type="button" className="mt-3 text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => setItems((prev) => [...prev, { ...emptyDestination, display_order: prev.length }])}>
            + Add destination package
          </button>
        </SectionCard>

        <SectionCard title="Call to action">
          <Field label="Headline" value={sections.cta.title} onChange={(v) => patchSection("cta", { title: v })} />
          <TextArea label="Subtitle" value={sections.cta.subtitle} onChange={(v) => patchSection("cta", { subtitle: v })} rows={2} />
          <TwoCol>
            <Field label="Primary button text" value={sections.cta.primaryButtonText} onChange={(v) => patchSection("cta", { primaryButtonText: v })} />
            <Field label="Primary button link" value={sections.cta.primaryButtonLink} onChange={(v) => patchSection("cta", { primaryButtonLink: v })} />
          </TwoCol>
          <TwoCol>
            <Field label="Secondary button text" value={sections.cta.secondaryButtonText} onChange={(v) => patchSection("cta", { secondaryButtonText: v })} />
            <Field label="Secondary button link" value={sections.cta.secondaryButtonLink} onChange={(v) => patchSection("cta", { secondaryButtonLink: v })} />
          </TwoCol>
        </SectionCard>
      </div>

      <div className="mt-8 flex justify-end max-w-4xl">
        <button type="button" onClick={save} disabled={saving || !doc.title?.trim()} className="bg-[#E60000] hover:bg-[#CC0000] disabled:opacity-50 text-white px-6 py-2.5 text-xs font-semibold uppercase tracking-wider rounded-sm">
          {saving ? "Saving…" : "Save page layout"}
        </button>
      </div>
    </div>
  );
}

function SectionCard({ title, children }) {
  return (
    <div className="sharp-card p-5 space-y-4">
      <div className="font-display font-bold text-lg tracking-tight border-b border-neutral-200 pb-3">{title}</div>
      {children}
    </div>
  );
}

function TwoCol({ children }) {
  return <div className="grid grid-cols-1 md:grid-cols-2 gap-4">{children}</div>;
}

function Field({ label, value, onChange }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <input value={value ?? ""} onChange={(e) => onChange(e.target.value)} className="w-full border border-neutral-300 px-3 py-2 text-sm rounded-sm focus:outline-none focus:border-[#E60000]" />
    </div>
  );
}

function TextArea({ label, value, onChange, rows = 4 }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <textarea value={value ?? ""} onChange={(e) => onChange(e.target.value)} rows={rows} className="w-full border border-neutral-300 px-3 py-2 text-sm rounded-sm focus:outline-none focus:border-[#E60000]" />
    </div>
  );
}

function HeroImagesEditor({ images, slideshowSeconds, uploading, onUpload, onAddUrl, onRemove, onMove, onSlideshowSeconds }) {
  const [urlDraft, setUrlDraft] = useState("");

  const submitUrl = () => {
    const trimmed = urlDraft.trim();
    if (!trimmed) return;
    onAddUrl(trimmed);
    setUrlDraft("");
  };

  return (
    <div className="border-t border-neutral-200 pt-4 space-y-4">
      <div>
        <p className="text-sm font-semibold text-neutral-800 mb-1">Hero background slideshow</p>
        <p className="text-xs text-neutral-500 mb-3">
          Upload multiple scenic images — they crossfade automatically on the public page. Use landscape photos at least 1920×1080 for a sharp full-screen hero. Order controls shuffle sequence.
        </p>
        <div className="flex flex-wrap gap-3 mb-3">
          {(images || []).map((path, i) => (
            <div key={`${path}-${i}`} className="relative group">
              <img
                src={fileImageSrcFromStored(path)}
                alt=""
                className="h-24 w-36 object-cover border border-neutral-200 rounded-sm"
              />
              <div className="absolute inset-0 flex items-center justify-center gap-1 opacity-0 group-hover:opacity-100 bg-black/40 rounded-sm transition-opacity">
                <button type="button" className="text-[10px] text-white bg-black/60 px-1.5 py-0.5 rounded" disabled={i === 0} onClick={() => onMove(i, -1)}>
                  ←
                </button>
                <button type="button" className="text-[10px] text-white bg-black/60 px-1.5 py-0.5 rounded" disabled={i === images.length - 1} onClick={() => onMove(i, 1)}>
                  →
                </button>
                <button type="button" className="text-[10px] text-white bg-red-600 px-1.5 py-0.5 rounded" onClick={() => onRemove(i)}>
                  ✕
                </button>
              </div>
              <span className="absolute top-1 left-1 text-[9px] font-bold bg-white/90 text-neutral-700 px-1 rounded">{i + 1}</span>
            </div>
          ))}
          <label className="h-24 w-36 border border-dashed border-neutral-300 rounded-sm flex flex-col items-center justify-center cursor-pointer hover:border-[#E60000] bg-white">
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              className="hidden"
              disabled={uploading}
              onChange={(e) => {
                onUpload(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <span className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
              {uploading ? "Uploading…" : "+ Add image"}
            </span>
          </label>
        </div>
        {!images?.length ? (
          <p className="text-xs text-neutral-400 italic">
            No hero images yet — the site will use package cover photos, then a default fallback.
          </p>
        ) : null}
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <input
            type="text"
            value={urlDraft}
            onChange={(e) => setUrlDraft(e.target.value)}
            placeholder="/api/files/… or paste image URL"
            className="min-h-[40px] flex-1 rounded-sm border border-neutral-300 bg-white px-3 py-2 font-mono text-[11px] text-neutral-700 focus:border-[#E60000] focus:outline-none"
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                submitUrl();
              }
            }}
          />
          <button
            type="button"
            onClick={submitUrl}
            className="min-h-[40px] shrink-0 rounded-sm border border-neutral-300 bg-white px-4 py-2 text-xs font-semibold uppercase tracking-wider text-neutral-800 hover:bg-neutral-50"
          >
            Add URL
          </button>
        </div>
        <p className="text-[11px] leading-relaxed text-neutral-500">
          Upload scenic images or paste a hosted image URL / storage path for the hero slideshow.
        </p>
      </div>
      <Field
        label="Seconds between slides (min 3)"
        value={String(slideshowSeconds ?? 6)}
        onChange={onSlideshowSeconds}
      />
    </div>
  );
}
