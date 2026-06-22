/** Default structured content for the public Services page (stored as JSON in cms_pages.content). */
export function defaultServicesSections() {
  return {
    version: 1,
    hero: {
      eyebrow: "Full Spectrum Coverage",
      titleLine1: "Our",
      titleLine2: "Services",
      subtitle:
        "Tourism rentals, picnic day trips, airport transfers, group hospitality, and long-stay travel — tailored to how you actually move.",
      primaryButtonText: "Browse Fleet",
      primaryButtonLink: "/fleet",
      secondaryButtonText: "Talk to Concierge",
      secondaryButtonLink: "/contact",
    },
    grid: {
      headingLine1: "What We",
      headingLine2: "Deliver",
      subtitleFallback:
        "Rental and hospitality services for tourism, day trips, events, and comfortable group travel.",
    },
    stats: [
      { value: "150+", label: "Tour-Ready Vehicles" },
      { value: "9", label: "Pickup Locations" },
      { value: "24/7", label: "Guest Support" },
      { value: "4.9★", label: "Guest Rating" },
    ],
    process: {
      headingLine1: "How It",
      headingLine2: "Works",
      steps: [
        { num: "01", title: "Choose Your Vehicle", desc: "Browse by group size, luggage, or trip type — weekend escape, picnic day, or extended tour." },
        { num: "02", title: "Set Your Itinerary", desc: "Pick dates, pickup branch, and optional add-ons like chauffeur or hotel delivery." },
        { num: "03", title: "We Prepare & Deliver", desc: "Your vehicle is inspected, cleaned, and ready at your branch or agreed meeting point on time." },
        { num: "04", title: "Enjoy the Journey", desc: "Explore, celebrate, or host — we handle returns and support so your trip stays stress-free." },
      ],
    },
    features: {
      items: [
        { icon: "shield", title: "Travel Insurance Options", desc: "Coverage choices for leisure trips, events, and hospitality bookings — explained clearly before you pay." },
        { icon: "headphones", title: "24/7 Guest Desk", desc: "Real people for pickup changes, route questions, and on-trip support — any hour, any timezone we serve." },
        { icon: "wrench", title: "Roadside Assistance", desc: "If something happens on a picnic run or long tour, we coordinate help or a replacement quickly." },
      ],
    },
    cta: {
      title: "Plan Your Next Trip?",
      subtitle:
        "Tell us about your tour, picnic, or hospitality needs — we will recommend the right vehicle and service.",
      primaryButtonText: "Book Now",
      primaryButtonLink: "/booking",
      secondaryButtonText: "Contact Concierge",
      secondaryButtonLink: "/contact",
    },
  };
}

export function parseServicesSections(raw) {
  const base = defaultServicesSections();
  if (!raw?.trim()) return base;
  const trimmed = raw.trim();
  if (trimmed.startsWith("{")) {
    try {
      return mergeServicesSections(base, JSON.parse(trimmed));
    } catch {
      /* legacy */
    }
  }
  return base;
}

function mergeServicesSections(base, patch) {
  const stats =
    Array.isArray(patch.stats) && patch.stats.length
      ? patch.stats.map((s) => ({ value: String(s?.value ?? ""), label: String(s?.label ?? "") })).filter((s) => s.value || s.label)
      : base.stats;
  const steps =
    Array.isArray(patch.process?.steps) && patch.process.steps.length
      ? patch.process.steps.map((s) => ({ num: String(s?.num ?? ""), title: String(s?.title ?? ""), desc: String(s?.desc ?? "") })).filter((s) => s.title || s.desc)
      : base.process.steps;
  const featureItems =
    Array.isArray(patch.features?.items) && patch.features.items.length
      ? patch.features.items
          .map((f) => ({
            icon: f?.icon === "headphones" || f?.icon === "wrench" ? f.icon : "shield",
            title: String(f?.title ?? ""),
            desc: String(f?.desc ?? ""),
          }))
          .filter((f) => f.title || f.desc)
      : base.features.items;

  return {
    version: 1,
    hero: { ...base.hero, ...(patch.hero || {}) },
    grid: { ...base.grid, ...(patch.grid || {}) },
    stats,
    process: { ...base.process, ...(patch.process || {}), steps },
    features: { items: featureItems },
    cta: { ...base.cta, ...(patch.cta || {}) },
  };
}

export function serializeServicesSections(sections) {
  return JSON.stringify(sections, null, 2);
}
