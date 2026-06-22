/** Default structured content for marketing site pages (JSON in cms_pages.content). */

function mergeStrings(fallback, value) {
  if (typeof value === "string" && value.trim()) return value;
  return fallback;
}

function parseJsonSections(raw, defaults, merge) {
  const base = defaults();
  if (!raw?.trim()) return base;
  const trimmed = raw.trim();
  if (!trimmed.startsWith("{")) return base;
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed && typeof parsed === "object") return merge(base, parsed);
  } catch {
    /* use defaults */
  }
  return base;
}

export function serializeSections(sections) {
  return JSON.stringify(sections, null, 2);
}

export function defaultHomeSections() {
  return {
    version: 1,
    hero: {
      titleLine1: "Your Journey",
      titleLine2: "Starts Here",
      subtitle:
        "Rent the right vehicle for road trips, scenic tours, picnics, hotel transfers, and family getaways — with hospitality-grade service from pickup to return.",
      primaryCta: "Plan Your Trip",
      primaryLink: "/booking",
      secondaryCta: "Browse Vehicles",
      secondaryLink: "/fleet",
      searchCta: "Find a Vehicle",
    },
    standard: {
      titleLine1: "The",
      titleLine2: "Canvas Tours",
      titleLine3: "Standard",
      subtitle:
        "Tourism-ready rentals with clear pricing, flexible pickup, and a team that treats every trip like a guest experience.",
      features: [
        {
          title: "Easy Trip Booking",
          desc: "Reserve online for weekends away, airport runs, picnic days, or multi-day tours — confirmation in minutes.",
        },
        {
          title: "Guest Peace of Mind",
          desc: "Comprehensive coverage options and 24/7 support so you can focus on the experience, not the paperwork.",
        },
        {
          title: "Comfort-First Fleet",
          desc: "Sedans, SUVs, and spacious vehicles chosen for passengers, luggage, and long scenic drives — cleaned before every handover.",
        },
      ],
    },
    fleet: {
      titleLine1: "Vehicles for",
      titleLine2: "Every Occasion",
      subtitle:
        "From city breaks and coastal drives to group outings and hospitality transfers — find the right fit for your plans.",
      linkText: "View All Vehicles",
    },
    testimonials: {
      titleLine1: "Loved by",
      titleLine2: "Travelers",
      subtitle:
        "Stories from guests who rented for holidays, events, picnics, and business hospitality trips.",
      ratingLabel: "4.9 / 2,400+ trips",
    },
    cta: {
      title: "Ready for Your Next Getaway?",
      subtitle:
        "Tell us your dates and destination vibe — we'll match you with a vehicle and a smooth pickup experience.",
      buttonText: "Start a Reservation",
      buttonLink: "/booking",
    },
  };
}

function mergeHome(base, patch) {
  const features =
    Array.isArray(patch.standard?.features) && patch.standard.features.length
      ? patch.standard.features.filter((f) => f?.title || f?.desc)
      : base.standard.features;
  return {
    version: 1,
    hero: { ...base.hero, ...(patch.hero || {}) },
    standard: { ...base.standard, ...(patch.standard || {}), features },
    fleet: { ...base.fleet, ...(patch.fleet || {}) },
    testimonials: { ...base.testimonials, ...(patch.testimonials || {}) },
    cta: { ...base.cta, ...(patch.cta || {}) },
  };
}

export function parseHomeSections(raw) {
  return parseJsonSections(raw, defaultHomeSections, mergeHome);
}

export function defaultFleetSections() {
  return {
    version: 1,
    titleLine1: "Our",
    titleLine2: "Fleet",
    subtitle:
      "Choose a vehicle for your trip — family SUVs, comfortable sedans, and options for group travel, tours, and event hospitality.",
    filtersLabel: "Filters",
    categoryAllLabel: "All",
    emptyMessage: "No vehicles found in this category.",
    loadingLabel: "Loading fleet…",
    detailsButton: "Details",
    reserveButton: "Reserve",
  };
}

