import { useEffect, useState } from "react";
import api, { API_BASE, formatAxiosError } from "@/lib/api";
import {
  defaultServicesSections,
  parseServicesSections,
  serializeServicesSections,
} from "@/lib/serviceCmsDefaults";
import { PageHeader } from "@/components/PageHeader";
import { useConfirm } from "@/contexts/ConfirmDialogContext";
import { toast } from "sonner";

const PAGE_KEY = "service";

const emptyDoc = {
  key: PAGE_KEY,
  title: "Our Services",
  content: "",
  seo_title: "",
  seo_description: "",
  is_published: true,
};

const emptyCard = {
  title: "",
  body: "",
  display_order: 0,
  is_published: true,
};

export default function ServicePage() {
  const confirm = useConfirm();
  const [doc, setDoc] = useState(null);
  const [sections, setSections] = useState(defaultServicesSections);
  const [cards, setCards] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingCardId, setSavingCardId] = useState(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const [cmsRes, cardsRes] = await Promise.all([
          api.get("/cms_pages"),
          api.get("/service-cards"),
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
            setSections(parseServicesSections(found.content));
          } else {
            setDoc({ ...emptyDoc });
            setSections(defaultServicesSections());
          }
          setCards(Array.isArray(cardsRes.data) ? cardsRes.data : []);
        }
      } catch (e) {
        if (!cancelled) {
          toast.error(formatAxiosError(e));
          setDoc({ ...emptyDoc });
          setSections(defaultServicesSections());
          setCards([]);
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
        content: serializeServicesSections(sections),
        seo_title: doc.seo_title?.trim() ? doc.seo_title : null,
        seo_description: doc.seo_description?.trim() ? doc.seo_description : null,
        is_published: !!doc.is_published,
      };
      if (doc.id) {
        await api.put(`/cms_pages/${doc.id}`, payload);
        toast.success("Services page saved");
      } else {
        const { data } = await api.post("/cms_pages", payload);
        setDoc({ ...doc, id: data.id });
        toast.success("Services page created");
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSaving(false);
    }
  };

  const saveCard = async (card, index) => {
    if (!card.title?.trim()) {
      toast.error("Service card title is required");
      return;
    }
    setSavingCardId(card.id ?? `new-${index}`);
    try {
      const payload = {
        title: card.title.trim(),
        body: card.body ?? "",
        display_order: Number(card.display_order) || 0,
        is_published: card.is_published !== false,
      };
      if (card.id) {
        await api.put(`/service-cards/${card.id}`, payload);
        toast.success("Service card updated");
      } else {
        const { data } = await api.post("/service-cards", payload);
        setCards((prev) => prev.map((c, i) => (i === index ? { ...c, id: data.id } : c)));
        toast.success("Service card created");
      }
    } catch (e) {
      toast.error(formatAxiosError(e));
    } finally {
      setSavingCardId(null);
    }
  };

  const deleteCard = async (card, index) => {
    if (!card.id) {
      setCards((prev) => prev.filter((_, i) => i !== index));
      return;
    }
    if (
      !(await confirm({
        title: "Delete service card",
        message: `Delete “${card.title}”? This action cannot be undone.`,
        confirmLabel: "Delete",
      }))
    ) {
      return;
    }
    try {
      await api.delete(`/service-cards/${card.id}`);
      setCards((prev) => prev.filter((c) => c.id !== card.id));
      toast.success("Service card deleted");
    } catch (e) {
      toast.error(formatAxiosError(e));
    }
  };

  const updateCard = (index, patch) => {
    setCards((prev) => prev.map((c, i) => (i === index ? { ...c, ...patch } : c)));
  };

  const addCard = () => {
    setCards((prev) => [...prev, { ...emptyCard, display_order: prev.length }]);
  };

  if (loading || !doc) {
    return <div className="text-xs text-neutral-500 font-mono">Loading...</div>;
  }

  const publicUrl = `${API_BASE}/public/cms-page/${PAGE_KEY}`;

  return (
    <div data-testid="service-cms-page">
      <PageHeader
        title="Services page"
        description="Edit every section of the public /services page. Service cards appear in the grid; page layout (hero, stats, process, etc.) is stored as structured JSON."
      />
      <p className="-mt-2 mb-4 max-w-3xl text-xs text-neutral-500 font-mono break-all" data-testid="service-public-api-url">
        {publicUrl}
      </p>

      <div className="space-y-6 max-w-4xl">
        <SectionCard title="Page & SEO">
          <Field label="Page title" value={doc.title} onChange={(v) => updateDoc("title", v)} testId="service-title" />
          <Field label="SEO title" value={doc.seo_title} onChange={(v) => updateDoc("seo_title", v)} testId="service-seo-title" />
          <TextArea label="SEO description" value={doc.seo_description} onChange={(v) => updateDoc("seo_description", v)} rows={3} testId="service-seo-desc" />
          <label className="flex items-center gap-2 cursor-pointer select-none">
            <input type="checkbox" checked={!!doc.is_published} onChange={(e) => updateDoc("is_published", e.target.checked)} data-testid="service-published" />
            <span className="text-sm font-medium text-neutral-800">Published (visible on marketing site)</span>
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
        </SectionCard>

        <SectionCard title="Stats strip">
          <StatsEditor items={sections.stats} onChange={(items) => setSections((prev) => ({ ...prev, stats: items }))} />
        </SectionCard>

        <SectionCard title="Services grid heading">
          <TwoCol>
            <Field label="Heading line 1" value={sections.grid.headingLine1} onChange={(v) => patchSection("grid", { headingLine1: v })} />
            <Field label="Heading line 2 (accent)" value={sections.grid.headingLine2} onChange={(v) => patchSection("grid", { headingLine2: v })} />
          </TwoCol>
          <TextArea label="Fallback subtitle (when no service cards)" value={sections.grid.subtitleFallback} onChange={(v) => patchSection("grid", { subtitleFallback: v })} rows={2} />
        </SectionCard>

        <SectionCard title="Service cards">
          <p className="text-xs text-neutral-500 mb-4">
            Cards shown in the grid on /services. Body format: optional <code className="font-mono">[Tag]</code> line, description paragraphs, bullet lines starting with <code className="font-mono">-</code>, and a price line like <code className="font-mono">From $99/day</code>.
          </p>
          <div className="space-y-4">
            {cards.map((card, i) => (
              <div key={card.id ?? `new-${i}`} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
                <div className="flex justify-between items-center gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Card {i + 1}</span>
                  <div className="flex gap-2">
                    <button type="button" className="text-xs font-semibold uppercase text-[#E60000]" disabled={savingCardId != null} onClick={() => saveCard(card, i)}>
                      {savingCardId === (card.id ?? `new-${i}`) ? "Saving…" : card.id ? "Update" : "Create"}
                    </button>
                    <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => deleteCard(card, i)}>Delete</button>
                  </div>
                </div>
                <Field label="Title" value={card.title} onChange={(v) => updateCard(i, { title: v })} />
                <TextArea label="Body" value={card.body} onChange={(v) => updateCard(i, { body: v })} rows={6} />
                <TwoCol>
                  <Field label="Display order" value={String(card.display_order ?? 0)} onChange={(v) => updateCard(i, { display_order: Number(v) || 0 })} />
                  <label className="flex items-center gap-2 cursor-pointer select-none pt-6">
                    <input type="checkbox" checked={card.is_published !== false} onChange={(e) => updateCard(i, { is_published: e.target.checked })} />
                    <span className="text-sm text-neutral-800">Published on website</span>
                  </label>
                </TwoCol>
              </div>
            ))}
          </div>
          <button type="button" className="mt-3 text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={addCard}>
            + Add service card
          </button>
        </SectionCard>

        <SectionCard title="How it works">
          <TwoCol>
            <Field label="Heading line 1" value={sections.process.headingLine1} onChange={(v) => patchSection("process", { headingLine1: v })} />
            <Field label="Heading line 2 (accent)" value={sections.process.headingLine2} onChange={(v) => patchSection("process", { headingLine2: v })} />
          </TwoCol>
          <ProcessEditor steps={sections.process.steps} onChange={(steps) => patchSection("process", { steps })} />
        </SectionCard>

        <SectionCard title="Feature band">
          <FeaturesEditor items={sections.features.items} onChange={(items) => patchSection("features", { items })} />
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
        <button
          type="button"
          onClick={save}
          disabled={saving || !doc.title?.trim()}
          className="bg-[#E60000] hover:bg-[#CC0000] disabled:opacity-50 text-white px-6 py-2.5 text-xs font-semibold uppercase tracking-wider rounded-sm"
          data-testid="save-service-button"
        >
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

