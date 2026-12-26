import type { MetadataRoute } from "next";
import { journeys } from "@/data/homepage";
import { spiritualServices } from "@/data/spiritual-services";
import { templeCircuits } from "@/data/temple-circuits";
import { temples } from "@/data/temples";
import { getJourneySlug } from "@/lib/journeys";
import { SITE_URL } from "@/lib/site";

const staticRoutes = [
  "",
  "/journeys",
  "/temple-circuits",
  "/temples",
  "/spiritual-services",
  "/destinations",
  "/ceremonies",
  "/senior-assistance",
  "/partners",
  "/contact",
];

export default function sitemap(): MetadataRoute.Sitemap {
  const dynamicRoutes = [
    ...journeys.map((journey) => `/journeys/${getJourneySlug(journey.title)}`),
    ...templeCircuits.map((circuit) => `/temple-circuits/${circuit.slug}`),
    ...temples.map((temple) => `/temples/${temple.slug}`),
    ...spiritualServices.map((service) => `/spiritual-services/${service.slug}`),
  ];

  return [...staticRoutes, ...dynamicRoutes].map((route) => ({
    url: `${SITE_URL}${route}`,
    changeFrequency: "monthly",
    priority: route === "" ? 1 : 0.7,
  }));
}