export function parseFleetSections(raw) {
  return parseJsonSections(raw, defaultFleetSections, (base, patch) => ({
    version: 1,
    titleLine1: mergeStrings(base.titleLine1, patch.titleLine1),
    titleLine2: mergeStrings(base.titleLine2, patch.titleLine2),
    subtitle: mergeStrings(base.subtitle, patch.subtitle),
    filtersLabel: mergeStrings(base.filtersLabel, patch.filtersLabel),
    categoryAllLabel: mergeStrings(base.categoryAllLabel, patch.categoryAllLabel),
    emptyMessage: mergeStrings(base.emptyMessage, patch.emptyMessage),
    loadingLabel: mergeStrings(base.loadingLabel, patch.loadingLabel),
    detailsButton: mergeStrings(base.detailsButton, patch.detailsButton),
    reserveButton: mergeStrings(base.reserveButton, patch.reserveButton),
  }));
}

export function defaultContactSections() {
  return {
    version: 1,
    titleLine1: "Get in",
    titleLine2: "Touch",
    subtitle:
      "Questions about a road trip, picnic rental, group booking, or hospitality transfer? Our team is here to help.",
  };
}

export function parseContactSections(raw) {
  return parseJsonSections(raw, defaultContactSections, (base, patch) => ({
    version: 1,
    titleLine1: mergeStrings(base.titleLine1, patch.titleLine1),
    titleLine2: mergeStrings(base.titleLine2, patch.titleLine2),
    subtitle: mergeStrings(base.subtitle, patch.subtitle),
  }));
}

export function defaultBookingSections() {
  return {
    version: 1,
    titleLine1: "Plan Your",
    titleLine2: "Reservation",
    subtitle:
      "Share your travel dates, pickup location, and guest details — our team will confirm your rental shortly.",
    guestSection: "Guest Details",
    confirmedMessage:
      "Thank you. We have your request and will contact you to confirm pickup details and vehicle availability.",
  };
}

export function parseBookingSections(raw) {
  return parseJsonSections(raw, defaultBookingSections, (base, patch) => ({
    version: 1,
    titleLine1: mergeStrings(base.titleLine1, patch.titleLine1),
    titleLine2: mergeStrings(base.titleLine2, patch.titleLine2),
    subtitle: mergeStrings(base.subtitle, patch.subtitle),
    guestSection: mergeStrings(base.guestSection, patch.guestSection),
    confirmedMessage: mergeStrings(base.confirmedMessage, patch.confirmedMessage),
  }));
}

export function defaultBlogSections() {
  return {
    version: 1,
    title: "The",
    titleAccent: "Apex Journal",
    subtitle: "Thoughts, stories, and travel inspiration from the road.",
    searchPlaceholder: "Search articles…",
    emptyMessage: "No articles found",
    clearFiltersText: "Clear filters",
    loadingLabel: "Loading articles…",
    backToBlogText: "Back to Journal",
    continueReadingTitle: "Continue Reading",
    readArticleText: "Read Article",
    readMoreText: "Read More",
  };
}

export function parseBlogSections(raw) {
  return parseJsonSections(raw, defaultBlogSections, (base, patch) => ({
    version: 1,
    title: mergeStrings(base.title, patch.title),
    titleAccent: mergeStrings(base.titleAccent, patch.titleAccent),
    subtitle: mergeStrings(base.subtitle, patch.subtitle),
    searchPlaceholder: mergeStrings(base.searchPlaceholder, patch.searchPlaceholder),
    emptyMessage: mergeStrings(base.emptyMessage, patch.emptyMessage),
    clearFiltersText: mergeStrings(base.clearFiltersText, patch.clearFiltersText),
    loadingLabel: mergeStrings(base.loadingLabel, patch.loadingLabel),
    backToBlogText: mergeStrings(base.backToBlogText, patch.backToBlogText),
    continueReadingTitle: mergeStrings(base.continueReadingTitle, patch.continueReadingTitle),
    readArticleText: mergeStrings(base.readArticleText, patch.readArticleText),
    readMoreText: mergeStrings(base.readMoreText, patch.readMoreText),
  }));
}

