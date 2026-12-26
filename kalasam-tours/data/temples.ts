export type TempleDetails = {
  slug: string;
  name: string;
  location: string;
  deity: string;
  history: string;
  significance: string;
  travelInfo: string;
  officialServicesNote: string;
  verified: boolean;
  references: { label: string; url: string }[];
};

const serviceVerificationNote =
  "No current official ritual menu, timings, booking method, ticketing or accessibility details have been verified for this page. Confirm any requested service directly with the temple or its official authority before travel.";

export const temples: TempleDetails[] = [
  {
    slug: "thirukadaiyur",
    name: "Amritaghateswarar Temple, Thirukadaiyur",
    location: "Thirukadaiyur, Mayiladuthurai district, Tamil Nadu",
    deity: "Amritaghateswarar (Shiva) and Abirami (Parvati), as named in local temple tradition.",
    history:
      "Temple-specific historical details and inscriptions require confirmation against a temple or government heritage record before publication.",
    significance:
      "Local tradition associates the temple with Markandeya and Shiva as Kalasamharamurti. The place is also associated with family milestone observances; specific ceremony arrangements are not implied.",
    travelInfo:
      "Thirukadaiyur is in Mayiladuthurai district. Confirm current routes, local transport, temple access and opening information with the relevant authorities for your travel dates.",
    officialServicesNote: serviceVerificationNote,
    verified: false,
    references: [],
  },
  {
    slug: "vaitheeswaran-koil",
    name: "Vaitheeswaran Koil",
    location: "Vaitheeswaran Koil, Mayiladuthurai district, Tamil Nadu",
    deity:
      "Vaidyanathaswamy (Shiva) is the principal deity named in the temple's devotional tradition.",
    history:
      "Temple-specific historical details and inscriptions require confirmation against a temple or government heritage record before publication.",
    significance:
      "Vaitheeswaran Koil is commonly included in the Navagraha pilgrimage grouping and traditionally associated with Angaraka (Mars). This is a devotional association, not a promise of effects.",
    travelInfo:
      "The temple is in Mayiladuthurai district. Confirm current routes, local transport, temple access and opening information with the relevant authorities for your travel dates.",
    officialServicesNote: serviceVerificationNote,
    verified: false,
    references: [],
  },
  {
    slug: "thirunallar",
    name: "Dharbaranyeswarar Temple, Thirunallar",
    location: "Thirunallar, Karaikal district, Puducherry",
    deity:
      "Dharbaranyeswarar (Shiva), with a shrine to Shani (Saturn) in the temple tradition.",
    history:
      "Temple-specific historical details and inscriptions require confirmation against a temple or government heritage record before publication.",
    significance:
      "The temple is commonly included in the Navagraha pilgrimage grouping and is traditionally associated with Shani. Devotional beliefs are not guarantees of outcomes.",
    travelInfo:
      "Thirunallar is in the Union Territory of Puducherry. Confirm routes across state and Union Territory boundaries, temple access and current opening information before travel.",
    officialServicesNote: serviceVerificationNote,
    verified: false,
    references: [],
  },
  {
    slug: "brihadisvara-thanjavur",
    name: "Brihadisvara Temple, Thanjavur",
    location: "Thanjavur, Tamil Nadu",
    deity: "Shiva.",
    history:
      "UNESCO dates construction under Rajaraja I to around 1003–1004 CE and consecration to around 1009–1010 CE. The temple is part of the Great Living Chola Temples World Heritage property.",
    significance:
      "The temple is a major example of Chola architecture and remains a living place of worship. UNESCO describes its monumental vimana, sanctum, murals and sculptural details.",
    travelInfo:
      "The temple is in Thanjavur. Current access, worship timings and travel arrangements should be confirmed with the temple and local transport providers.",
    officialServicesNote: serviceVerificationNote,
    verified: true,
    references: [
      {
        label: "UNESCO: Great Living Chola Temples",
        url: "https://whc.unesco.org/en/list/250/",
      },
      {
        label: "Incredible India: Brihadeeswarar Temple",
        url: "https://www.incredibleindia.gov.in/en/tamil-nadu/thanjavur/brihadeeswarar-temple",
      },
    ],
  },
  {
    slug: "airavatesvara-darasuram",
    name: "Airavatesvara Temple, Darasuram",
    location: "Darasuram, near Kumbakonam, Tamil Nadu",
    deity: "Shiva.",
    history:
      "UNESCO attributes this Great Living Chola Temple to Rajaraja II and describes its richly sculpted architecture.",
    significance:
      "UNESCO notes the temple's chariot-like mandapa, sculpture and Nayanmar reliefs. It is part of the Great Living Chola Temples World Heritage property.",
    travelInfo:
      "The temple is at Darasuram near Kumbakonam. Confirm current access, opening information and local transport for your dates.",
    officialServicesNote: serviceVerificationNote,
    verified: true,
    references: [
      {
        label: "UNESCO: Great Living Chola Temples",
        url: "https://whc.unesco.org/en/list/250/",
      },
      {
        label: "Incredible India: Airavatesvara Temple",
        url: "https://www.incredibleindia.gov.in/en/tamil-nadu/thanjavur/airavatesvara-temple",
      },
    ],
  },
  {
    slug: "gangaikonda-cholapuram-temple",
    name: "Gangaikondacholisvarar Temple",
    location: "Gangaikonda Cholapuram, Ariyalur district, Tamil Nadu",
    deity: "Shiva.",
    history:
      "The temple was built under Rajendra I and is part of the Great Living Chola Temples World Heritage property. The Ariyalur district government connects the temple and city to Rajendra I's reign.",
    significance:
      "The temple is recognized for its Chola architecture and sculpture. UNESCO identifies it as one of the three Great Living Chola Temples.",
    travelInfo:
      "The temple is in Gangaikonda Cholapuram, Ariyalur district. Confirm current access, opening information and transport for your dates.",
    officialServicesNote: serviceVerificationNote,
    verified: true,
    references: [
      {
        label: "UNESCO: Great Living Chola Temples",
        url: "https://whc.unesco.org/en/list/250/",
      },
      {
        label: "Ariyalur district: Gangaikonda Cholapuram",
        url: "https://ariyalur.nic.in/tourist-place/gangaikonda-cholapuram/",
      },
    ],
  },
  {
    slug: "rameswaram",
    name: "Sri Ramanathaswamy Temple, Rameswaram",
    location: "Rameswaram, Ramanathapuram district, Tamil Nadu",
    deity: "Shiva, worshipped as Ramanathaswamy.",
    history:
      "The temple's account connecting Rama and Shiva is a religious tradition. The Incredible India temple page describes the temple's long corridors and theerthams.",
    significance:
      "Rameswaram is an important pilgrimage destination. The Rama–Shiva account is presented as temple tradition, not as independently established history.",
    travelInfo:
      "Tamil Nadu Tourism describes Rameswaram's connection to the mainland by Pamban Bridge. Confirm current transport, temple access and opening information for your dates.",
    officialServicesNote: serviceVerificationNote,
    verified: true,
    references: [
      {
        label: "Tamil Nadu Tourism: Rameswaram",
        url: "https://www.tamilnadutourism.tn.gov.in/destinations/rameswaram",
      },
      {
        label: "Incredible India: Sri Ramanathaswamy Temple",
        url: "https://www.incredibleindia.gov.in/en/tamil-nadu/rameswaram/sri-ramanathaswamy-temple",
      },
    ],
  },
];

export function getTemple(slug: string) {
  return temples.find((temple) => temple.slug === slug);
}
