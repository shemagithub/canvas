import { useEffect, useState } from "react";
import api, { API_BASE, formatAxiosError } from "@/lib/api";
import {
  defaultAboutSections,
  parseAboutSections,
  serializeAboutSections,
} from "@/lib/aboutCmsDefaults";
import { PageHeader } from "@/components/PageHeader";
import ImageUploadField from "@/components/cms/ImageUploadField";
import { toast } from "sonner";

const ABOUT_KEY = "about";

const emptyDoc = {
  key: ABOUT_KEY,
  title: "About Us",
  content: "",
  seo_title: "",
  seo_description: "",
  is_published: true,
};

export default function AboutUs() {
  const [doc, setDoc] = useState(null);
  const [sections, setSections] = useState(defaultAboutSections);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const { data } = await api.get("/cms_pages");
        const rows = Array.isArray(data) ? data : [];
        const found = rows.find((p) => String(p.key || "").toLowerCase() === ABOUT_KEY);
        if (!cancelled) {
          if (found) {
            setDoc({
                  id: found.id,
                  key: found.key || ABOUT_KEY,
                  title: found.title ?? "",
                  content: found.content ?? "",
                  seo_title: found.seo_title ?? "",
                  seo_description: found.seo_description ?? "",
                  is_published: !!found.is_published,
            });
            setSections(parseAboutSections(found.content));
          } else {
            setDoc({ ...emptyDoc });
            setSections(defaultAboutSections());
                }
        }
      } catch (e) {
        if (!cancelled) {
          toast.error(formatAxiosError(e));
          setDoc({ ...emptyDoc });
          setSections(defaultAboutSections());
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
        key: ABOUT_KEY,
        title: doc.title,
        content: serializeAboutSections(sections),
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success("About page saved");
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDoc({ ...doc, id: data.id });
        toast.success("About page created");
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

  const publicUrl = `${API_BASE}/public/cms-page/${ABOUT_KEY}`;

  return (
    <div data-testid="about-us-page">
      <PageHeader
        title="About page"
        description="Edit every section of the public About page at /about. Team member photos and bios are managed separately under Team in the sidebar."
      />
      <p className="-mt-2 mb-4 max-w-3xl text-xs text-neutral-500 font-mono break-all" data-testid="about-public-api-url">
        {publicUrl}
      </p>

      <div className="space-y-6 max-w-4xl">
        <SectionCard title="Page & SEO">
          <Field label="Page title" value={doc.title} onChange={(v) => updateDoc("title", v)} testId="about-title" />
          <Field label="SEO title" value={doc.seo_title} onChange={(v) => updateDoc("seo_title", v)} testId="about-seo-title" />
          <TextArea
            label="SEO description"
            value={doc.seo_description}
            onChange={(v) => updateDoc("seo_description", v)}
            rows={3}
            testId="about-seo-desc"
          />
        <label className="flex items-center gap-2 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={!!doc.is_published}
              onChange={(e) => updateDoc("is_published", e.target.checked)}
            data-testid="about-published"
            />
            <span className="text-sm font-medium text-neutral-800">Published (visible on marketing site)</span>
          </label>
        </SectionCard>

        <SectionCard title="Hero">
          <TwoCol>
            <Field label="Headline line 1" value={sections.hero.titleLine1} onChange={(v) => patchSection("hero", { titleLine1: v })} />
            <Field label="Headline line 2 (accent)" value={sections.hero.titleLine2} onChange={(v) => patchSection("hero", { titleLine2: v })} />
          </TwoCol>
          <TextArea label="Subtitle" value={sections.hero.subtitle} onChange={(v) => patchSection("hero", { subtitle: v })} rows={3} />
          <ImageUploadField
            label="Hero background image"
            value={sections.hero.imagePath ?? ""}
            onChange={(v) => patchSection("hero", { imagePath: v })}
            uploadFolder="about"
            testId="about-hero-image"
          />
        </SectionCard>

        <SectionCard title="Our story (Genesis)">
          <TwoCol>
            <Field label="Heading" value={sections.genesis.heading} onChange={(v) => patchSection("genesis", { heading: v })} />
            <Field label="Heading highlight" value={sections.genesis.headingHighlight} onChange={(v) => patchSection("genesis", { headingHighlight: v })} />
          </TwoCol>
          <ParagraphList
            label="Paragraphs"
            items={sections.genesis.paragraphs}
            onChange={(items) => patchSection("genesis", { paragraphs: items })}
          />
        </SectionCard>

        <SectionCard title="Workshop / guest-ready">
          <TwoCol>
            <Field label="Title line 1" value={sections.workshop.titleLine1} onChange={(v) => patchSection("workshop", { titleLine1: v })} />
            <Field label="Title line 2 (accent)" value={sections.workshop.titleLine2} onChange={(v) => patchSection("workshop", { titleLine2: v })} />
          </TwoCol>
          <ParagraphList
            label="Paragraphs"
            items={sections.workshop.paragraphs}
            onChange={(items) => patchSection("workshop", { paragraphs: items })}
          />
          <TwoCol>
            <Field label="Stat 1 value" value={sections.workshop.stat1Value} onChange={(v) => patchSection("workshop", { stat1Value: v })} />
            <Field label="Stat 1 label" value={sections.workshop.stat1Label} onChange={(v) => patchSection("workshop", { stat1Label: v })} />
          </TwoCol>
          <TwoCol>
            <Field label="Stat 2 value" value={sections.workshop.stat2Value} onChange={(v) => patchSection("workshop", { stat2Value: v })} />
            <Field label="Stat 2 label" value={sections.workshop.stat2Label} onChange={(v) => patchSection("workshop", { stat2Label: v })} />
          </TwoCol>
          <ImageUploadField
            label="Workshop image"
            value={sections.workshop.imagePath ?? ""}
            onChange={(v) => patchSection("workshop", { imagePath: v })}
            uploadFolder="about"
            testId="about-workshop-image"
          />
        </SectionCard>

        <SectionCard title="Timeline">
          <TwoCol>
            <Field label="Heading" value={sections.timeline.heading} onChange={(v) => patchSection("timeline", { heading: v })} />
            <Field label="Heading highlight" value={sections.timeline.headingHighlight} onChange={(v) => patchSection("timeline", { headingHighlight: v })} />
          </TwoCol>
          <TimelineEditor
            items={sections.timeline.items}
            onChange={(items) => patchSection("timeline", { items })}
          />
        </SectionCard>

        <SectionCard title="Team section headings">
          <p className="text-xs text-neutral-500 mb-3">Member names, roles, photos, and bios: edit under Team in the sidebar.</p>
          <TwoCol>
            <Field label="Title line 1" value={sections.team.titleLine1} onChange={(v) => patchSection("team", { titleLine1: v })} />
            <Field label="Title line 2 (accent)" value={sections.team.titleLine2} onChange={(v) => patchSection("team", { titleLine2: v })} />
          </TwoCol>
          <TextArea label="Subtitle" value={sections.team.subtitle} onChange={(v) => patchSection("team", { subtitle: v })} rows={2} />
        </SectionCard>

        <SectionCard title="Brand values">
          <TwoCol>
            <Field label="Heading" value={sections.values.heading} onChange={(v) => patchSection("values", { heading: v })} />
            <Field label="Heading highlight" value={sections.values.headingHighlight} onChange={(v) => patchSection("values", { headingHighlight: v })} />
          </TwoCol>
          <TextArea label="Subtitle" value={sections.values.subtitle} onChange={(v) => patchSection("values", { subtitle: v })} rows={2} />
          <ValuesEditor items={sections.values.items} onChange={(items) => patchSection("values", { items })} />
        </SectionCard>

        <SectionCard title="Call to action">
          <Field label="Headline" value={sections.cta.title} onChange={(v) => patchSection("cta", { title: v })} />
          <TwoCol>
            <Field label="Button text" value={sections.cta.buttonText} onChange={(v) => patchSection("cta", { buttonText: v })} />
            <Field label="Button link" value={sections.cta.buttonLink} onChange={(v) => patchSection("cta", { buttonLink: v })} hint="e.g. /fleet or /booking" />
          </TwoCol>
        </SectionCard>
      </div>

      <div className="mt-8 flex justify-end max-w-4xl">
        <button
          type="button"
          onClick={save}
          disabled={saving || !doc.title?.trim()}
          className="bg-[#E60000] hover:bg-[#CC0000] disabled:opacity-50 text-white px-6 py-2.5 text-xs font-semibold uppercase tracking-wider rounded-sm"
          data-testid="save-about-button"
        >
          {saving ? "Saving…" : "Save About page"}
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

function Field({ label, value, onChange, testId, hint }) {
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
      {hint && <p className="text-xs text-neutral-500 mt-1">{hint}</p>}
    </div>
  );
}

function TextArea({ label, value, onChange, rows = 4, testId }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <textarea
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        rows={rows}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
        data-testid={testId}
      />
    </div>
  );
}

function ParagraphList({ label, items, onChange }) {
  const list = items?.length ? items : [""];
  return (
    <div className="space-y-3">
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block">{label}</label>
      {list.map((p, i) => (
        <div key={i} className="flex gap-2">
          <textarea
            value={p}
            onChange={(e) => {
              const next = [...list];
              next[i] = e.target.value;
              onChange(next);
            }}
            rows={3}
            className="flex-1 bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
          />
          <button
            type="button"
            className="text-xs text-neutral-500 hover:text-red-600 px-2"
            onClick={() => onChange(list.filter((_, j) => j !== i))}
            aria-label="Remove paragraph"
          >
            ✕
          </button>
        </div>
      ))}
      <button
        type="button"
        className="text-xs font-semibold uppercase tracking-wider text-[#E60000]"
        onClick={() => onChange([...list, ""])}
      >
        + Add paragraph
      </button>
    </div>
  );
}

function TimelineEditor({ items, onChange }) {
  const list = items?.length ? items : [{ year: "", title: "", desc: "" }];
  return (
    <div className="space-y-4">
      {list.map((item, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Milestone {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => onChange(list.filter((_, j) => j !== i))}>
              Remove
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Field label="Year" value={item.year} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], year: v }; onChange(n); }} />
            <Field label="Title" value={item.title} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], title: v }; onChange(n); }} />
          </div>
          <TextArea label="Description" value={item.desc} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], desc: v }; onChange(n); }} rows={2} />
        </div>
      ))}
      <button
        type="button"
        className="text-xs font-semibold uppercase tracking-wider text-[#E60000]"
        onClick={() => onChange([...list, { year: "", title: "", desc: "" }])}
      >
        + Add milestone
      </button>
    </div>
  );
}

function ValuesEditor({ items, onChange }) {
  const list = items?.length ? items : [{ icon: "compass", title: "", desc: "" }];
  const icons = [
    { value: "compass", label: "Compass" },
    { value: "users", label: "People" },
    { value: "shield", label: "Shield" },
  ];
  return (
    <div className="space-y-4">
      {list.map((item, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Value {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => onChange(list.filter((_, j) => j !== i))}>
              Remove
            </button>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">Icon</label>
            <select
              value={item.icon}
              onChange={(e) => { const n = [...list]; n[i] = { ...n[i], icon: e.target.value }; onChange(n); }}
              className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm rounded-sm"
            >
              {icons.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          <Field label="Title" value={item.title} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], title: v }; onChange(n); }} />
          <TextArea label="Description" value={item.desc} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], desc: v }; onChange(n); }} rows={2} />
        </div>
      ))}
      <button
        type="button"
        className="text-xs font-semibold uppercase tracking-wider text-[#E60000]"
        onClick={() => onChange([...list, { icon: "compass", title: "", desc: "" }])}
      >
        + Add value
      </button>
    </div>
  );
}
