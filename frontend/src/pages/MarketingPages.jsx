import { useEffect, useState } from "react";
import api, { API_BASE, formatAxiosError } from "@/lib/api";
import { MARKETING_PAGE_TABS, serializeSections } from "@/lib/siteCmsDefaults";
import { PageHeader } from "@/components/PageHeader";
import { toast } from "sonner";

export default function MarketingPages() {
  const [activeTab, setActiveTab] = useState(MARKETING_PAGE_TABS[0].id);
  const [docs, setDocs] = useState({});
  const [sectionsByKey, setSectionsByKey] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const tab = MARKETING_PAGE_TABS.find((t) => t.id === activeTab) ?? MARKETING_PAGE_TABS[0];
  const doc = docs[activeTab];
  const sections = sectionsByKey[activeTab];

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const { data } = await api.get("/cms_pages");
        const rows = Array.isArray(data) ? data : [];
        const nextDocs = {};
        const nextSections = {};
        for (const t of MARKETING_PAGE_TABS) {
          const found = rows.find((p) => String(p.key || "").toLowerCase() === t.id);
          if (found) {
            nextDocs[t.id] = {
              id: found.id,
              key: found.key || t.id,
              title: found.title ?? t.title,
              content: found.content ?? "",
              seo_title: found.seo_title ?? "",
              seo_description: found.seo_description ?? "",
              is_published: !!found.is_published,
            };
            nextSections[t.id] = t.parse(found.content);
          } else {
            nextDocs[t.id] = {
              key: t.id,
              title: t.title,
              content: "",
              seo_title: "",
              seo_description: "",
              is_published: true,
            };
            nextSections[t.id] = t.defaults();
          }
        }
        if (!cancelled) {
          setDocs(nextDocs);
          setSectionsByKey(nextSections);
        }
      } catch (e) {
        if (!cancelled) toast.error(formatAxiosError(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const updateDoc = (k, v) => {
    setDocs((prev) => ({ ...prev, [activeTab]: { ...prev[activeTab], [k]: v } }));
  };

  const patchSections = (patch) => {
    setSectionsByKey((prev) => ({
      ...prev,
      [activeTab]: { ...prev[activeTab], ...patch },
    }));
  };

  const patchNested = (sectionKey, patch) => {
    setSectionsByKey((prev) => ({
      ...prev,
      [activeTab]: {
        ...prev[activeTab],
        [sectionKey]: { ...prev[activeTab][sectionKey], ...patch },
      },
    }));
  };

  const save = async () => {
    if (!doc || !sections) return;
    setSaving(true);
    try {
      const payload = {
        key: activeTab,
        title: doc.title,
        content: serializeSections(sections),
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success(`${tab.label} saved`);
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDocs((prev) => ({ ...prev, [activeTab]: { ...doc, id: data.id } }));
        toast.success(`${tab.label} created`);
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSaving(false);
    }
  };

  if (loading || !doc || !sections) {
    return <div className="text-xs text-neutral-500 font-mono">Loading...</div>;
  }

  const publicUrl = `${API_BASE}/public/cms-page/${activeTab}`;

  return (
    <div data-testid="marketing-pages">
      <PageHeader
        title="Marketing pages"
        description="Edit homepage, fleet, contact, booking, blog header, chat bot, and site meta for the public car-rental site."
      />

      <div className="flex flex-wrap gap-2 mb-6 border-b border-neutral-200 pb-4">
        {MARKETING_PAGE_TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={[
              "px-3 py-2 text-xs font-semibold uppercase tracking-wider rounded-sm border transition-colors",
              activeTab === t.id
                ? "bg-[#E60000] text-white border-[#E60000]"
                : "bg-white text-neutral-600 border-neutral-300 hover:border-[#E60000]",
            ].join(" ")}
            data-testid={`marketing-tab-${t.id}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <p className="mb-4 max-w-3xl text-sm text-neutral-600">{tab.description}</p>
      <p className="mb-6 max-w-3xl text-xs text-neutral-500 font-mono break-all">{publicUrl}</p>

      <div className="space-y-6 max-w-4xl">
        <SectionCard title="Page & SEO">
          <Field label="Page title" value={doc.title} onChange={(v) => updateDoc("title", v)} />
          <Field label="SEO title" value={doc.seo_title} onChange={(v) => updateDoc("seo_title", v)} />
          <TextArea label="SEO description" value={doc.seo_description} onChange={(v) => updateDoc("seo_description", v)} rows={3} />
          <label className="flex items-center gap-2 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={!!doc.is_published}
              onChange={(e) => updateDoc("is_published", e.target.checked)}
            />
            <span className="text-sm font-medium text-neutral-800">Published (visible on marketing site)</span>
          </label>
        </SectionCard>

        {activeTab === "home" && (
          <>
            <SectionCard title="Hero">
              <TwoCol>
                <Field label="Headline line 1" value={sections.hero.titleLine1} onChange={(v) => patchNested("hero", { titleLine1: v })} />
                <Field label="Headline line 2 (accent)" value={sections.hero.titleLine2} onChange={(v) => patchNested("hero", { titleLine2: v })} />
              </TwoCol>
              <TextArea label="Subtitle" value={sections.hero.subtitle} onChange={(v) => patchNested("hero", { subtitle: v })} rows={3} />
              <TwoCol>
                <Field label="Primary CTA text" value={sections.hero.primaryCta} onChange={(v) => patchNested("hero", { primaryCta: v })} />
                <Field label="Primary CTA link" value={sections.hero.primaryLink} onChange={(v) => patchNested("hero", { primaryLink: v })} />
              </TwoCol>
              <TwoCol>
                <Field label="Secondary CTA text" value={sections.hero.secondaryCta} onChange={(v) => patchNested("hero", { secondaryCta: v })} />
                <Field label="Secondary CTA link" value={sections.hero.secondaryLink} onChange={(v) => patchNested("hero", { secondaryLink: v })} />
              </TwoCol>
              <Field label="Search button text" value={sections.hero.searchCta} onChange={(v) => patchNested("hero", { searchCta: v })} />
            </SectionCard>

            <SectionCard title="Standard section">
              <TwoCol>
                <Field label="Title line 1" value={sections.standard.titleLine1} onChange={(v) => patchNested("standard", { titleLine1: v })} />
                <Field label="Title line 2" value={sections.standard.titleLine2} onChange={(v) => patchNested("standard", { titleLine2: v })} />
              </TwoCol>
              <Field label="Title line 3" value={sections.standard.titleLine3} onChange={(v) => patchNested("standard", { titleLine3: v })} />
              <TextArea label="Subtitle" value={sections.standard.subtitle} onChange={(v) => patchNested("standard", { subtitle: v })} rows={3} />
              <FeatureList
                items={sections.standard.features}
                onChange={(items) => patchNested("standard", { features: items })}
              />
            </SectionCard>

            <SectionCard title="Fleet teaser">
              <TwoCol>
                <Field label="Title line 1" value={sections.fleet.titleLine1} onChange={(v) => patchNested("fleet", { titleLine1: v })} />
                <Field label="Title line 2 (accent)" value={sections.fleet.titleLine2} onChange={(v) => patchNested("fleet", { titleLine2: v })} />
              </TwoCol>
              <TextArea label="Subtitle" value={sections.fleet.subtitle} onChange={(v) => patchNested("fleet", { subtitle: v })} rows={2} />
              <Field label="Link text" value={sections.fleet.linkText} onChange={(v) => patchNested("fleet", { linkText: v })} />
            </SectionCard>

            <SectionCard title="Testimonials">
              <TwoCol>
                <Field label="Title line 1" value={sections.testimonials.titleLine1} onChange={(v) => patchNested("testimonials", { titleLine1: v })} />
                <Field label="Title line 2 (accent)" value={sections.testimonials.titleLine2} onChange={(v) => patchNested("testimonials", { titleLine2: v })} />
              </TwoCol>
              <TextArea label="Subtitle" value={sections.testimonials.subtitle} onChange={(v) => patchNested("testimonials", { subtitle: v })} rows={2} />
              <Field label="Rating label" value={sections.testimonials.ratingLabel} onChange={(v) => patchNested("testimonials", { ratingLabel: v })} />
            </SectionCard>

            <SectionCard title="Bottom CTA">
              <Field label="Title" value={sections.cta.title} onChange={(v) => patchNested("cta", { title: v })} />
              <TextArea label="Subtitle" value={sections.cta.subtitle} onChange={(v) => patchNested("cta", { subtitle: v })} rows={2} />
              <TwoCol>
                <Field label="Button text" value={sections.cta.buttonText} onChange={(v) => patchNested("cta", { buttonText: v })} />
                <Field label="Button link" value={sections.cta.buttonLink} onChange={(v) => patchNested("cta", { buttonLink: v })} />
              </TwoCol>
            </SectionCard>
          </>
        )}

        {(activeTab === "contact") && (
          <SectionCard title="Page header">
            <TwoCol>
              <Field label="Title line 1" value={sections.titleLine1} onChange={(v) => patchSections({ titleLine1: v })} />
              <Field label="Title line 2 (accent)" value={sections.titleLine2} onChange={(v) => patchSections({ titleLine2: v })} />
            </TwoCol>
            <TextArea label="Subtitle" value={sections.subtitle} onChange={(v) => patchSections({ subtitle: v })} rows={3} />
          </SectionCard>
        )}

        {activeTab === "booking" && (
          <>
            <SectionCard title="Page header">
              <TwoCol>
                <Field label="Title line 1" value={sections.titleLine1} onChange={(v) => patchSections({ titleLine1: v })} />
                <Field label="Title line 2 (accent)" value={sections.titleLine2} onChange={(v) => patchSections({ titleLine2: v })} />
              </TwoCol>
              <TextArea label="Subtitle" value={sections.subtitle} onChange={(v) => patchSections({ subtitle: v })} rows={3} />
            </SectionCard>
            <SectionCard title="Form copy">
              <Field label="Guest section heading" value={sections.guestSection} onChange={(v) => patchSections({ guestSection: v })} />
              <TextArea label="Confirmation message" value={sections.confirmedMessage} onChange={(v) => patchSections({ confirmedMessage: v })} rows={3} />
            </SectionCard>
          </>
        )}

        {activeTab === "chat" && (
          <>
            <SectionCard title="Greeting">
              <TextArea label="Opening message" value={sections.greeting} onChange={(v) => patchSections({ greeting: v })} rows={3} />
            </SectionCard>
            <SectionCard title="Quick replies">
              <StringList items={sections.quickReplies} onChange={(items) => patchSections({ quickReplies: items })} />
            </SectionCard>
            <SectionCard title="Auto-responses">
              <ResponseEditor responses={sections.responses} onChange={(responses) => patchSections({ responses })} />
            </SectionCard>
          </>
        )}

        {activeTab === "site_meta" && (
          <SectionCard title="Browser & SEO">
            <Field label="Document title" value={sections.title} onChange={(v) => patchSections({ title: v })} />
            <TextArea label="Meta description" value={sections.description} onChange={(v) => patchSections({ description: v })} rows={4} />
            <TextArea
              label="Meta keywords"
              value={sections.keywords ?? ""}
              onChange={(v) => patchSections({ keywords: v })}
              rows={3}
            />
            <p className="text-xs text-neutral-500">
              Comma-separated phrases for search engines (e.g. Rwanda car rental, gorilla trekking). Leave blank to use site defaults.
            </p>
          </SectionCard>
        )}

        <div className="flex gap-3 pt-2">
          <button
            type="button"
            onClick={save}
            disabled={saving}
            className="px-6 py-3 bg-[#E60000] text-white text-xs font-bold uppercase tracking-widest rounded-sm hover:bg-[#cc0000] disabled:opacity-50"
            data-testid="marketing-save"
          >
            {saving ? "Saving…" : `Save ${tab.label}`}
          </button>
        </div>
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

function FeatureList({ items, onChange }) {
  const list = items?.length ? items : [{ title: "", desc: "" }];
  return (
    <div className="space-y-4">
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block">Features</label>
      {list.map((item, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Feature {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => onChange(list.filter((_, j) => j !== i))}>
              Remove
            </button>
          </div>
          <Field label="Title" value={item.title} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], title: v }; onChange(n); }} />
          <TextArea label="Description" value={item.desc} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], desc: v }; onChange(n); }} rows={2} />
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => onChange([...list, { title: "", desc: "" }])}>
        + Add feature
      </button>
    </div>
  );
}

function StringList({ items, onChange }) {
  const list = items?.length ? items : [""];
  return (
    <div className="space-y-2">
      {list.map((s, i) => (
        <div key={i} className="flex gap-2">
          <input
            type="text"
            value={s}
            onChange={(e) => {
              const next = [...list];
              next[i] = e.target.value;
              onChange(next);
            }}
            className="flex-1 bg-white border border-neutral-300 px-3 py-2 text-sm rounded-sm"
          />
          <button type="button" className="text-xs text-neutral-500 hover:text-red-600 px-2" onClick={() => onChange(list.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => onChange([...list, ""])}>
        + Add reply
      </button>
    </div>
  );
}

function ResponseEditor({ responses, onChange }) {
  const entries = Object.entries(responses || {});
  const list = entries.length ? entries.map(([key, text]) => ({ key, text })) : [{ key: "default", text: "" }];

  const apply = (nextList) => {
    const obj = {};
    for (const { key, text } of nextList) {
      const k = key.trim();
      if (k) obj[k] = text;
    }
    if (!obj.default) obj.default = "Happy to help.";
    onChange(obj);
  };

  return (
    <div className="space-y-4">
      <p className="text-xs text-neutral-500">
        Keys match user input (e.g. &quot;view vehicles&quot;, &quot;trip packages&quot;). Include a <strong>default</strong> fallback.
      </p>
      {list.map((item, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Response {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => apply(list.filter((_, j) => j !== i))}>
              Remove
            </button>
          </div>
          <Field label="Trigger keywords" value={item.key} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], key: v }; apply(n); }} />
          <TextArea label="Bot reply" value={item.text} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], text: v }; apply(n); }} rows={3} />
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => apply([...list, { key: "", text: "" }])}>
        + Add response
      </button>
    </div>
  );
}
