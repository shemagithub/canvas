/** Default structured content for the public About page (stored as JSON in cms_pages.content). */
export function defaultAboutSections() {
  return {
    version: 1,
    hero: {
      titleLine1: "Travel &",
      titleLine2: "Hospitality",
      subtitle:
        "We combine reliable car rental with guest-first service — built for tourists, families, and hosts who need vehicles that feel welcoming, not transactional.",
      imagePath: "",
    },
    genesis: {
      heading: "The Genesis of",
      headingHighlight: "Canvas Tours",
      paragraphs: [
        "Most rentals feel like paperwork. We built Canvas Tours for people who travel to connect — with places, with family, with celebrations, and with the outdoors.",
        "Whether you are planning a coastal road trip, a picnic in the hills, a hotel transfer, or transport for visiting guests, every vehicle is chosen for comfort, cleanliness, and the kind of trip you actually want to take.",
      ],
    },
    workshop: {
      titleLine1: "Guest-Ready",
      titleLine2: "Every Time",
      paragraphs: [
        "Our team prepares each vehicle like a hospitality suite on wheels — safety checks, interior care, and luggage-friendly setups before every pickup.",
        "From family SUVs to executive sedans, nothing leaves until it meets our guest-ready standard. Your trip deserves a car that feels cared for.",
      ],
      stat1Value: "140+",
      stat1Label: "Point Inspection",
      stat2Value: "100%",
      stat2Label: "Guest-Ready Handover",
      imagePath: "",
    },
    timeline: {
      heading: "Our",
      headingHighlight: "Trajectory",
      items: [
        { year: "2018", title: "The Beginning", desc: "Launched with a small fleet focused on weekend getaways and local tour support." },
        { year: "2020", title: "Tourism & Events", desc: "Expanded into airport transfers, picnic packages, and vehicles for hospitality partners." },
        { year: "2022", title: "Guest Experience Hub", desc: "Opened a dedicated preparation center for inspections, cleaning, and trip-ready handovers." },
        { year: "2024", title: "Regional Network", desc: "Added city and resort pickup points so travelers can start journeys closer to where they stay." },
      ],
    },
    team: {
      titleLine1: "People Behind",
      titleLine2: "Your Trip",
      subtitle:
        "Hospitality specialists, travel coordinators, and fleet experts united by one goal — make every rental feel effortless.",
    },
    values: {
      heading: "The",
      headingHighlight: "Code",
      subtitle:
        "The principles that dictate every decision we make, every car we buy, and every client we serve.",
      items: [
        { icon: "compass", title: "Warm Welcome", desc: "Clear communication, flexible pickup, and support that feels like a concierge desk — not a counter." },
        { icon: "users", title: "Trip-Ready Fleet", desc: "Vehicles maintained for comfort on long drives, group seating, and real-world tourism needs." },
        { icon: "shield", title: "Trusted Discretion", desc: "Ideal for private celebrations, VIP guests, and hospitality partners who expect professionalism." },
      ],
    },
    cta: {
      title: "Start Your Next Journey",
      buttonText: "Reserve a Vehicle",
      buttonLink: "/fleet",
    },
  };
}

export function parseAboutSections(raw) {
  const base = defaultAboutSections();
  if (!raw?.trim()) return base;
  const trimmed = raw.trim();
  if (trimmed.startsWith("{")) {
    try {
      const parsed = JSON.parse(trimmed);
      return mergeAboutSections(base, parsed);
    } catch {
      /* legacy */
    }
  }
  const plain = trimmed.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  if (plain) {
    return {
      ...base,
      genesis: { ...base.genesis, paragraphs: [plain, ...base.genesis.paragraphs].slice(0, 6) },
    };
  }
  return base;
}

function mergeAboutSections(base, patch) {
  const hero = { ...base.hero, ...(patch.hero || {}) };
  const genesis = {
    ...base.genesis,
    ...(patch.genesis || {}),
    paragraphs:
      Array.isArray(patch.genesis?.paragraphs) && patch.genesis.paragraphs.length
        ? patch.genesis.paragraphs.filter((p) => typeof p === "string" && p.trim())
        : base.genesis.paragraphs,
  };
  const workshop = {
    ...base.workshop,
    ...(patch.workshop || {}),
    paragraphs:
      Array.isArray(patch.workshop?.paragraphs) && patch.workshop.paragraphs.length
        ? patch.workshop.paragraphs.filter((p) => typeof p === "string" && p.trim())
        : base.workshop.paragraphs,
  };
  const timelineItems =
    Array.isArray(patch.timeline?.items) && patch.timeline.items.length
      ? patch.timeline.items
          .map((t) => ({
            year: String(t?.year ?? ""),
            title: String(t?.title ?? ""),
            desc: String(t?.desc ?? ""),
          }))
          .filter((t) => t.year || t.title || t.desc)
      : base.timeline.items;
  const valueItems =
    Array.isArray(patch.values?.items) && patch.values.items.length
      ? patch.values.items
          .map((v) => ({
            icon: v?.icon === "users" || v?.icon === "shield" ? v.icon : "compass",
            title: String(v?.title ?? ""),
            desc: String(v?.desc ?? ""),
          }))
          .filter((v) => v.title || v.desc)
      : base.values.items;

  return {
    version: 1,
    hero,
    genesis,
    workshop,
    timeline: { ...base.timeline, ...(patch.timeline || {}), items: timelineItems },
    team: { ...base.team, ...(patch.team || {}) },
    values: { ...base.values, ...(patch.values || {}), items: valueItems },
    cta: { ...base.cta, ...(patch.cta || {}) },
  };
}

export function serializeAboutSections(sections) {
  return JSON.stringify(sections, null, 2);
}