export function defaultChatSections() {
  return {
    version: 1,
    greeting:
      "Welcome! I'm your travel concierge. Ask about vehicles, picnic trips, airport pickup, or group rentals.",
    quickReplies: ["View vehicles", "Trip packages", "Airport pickup", "Group & events"],
    responses: {
      "view vehicles":
        "We offer sedans, SUVs, and spacious options for families, tours, and group outings. Visit our Fleet page or tell me your trip type and dates.",
      "trip packages":
        "Daily and weekly rentals for road trips, scenic tours, and picnic days — rates include insurance options and guest support. Want a quote for specific dates?",
      "airport pickup":
        "We provide airport and hotel transfers with flight tracking and meet-and-greet options at major hubs. Which airport and arrival time?",
      "group & events":
        "Perfect for weddings, corporate hospitality, and group picnics. We can arrange multiple vehicles or chauffeur support — share your guest count and dates.",
      default:
        "Happy to help plan your trip. Choose a topic below or tell me your dates and destination — I'll point you to the right vehicle and service.",
    },
  };
}

export function parseChatSections(raw) {
  return parseJsonSections(raw, defaultChatSections, (base, patch) => ({
    version: 1,
    greeting: mergeStrings(base.greeting, patch.greeting),
    quickReplies:
      Array.isArray(patch.quickReplies) && patch.quickReplies.length
        ? patch.quickReplies.filter((s) => typeof s === "string" && s.trim())
        : base.quickReplies,
    responses: { ...base.responses, ...(patch.responses || {}) },
  }));
}

export function defaultSiteMeta() {
  return {
    version: 1,
    title: "Canvas Tours — Car Rental for Tours, Trips & Getaways",
    description:
      "Canvas Tours — comfortable vehicle rentals for road trips, tourism, picnics, hospitality stays, and group outings.",
    keywords:
      "Canvas Tours Africa, Rwanda car rental, rent a car Rwanda, Kigali car hire, Rwanda safari, gorilla trekking, Akagera, Lake Kivu, Rwanda tour packages",
  };
}

export function parseSiteMeta(raw) {
  return parseJsonSections(raw, defaultSiteMeta, (base, patch) => ({
    version: 1,
    title: mergeStrings(base.title, patch.title),
    description: mergeStrings(base.description, patch.description),
    keywords: mergeStrings(base.keywords ?? "", patch.keywords) || undefined,
  }));
}

export const MARKETING_PAGE_TABS = [
  {
    id: "home",
    label: "Home",
    title: "Home page",
    description: "Hero, standards, fleet teaser, testimonials, and CTA on the marketing homepage.",
    defaults: defaultHomeSections,
    parse: parseHomeSections,
  },
  {
    id: "contact",
    label: "Contact",
    title: "Contact page",
    description: "Headline and subtitle on /contact. Address and phone come from Company profile.",
    defaults: defaultContactSections,
    parse: parseContactSections,
  },
  {
    id: "booking",
    label: "Booking",
    title: "Booking page",
    description: "Reservation flow copy on /booking.",
    defaults: defaultBookingSections,
    parse: parseBookingSections,
  },
  {
    id: "chat",
    label: "Chat bot",
    title: "Chat concierge",
    description: "Floating chat widget greeting, quick replies, and auto-responses.",
    defaults: defaultChatSections,
    parse: parseChatSections,
  },
  {
    id: "site_meta",
    label: "Site meta",
    title: "Site title & description",
    description: "Browser tab title, meta description, and keywords for SEO.",
    defaults: defaultSiteMeta,
    parse: parseSiteMeta,
  },
];
