import { useEffect, useState } from "react";
import api from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import ImageUploadField from "@/components/cms/ImageUploadField";
import { toast } from "sonner";
import { useBranding } from "@/contexts/BrandingContext";
import { currencyFieldSuffix } from "@/lib/formatMoney";

export default function Settings() {
  const { refreshBranding } = useBranding();
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.get("/settings").then(({ data }) => setSettings(data));
  }, []);

  const update = (k, v) => setSettings({ ...settings, [k]: v });

  const save = async () => {
    setSaving(true);
    try {
      const payload = { ...settings, currency: "USD" };
      delete payload.id;
      delete payload.updated_at;
      if (!String(payload.smtp_password || "").trim()) {
        delete payload.smtp_password;
      }
      await api.put("/settings", payload);
      await refreshBranding();
      toast.success("Settings saved");
    } catch {
      toast.error("Failed to save");
    } finally {
      setSaving(false);
    }
  };

  if (!settings) return <div className="text-xs text-neutral-500 font-mono">Loading...</div>;

  const suffix = currencyFieldSuffix("USD");

  return (
    <div data-testid="settings-page">
      <PageHeader title="Settings" description="Company branding, rental policies, and integrations — saved values appear across the admin app." />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Section title="Company Info">
          <Field label="Company Name" value={settings.company_name} onChange={(v) => update("company_name", v)} testId="setting-company-name" />

          <ImageUploadField
            label="Logo"
            value={settings.logo_url || ""}
            onChange={(v) => update("logo_url", v)}
            uploadFolder="branding"
            uploadLabel="Upload logo"
            testId="setting-logo"
            hint="PNG, JPEG, WebP or GIF — max 10 MB. Used on login and in the sidebar. Upload or paste a hosted image URL."
          />

          <Field label="Timezone" value={settings.timezone} onChange={(v) => update("timezone", v)} testId="setting-timezone" />
          <Field label="Language" value={settings.language} onChange={(v) => update("language", v)} testId="setting-language" />
        </Section>

        <Section title="Rental Policies">
          <Field label="Deposit Rule" value={settings.deposit_rule} onChange={(v) => update("deposit_rule", v)} testId="setting-deposit" />
          <Field
            label={`Late Return Charge / hr ${suffix}`}
            type="number"
            value={settings.late_return_charge_per_hour}
            onChange={(v) => update("late_return_charge_per_hour", Number(v))}
            testId="setting-late-charge"
          />
          <Field label="Fuel Policy" value={settings.fuel_policy} onChange={(v) => update("fuel_policy", v)} testId="setting-fuel" />
        </Section>

        <Section title="Contact & address (public site)">
          <p className="text-xs text-neutral-500 -mt-1">
            Shown in the marketing site footer and contact blocks. Saved with other settings.
          </p>
          <Field label="Public phone" value={settings.company_phone || ""} onChange={(v) => update("company_phone", v)} testId="setting-company-phone" hint="E.g. +1 555 123 4567" />
          <Field label="Public email" value={settings.company_email || ""} onChange={(v) => update("company_email", v)} testId="setting-company-email" />
          <Field label="Website URL" value={settings.website_url || ""} onChange={(v) => update("website_url", v)} testId="setting-website-url" hint="https://… or domain only" />
          <Field label="Address line 1" value={settings.address_line1 || ""} onChange={(v) => update("address_line1", v)} testId="setting-address1" />
          <Field label="Address line 2" value={settings.address_line2 || ""} onChange={(v) => update("address_line2", v)} testId="setting-address2" />
          <Field label="City" value={settings.city || ""} onChange={(v) => update("city", v)} testId="setting-city" />
          <Field label="State / region" value={settings.state_region || ""} onChange={(v) => update("state_region", v)} testId="setting-region" />
          <Field label="Postal code" value={settings.postal_code || ""} onChange={(v) => update("postal_code", v)} testId="setting-postal" />
          <Field label="Country" value={settings.country || ""} onChange={(v) => update("country", v)} testId="setting-country" />
        </Section>

        <Section title="Marketing footer (CanvasTours)">
          <p className="text-xs text-neutral-500 -mt-1">
            Tagline, description, hours, social links, and copyright line below the footer grid.
          </p>
          <Field label="Footer tagline (script line under logo)" value={settings.footer_tagline || ""} onChange={(v) => update("footer_tagline", v)} testId="setting-footer-tagline" />
          <TextAreaField label="Footer description (main blurb)" value={settings.footer_description || ""} onChange={(v) => update("footer_description", v)} testId="setting-footer-desc" rows={4} />
          <TextAreaField label="Business hours (one or more lines)" value={settings.business_hours_text || ""} onChange={(v) => update("business_hours_text", v)} testId="setting-business-hours" rows={3} />
          <Field label="Footer credit line (bottom bar, right side)" value={settings.footer_credit_line || ""} onChange={(v) => update("footer_credit_line", v)} testId="setting-footer-credit" hint="Leave empty to use a short default line." />
          <Field label="Facebook URL" value={settings.social_facebook_url || ""} onChange={(v) => update("social_facebook_url", v)} testId="setting-social-fb" />
          <Field label="Instagram URL" value={settings.social_instagram_url || ""} onChange={(v) => update("social_instagram_url", v)} testId="setting-social-ig" />
          <Field label="TikTok URL" value={settings.social_tiktok_url || ""} onChange={(v) => update("social_tiktok_url", v)} testId="setting-social-tiktok" hint="e.g. https://www.tiktok.com/@yourbrand" />
          <Field label="X (Twitter) URL" value={settings.social_twitter_url || ""} onChange={(v) => update("social_twitter_url", v)} testId="setting-social-tw" />
          <Field label="LinkedIn URL" value={settings.social_linkedin_url || ""} onChange={(v) => update("social_linkedin_url", v)} testId="setting-social-li" />
          <Field label="YouTube URL" value={settings.social_youtube_url || ""} onChange={(v) => update("social_youtube_url", v)} testId="setting-social-yt" />
          <Field label="WhatsApp URL" value={settings.social_whatsapp_url || ""} onChange={(v) => update("social_whatsapp_url", v)} testId="setting-social-wa" hint="e.g. https://wa.me/15551234567" />
        </Section>

        <Section title="Integrations">
          <p className="text-xs text-neutral-500 -mt-1">
            Used for booking status emails to guests. Hostname only (no https://). Port 465 uses SSL.
            Env fallback: SMTP_HOST, SMTP_PORT, SMTP_SECURE, SMTP_USER, SMTP_PASS.
          </p>
          <Field label="SMTP Host" value={settings.smtp_host || ""} onChange={(v) => update("smtp_host", v)} testId="setting-smtp-host" hint="e.g. server372.web-hosting.com" />
          <Field label="SMTP Port" type="number" value={settings.smtp_port ?? 465} onChange={(v) => update("smtp_port", Number(v) || 465)} testId="setting-smtp-port" />
          <div>
            <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">SMTP SSL (port 465)</label>
            <label className="inline-flex items-center gap-2 text-sm text-neutral-800 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.smtp_secure !== false}
                onChange={(e) => update("smtp_secure", e.target.checked)}
                className="accent-[#E60000]"
                data-testid="setting-smtp-secure"
              />
              Use SSL / SMTP_SECURE
            </label>
          </div>
          <Field label="SMTP User" value={settings.smtp_user || ""} onChange={(v) => update("smtp_user", v)} testId="setting-smtp-user" />
          <Field label="SMTP Password" type="password" value={settings.smtp_password || ""} onChange={(v) => update("smtp_password", v)} testId="setting-smtp-password" hint="Leave blank to keep unchanged when saving other settings." />
          <Field label="Payment Gateway" value={settings.payment_gateway} onChange={(v) => update("payment_gateway", v)} testId="setting-gateway" />
          <Field label="SMS Provider" value={settings.sms_provider} onChange={(v) => update("sms_provider", v)} testId="setting-sms" />
        </Section>
      </div>

      <div className="mt-6 flex justify-end">
        <button
          onClick={save}
          disabled={saving}
          className="bg-[#E60000] hover:bg-[#CC0000] disabled:opacity-50 text-white px-6 py-2.5 text-xs font-semibold uppercase tracking-wider rounded-sm"
          data-testid="save-settings-button"
        >
          {saving ? "Saving..." : "Save Settings"}
        </button>
      </div>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <div className="sharp-card p-5 space-y-4">
      <div className="font-display font-bold text-lg tracking-tight border-b border-neutral-200 pb-3">{title}</div>
      {children}
    </div>
  );
}

function Field({ label, value, onChange, type = "text", testId, hint }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      {hint ? <p className="text-xs text-neutral-500 mb-1.5">{hint}</p> : null}
      <input
        type={type}
        value={value ?? ""}
        onChange={(e) => onChange(type === "number" ? Number(e.target.value) : e.target.value)}
        className="w-full bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
        data-testid={testId}
      />
    </div>
  );
}

function TextAreaField({ label, value, onChange, testId, hint, rows = 4 }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 font-semibold block mb-1.5">{label}</label>
      {hint ? <p className="text-xs text-neutral-500 mb-1.5">{hint}</p> : null}
      <textarea
        rows={rows}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="w-full min-h-[4.5rem] resize-y bg-white border border-neutral-300 px-3 py-2 text-sm focus:outline-none focus:border-[#E60000] rounded-sm"
        data-testid={testId}
      />
    </div>
  );
}
