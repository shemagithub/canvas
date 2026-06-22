/** Default structured content for the public Destinations page (stored as JSON in cms_pages.content). */
export function defaultDestinationsSections() {
  return {
    version: 1,
    hero: {
      eyebrow: "Visit Rwanda",
      titleLine1: "Explore",
      titleLine2: "Destinations",
      subtitle:
        "Curated tourism packages across Rwanda — gorilla trekking, lake retreats, safaris, city culture, and rainforest adventures.",
      primaryButtonText: "View Packages",
      primaryButtonLink: "#packages",
      secondaryButtonText: "Plan with Us",
      secondaryButtonLink: "/contact",
      /** Storage paths (carrental/destinations/hero/…) — shuffled as full-bleed hero backgrounds */
      images: [],
      /** Seconds between hero image transitions (min 3) */
      slideshowSeconds: 6,
    },
    grid: {
      headingLine1: "Rwanda",
      headingLine2: "Packages",
      subtitle:
        "Curated Rwanda packages from our team — transport, guides, and clear per-person pricing. Book online or contact us to customize.",
      subtitleFallback:
        "Packages are being updated. Contact us to plan your Rwanda trip — gorilla trekking, safaris, lake retreats, and more.",
    },
    cta: {
      title: "Need a Custom Itinerary?",
      subtitle: "Tell us your dates, group size, and interests — we will build a Rwanda trip around you.",
      primaryButtonText: "Contact Us",
      primaryButtonLink: "/contact",
      secondaryButtonText: "Rent a Vehicle",
      secondaryButtonLink: "/fleet",
    },
  };
}

export function parseDestinationsSections(raw) {
  const base = defaultDestinationsSections();
  if (!raw?.trim()) return base;
  const trimmed = raw.trim();
  if (trimmed.startsWith("{")) {
    try {
      return mergeDestinationsSections(base, JSON.parse(trimmed));
    } catch {
      /* legacy */
    }
  }
  return base;
}

function mergeDestinationsSections(base, patch) {
  const rawImages = patch.hero?.images;
  const images = Array.isArray(rawImages)
    ? rawImages.map((p) => String(p || "").trim()).filter(Boolean)
    : base.hero.images;
  const slideshowSeconds = Number(patch.hero?.slideshowSeconds) || base.hero.slideshowSeconds || 6;

  return {
    version: 1,
    hero: { ...base.hero, ...(patch.hero || {}), images, slideshowSeconds },
    grid: { ...base.grid, ...(patch.grid || {}) },
    cta: { ...base.cta, ...(patch.cta || {}) },
  };
}

export function serializeDestinationsSections(sections) {
  return JSON.stringify(sections, null, 2);
}
