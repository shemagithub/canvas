import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api, { API_BASE, formatAxiosError } from "@/lib/api";
import {
  defaultFleetSections,
  parseFleetSections,
  serializeSections,
} from "@/lib/siteCmsDefaults";
import { PageHeader } from "@/components/PageHeader";
import { toast } from "sonner";

const PAGE_KEY = "fleet";

const emptyDoc = {
  key: PAGE_KEY,
  title: "Our Fleet",
  content: "",
  seo_title: "",
  seo_description: "",
  is_published: true,
};

export default function FleetPage() {
  const [doc, setDoc] = useState(null);
  const [sections, setSections] = useState(defaultFleetSections);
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
            setSections(parseFleetSections(found.content));
          } else {
            setDoc({ ...emptyDoc });
            setSections(defaultFleetSections());
          }
        }
      } catch (e) {
        if (!cancelled) {
          toast.error(formatAxiosError(e));
          setDoc({ ...emptyDoc });
          setSections(defaultFleetSections());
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
  const patch = (fields) => setSections((s) => ({ ...s, ...fields }));

  const save = async () => {
    if (!doc) return;
    setSaving(true);
    try {
      const payload = {
        key: PAGE_KEY,
        title: doc.title,
        content: serializeSections(sections),
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success("Fleet page saved");
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDoc({ ...doc, id: data.id });
        toast.success("Fleet page created");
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
  const vehiclesUrl = `${API_BASE}/public/vehicles`;

  return (
    <div data-testid="fleet-cms-page">
      <PageHeader
        title="Fleet page"
        description="Edit headlines and labels on the public /fleet page. Vehicle cards are loaded from the Vehicles list."
      />
      <p className="-mt-2 mb-2 max-w-3xl text-xs text-neutral-500">
        Manage vehicles under{" "}
        <Link to="/vehicles" className="text-[#E60000] underline font-medium">
          Vehicles
        </Link>
        . Published vehicles appear on the marketing site via{" "}
        <span className="font-mono break-all">{vehiclesUrl}</span>
      </p>
      <p className="mb-4 max-w-3xl text-xs text-neutral-500 font-mono break-all">{publicUrl}</p>

      <div className="space-y-6 max-w-4xl">
        <SectionCard title="Page & SEO">
          <Field label="Page title" value={doc.title} onChange={(v) => updateDoc("title", v)} />
          <Field label="SEO title" value={doc.seo_title} onChange={(v) => updateDoc("seo_title", v)} />
          <TextArea label="SEO description" value={doc.seo_description} onChange={(v) => updateDoc("seo_description", v)} rows={3} />
          <label className="flex items-center gap-2 cursor-pointer select-none">
            <input type="checkbox" checked={!!doc.is_published} onChange={(e) => updateDoc("is_published", e.target.checked)} />
            <span className="text-sm font-medium text-neutral-800">Published (visible on marketing site)</span>
          </label>
        </SectionCard>

        <SectionCard title="Page header">
          <TwoCol>
            <Field label="Headline line 1" value={sections.titleLine1} onChange={(v) => patch({ titleLine1: v })} />
            <Field label="Headline line 2 (accent)" value={sections.titleLine2} onChange={(v) => patch({ titleLine2: v })} />
          </TwoCol>
          <TextArea label="Subtitle" value={sections.subtitle} onChange={(v) => patch({ subtitle: v })} rows={3} />
        </SectionCard>

        <SectionCard title="Filters & cards">
          <TwoCol>
            <Field label="Filters label" value={sections.filtersLabel} onChange={(v) => patch({ filtersLabel: v })} />
            <Field label="“All categories” label" value={sections.categoryAllLabel} onChange={(v) => patch({ categoryAllLabel: v })} />
          </TwoCol>
          <Field label="Loading message" value={sections.loadingLabel} onChange={(v) => patch({ loadingLabel: v })} />
          <Field label="Empty state message" value={sections.emptyMessage} onChange={(v) => patch({ emptyMessage: v })} />
          <TwoCol>
            <Field label="Details button" value={sections.detailsButton} onChange={(v) => patch({ detailsButton: v })} />
            <Field label="Reserve button" value={sections.reserveButton} onChange={(v) => patch({ reserveButton: v })} />
          </TwoCol>
        </SectionCard>

        <button
          type="button"
          onClick={save}
          disabled={saving}
          className="px-6 py-3 bg-[#E60000] text-white text-xs font-bold uppercase tracking-widest rounded-sm hover:bg-[#cc0000] disabled:opacity-50"
        >
          {saving ? "Saving…" : "Save fleet page"}
        </button>
      </div>
    </div>
  );
}

function SectionCard({ title, children }) {
  return (
    <section className="border border-neutral-200 rounded-sm bg-white p-6 space-y-4">
      <h2 className="text-sm font-bold uppercase tracking-wider text-neutral-800 border-b border-neutral-100 pb-3">{title}</h2>
      {children}
    </section>
  );
}

function TwoCol({ children }) {
  return <div className="grid grid-cols-1 md:grid-cols-2 gap-4">{children}</div>;
}

function Field({ label, value, onChange }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <input
        type="text"
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
      />
    </div>
  );
}

function TextArea({ label, value, onChange, rows = 4 }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <textarea
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        rows={rows}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
      />
    </div>
  );
}
