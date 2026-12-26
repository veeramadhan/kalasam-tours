import type { HomeImage } from "@/types/homepage";

export type SpiritualService = {
  slug: string;
  title: string;
  summary: string;
  enquiryPrompt: string;
  image: HomeImage;
};

export const spiritualServices: SpiritualService[] = [
  {
    slug: "pariharam",
    title: "Pariharam",
    summary:
      "Discuss your temple visit and Pariharam enquiry with our team. Ritual details and availability must be confirmed directly before travel.",
    enquiryPrompt: "Ask about Pariharam",
    image: {
      src: "/images/temple-heritage.webp",
      alt: "Historic South Indian temple architecture",
    },
  },
  {
    slug: "special-pooja",
    title: "Special Pooja",
    summary:
      "Share the temple and occasion you have in mind. Any pooja arrangements are subject to confirmation with the relevant temple.",
    enquiryPrompt: "Ask about a Special Pooja",
    image: {
      src: "/images/living-traditions-v2.webp",
      alt: "Traditional lamps and flower offerings in a temple setting",
    },
  },
  {
    slug: "archana-abhishekam-sankalpam",
    title: "Archana, Abhishekam & Sankalpam",
    summary:
      "Tell us which observance you would like to enquire about. Specific rituals, eligibility and timings are not guaranteed and need direct confirmation.",
    enquiryPrompt: "Ask about a temple observance",
    image: {
      src: "/images/ancient-architecture.webp",
      alt: "Intricate carvings and stone pillars at a South Indian temple",
    },
  },
  {
    slug: "family-religious-ceremonies",
    title: "Family Religious Ceremonies",
    summary:
      "Discuss your family occasion, temple preference and travel needs. Ceremony scope and arrangements need to be agreed and confirmed individually.",
    enquiryPrompt: "Ask about a family ceremony",
    image: {
      src: "/images/family-ceremony.webp",
      alt: "A family gathering for a traditional South Indian ceremony",
    },
  },
  {
    slug: "temple-concierge-assistance",
    title: "Temple Concierge Assistance",
    summary:
      "Share your temple plans and questions with our team. Any coordination, access or assistance depends on location, availability and confirmation.",
    enquiryPrompt: "Ask about temple assistance",
    image: {
      src: "/images/temple-towns.webp",
      alt: "A temple town street leading toward a South Indian gopuram",
    },
  },
];