function TextArea({ label, value, onChange, rows = 4, testId }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      <textarea
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        rows={rows}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm font-mono text-[13px]"
        data-testid={testId}
      />
    </div>
  );
}

function StatsEditor({ items, onChange }) {
  const list = items?.length ? items : [{ value: "", label: "" }];
  return (
    <div className="space-y-3">
      {list.map((stat, i) => (
        <div key={i} className="grid grid-cols-1 md:grid-cols-[1fr_1fr_auto] gap-3 items-end">
          <Field label={`Stat ${i + 1} value`} value={stat.value} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], value: v }; onChange(n); }} />
          <Field label="Label" value={stat.label} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], label: v }; onChange(n); }} />
          <button type="button" className="text-xs text-neutral-500 hover:text-red-600 pb-2" onClick={() => onChange(list.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => onChange([...list, { value: "", label: "" }])}>
        + Add stat
      </button>
    </div>
  );
}

function ProcessEditor({ steps, onChange }) {
  const list = steps?.length ? steps : [{ num: "", title: "", desc: "" }];
  return (
    <div className="space-y-4">
      {list.map((step, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Step {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => onChange(list.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Field label="Number" value={step.num} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], num: v }; onChange(n); }} />
            <Field label="Title" value={step.title} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], title: v }; onChange(n); }} />
          </div>
          <TextArea label="Description" value={step.desc} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], desc: v }; onChange(n); }} rows={2} />
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => onChange([...list, { num: "", title: "", desc: "" }])}>
        + Add step
      </button>
    </div>
  );
}

