export type TempleReference = {
  slug: string;
  name: string;
  location: string;
};

export type TempleCircuit = {
  slug: string;
  title: string;
  description: string;
  temples: TempleReference[];
  planningNote: string;
};

export const templeCircuits: TempleCircuit[] = [
  {
    slug: "navagraha-temples",
    title: "Navagraha Temples",
    description:
      "A commonly followed pilgrimage grouping of nine planetary temples in the Kaveri delta region. Temple names and planetary associations are traditional and should be confirmed with the relevant temple administration.",
    planningNote:
      "Route order, duration, transport and temple timings should be confirmed for your dates.",
    temples: [
      { slug: "suryanar-kovil", name: "Suryanar Kovil", location: "Thanjavur district" },
      { slug: "thingalur-kailasanathar", name: "Kailasanathar Temple", location: "Thingalur, Thanjavur district" },
      { slug: "vaitheeswaran-koil", name: "Vaitheeswaran Koil", location: "Vaitheeswaran Koil, Mayiladuthurai district" },
      { slug: "thiruvenkadu-swetharanyeswarar", name: "Swetharanyeswarar Temple", location: "Thiruvenkadu, Mayiladuthurai district" },
      { slug: "alangudi-apatsahayeswarar", name: "Apatsahayeswarar Temple", location: "Alangudi, Tiruvarur district" },
      { slug: "kanjanur-agniswarar", name: "Agniswarar Temple", location: "Kanjanur, Thanjavur district" },
      { slug: "thirunallar", name: "Dharbaranyeswarar Temple", location: "Thirunallar, Karaikal district, Puducherry" },
      { slug: "thirunageswaram-naganathaswamy", name: "Naganathaswamy Temple", location: "Thirunageswaram, Thanjavur district" },
      { slug: "keezhaperumpallam-naganathar", name: "Naganathar Temple", location: "Keezhaperumpallam, Mayiladuthurai district" },
    ],
  },
  {
    slug: "pancha-bhoota-sthalangal",
    title: "Pancha Bhoota Sthalangal",
    description:
      "Five Shiva temples traditionally associated with the elements: earth, water, fire, air and space.",
    planningNote:
      "These temples span multiple locations, including Sri Kalahasti in Andhra Pradesh. Confirm route, travel days and temple access before booking.",
    temples: [
      { slug: "ekambareswarar-kanchipuram", name: "Ekambareswarar Temple", location: "Kanchipuram, Tamil Nadu" },
      { slug: "jambukeswarar-thiruvanaikaval", name: "Jambukeswarar Temple", location: "Thiruvanaikaval, Tiruchirappalli, Tamil Nadu" },
      { slug: "arunachaleswarar-tiruvannamalai", name: "Arunachaleswarar Temple", location: "Tiruvannamalai, Tamil Nadu" },
      { slug: "sri-kalahasteeswara-kalahasti", name: "Srikalahasteeswara Temple", location: "Srikalahasti, Tirupati district, Andhra Pradesh" },
      { slug: "nataraja-chidambaram", name: "Nataraja Temple", location: "Chidambaram, Cuddalore district, Tamil Nadu" },
    ],
  },
  {
    slug: "arupadai-veedu",
    title: "Arupadai Veedu",
    description:
      "The six revered abodes of Murugan in Tamil Nadu, brought together as a pilgrimage.",
    planningNote:
      "Travel sequence and duration depend on your starting point, dates and preferred pace.",
    temples: [
      { slug: "thiruparankundram-murugan", name: "Subramaniya Swamy Temple", location: "Tirupparankunram, Madurai district" },
      { slug: "tiruchendur-subramaniya", name: "Subramaniya Swamy Temple", location: "Tiruchendur, Thoothukudi district" },
      { slug: "palani-dhandayuthapani", name: "Dhandayuthapani Swamy Temple", location: "Palani, Dindigul district" },
      { slug: "swamimalai-swaminathaswamy", name: "Swaminatha Swamy Temple", location: "Swamimalai, Thanjavur district" },
      { slug: "tiruttani-subramanya", name: "Subramaniya Swamy Temple", location: "Tiruttani, Tiruvallur district" },
      { slug: "pazhamudircholai-murugan", name: "Solaimalai Murugan Temple", location: "Pazhamudircholai, Madurai district" },
    ],
  },
  {
    slug: "chola-temple-circuit",
    title: "Chola Temple Circuit",
    description:
      "Explore major Chola-era temple architecture around Thanjavur and the Kaveri delta.",
    planningNote:
      "The stops below are a starting point for planning; itinerary, travel time and access should be confirmed.",
    temples: [
      { slug: "brihadisvara-thanjavur", name: "Brihadisvara Temple", location: "Thanjavur, Tamil Nadu" },
      { slug: "airavatesvara-darasuram", name: "Airavatesvara Temple", location: "Darasuram, near Kumbakonam, Tamil Nadu" },
      { slug: "gangaikonda-cholapuram-temple", name: "Gangaikondacholisvaram Temple", location: "Gangaikonda Cholapuram, Ariyalur district, Tamil Nadu" },
    ],
  },
  {
    slug: "rameswaram-pilgrimage",
    title: "Rameswaram Pilgrimage",
    description:
      "Plan a pilgrimage to Ramanathaswamy Temple and Rameswaram, with travel arrangements discussed around your needs.",
    planningNote:
      "Ritual availability, access, timings and travel arrangements must be checked for your dates.",
    temples: [
      { slug: "rameswaram", name: "Ramanathaswamy Temple", location: "Rameswaram, Ramanathapuram district, Tamil Nadu" },
    ],
  },
];

export function getTempleCircuit(slug: string) {
  return templeCircuits.find((circuit) => circuit.slug === slug);
}

export function getTempleReference(slug: string) {
  return templeCircuits
    .flatMap((circuit) => circuit.temples)
    .find((temple) => temple.slug === slug);
}
