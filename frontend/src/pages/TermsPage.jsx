import { useEffect, useState } from "react";
import api, { API_BASE, formatAxiosError } from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { toast } from "sonner";
import CmsHtmlBodyEditor from "@/components/cms/CmsHtmlBodyEditor";
import { isCmsHtmlContentEmpty } from "@/lib/cmsHtml";

const PAGE_KEY = "terms";

const emptyDoc = {
  key: PAGE_KEY,
  title: "Terms & Conditions",
  content: "",
  seo_title: "",
  seo_description: "",
  is_published: true,
};

export default function TermsPage() {
  const [doc, setDoc] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const { data } = await api.get("/cms_pages");
        const rows = Array.isArray(data) ? data : [];
        const found = rows.find((p) => String(p.key || "").toLowerCase() === PAGE_KEY);
        if (!cancelled) {
          setDoc(
            found
              ? {
                  id: found.id,
                  key: found.key || PAGE_KEY,
                  title: found.title ?? "",
                  content: found.content ?? "",
                  seo_title: found.seo_title ?? "",
                  seo_description: found.seo_description ?? "",
                  is_published: !!found.is_published,
                }
              : { ...emptyDoc },
          );
        }
      } catch (e) {
        if (!cancelled) {
          toast.error(formatAxiosError(e));
          setDoc({ ...emptyDoc });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const update = (k, v) => setDoc({ ...doc, [k]: v });

  const save = async () => {
    if (!doc) return;
    setSaving(true);
    try {
      const payload = {
        key: PAGE_KEY,
        title: doc.title,
        content: doc.content,
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success("Terms page saved");
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDoc({ ...doc, id: data.id });
        toast.success("Terms page created");
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSaving(false);
    }
  };

  if (loading || !doc) {
    return <div className="text-xs text-neutral-500 font-mono">Loading...</div>;
  }

  const publicUrl = `${API_BASE}/public/cms-page/${PAGE_KEY}`;

  return (
    <div data-testid="terms-cms-page">
      <PageHeader
        title="Terms & Conditions page"
        description="Edit rental terms shown on your public site. When “Published” is on, the marketing site can load this HTML via the read-only endpoint below."
      />
      <p className="-mt-2 mb-4 max-w-3xl text-xs text-neutral-500 font-mono break-all" data-testid="terms-public-api-url">
        {publicUrl}
      </p>
      <p className="mb-6 text-xs text-neutral-500">
        Related pages: About Us, Services page, Blogs — each has its own editor in the sidebar.
      </p>

      <div className="sharp-card p-5 space-y-4 max-w-3xl">
        <div className="font-display font-bold text-lg tracking-tight border-b border-neutral-200 pb-3">Page key: {PAGE_KEY}</div>
        <Field label="Title" value={doc.title} onChange={(v) => update("title", v)} testId="terms-title" />
        <div>
          <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">
            Body (rich text, stored as HTML)
          </label>
          <CmsHtmlBodyEditor
            value={doc.content}
            onChange={(html) => update("content", html)}
            placeholder="Terms and conditions — use headings, lists, and links as needed."
            testId="terms-content"
          />
        </div>
        <Field label="SEO title" value={doc.seo_title} onChange={(v) => update("seo_title", v)} testId="terms-seo-title" />
        <div>
          <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">SEO description</label>
          <textarea
            value={doc.seo_description}
            onChange={(e) => update("seo_description", e.target.value)}
            rows={3}
            className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
            data-testid="terms-seo-desc"
          />
        </div>
        <label className="flex items-center gap-2 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={!!doc.is_published}
            onChange={(e) => update("is_published", e.target.checked)}
            data-testid="terms-published"
          />
          <span className="text-sm font-medium text-neutral-800">Published (visible to public API)</span>
        </label>
      </div>

      <div className="mt-6 flex justify-end">
        <button
          type="button"
          onClick={save}
          disabled={saving || !doc.title?.trim() || isCmsHtmlContentEmpty(doc.content)}
          className="bg-[#E60000] hover:bg-[#CC0000] disabled:opacity-50 text-white px-6 py-2.5 text-xs font-semibold uppercase tracking-wider rounded-sm"
          data-testid="save-terms-button"
        >
          {saving ? "Saving…" : "Save Terms page"}
        </button>
      </div>
    </div>
  );
}

function Field({ label, value, onChange, testId }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <input
        type="text"
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
        data-testid={testId}
      />
    </div>
  );
}