function FeaturesEditor({ items, onChange }) {
  const list = items?.length ? items : [{ icon: "shield", title: "", desc: "" }];
  const icons = [
    { value: "shield", label: "Shield" },
    { value: "headphones", label: "Headphones" },
    { value: "wrench", label: "Wrench" },
  ];
  return (
    <div className="space-y-4">
      {list.map((item, i) => (
        <div key={i} className="border border-neutral-200 rounded-sm p-4 space-y-3 bg-neutral-50/50">
          <div className="flex justify-between items-center">
            <span className="text-xs font-semibold uppercase tracking-wider text-neutral-600">Feature {i + 1}</span>
            <button type="button" className="text-xs text-neutral-500 hover:text-red-600" onClick={() => onChange(list.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">Icon</label>
            <select value={item.icon} onChange={(e) => { const n = [...list]; n[i] = { ...n[i], icon: e.target.value }; onChange(n); }} className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm rounded-sm">
              {icons.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <Field label="Title" value={item.title} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], title: v }; onChange(n); }} />
          <TextArea label="Description" value={item.desc} onChange={(v) => { const n = [...list]; n[i] = { ...n[i], desc: v }; onChange(n); }} rows={2} />
        </div>
      ))}
      <button type="button" className="text-xs font-semibold uppercase tracking-wider text-[#E60000]" onClick={() => onChange([...list, { icon: "shield", title: "", desc: "" }])}>
        + Add feature
      </button>
    </div>
  );
}
