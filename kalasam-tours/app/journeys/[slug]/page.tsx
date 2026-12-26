import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { journeys } from "@/data/homepage";
import { getJourneySlug } from "@/lib/journeys";
import { createWhatsAppUrl } from "@/lib/whatsapp";
import { ImageCard } from "../../_components/shared/ImageCard";

export function generateStaticParams() {
  return journeys.map((journey) => ({ slug: getJourneySlug(journey.title) }));
}

export async function generateMetadata({
  params,
}: PageProps<"/journeys/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const journey = journeys.find((item) => getJourneySlug(item.title) === slug);

  return journey
    ? {
        title: journey.title,
        description: journey.description,
      }
    : {};
}

export default async function JourneyPage({
  params,
}: PageProps<"/journeys/[slug]">) {
  const { slug } = await params;
  const journey = journeys.find((item) => getJourneySlug(item.title) === slug);

  if (!journey) {
    notFound();
  }

  const enquiryMessage = `Hello Kalasam Tourism, I would like to know more about the ${journey.title} journey in ${journey.region}.`;
  const whatsappUrl = createWhatsAppUrl(enquiryMessage);

  return (
    <section className="section dark-section">
      <div className="container circuit-layout">
        <div className="circuit-image">
          <ImageCard
            image={journey.image}
            sizes="(max-width: 850px) 100vw, 50vw"
          />
        </div>
        <div className="circuit-copy">
          <div className="eyebrow">{journey.region} · Sacred South India</div>
          <h1>{journey.title}</h1>
          <div className="ornament ornament-left" aria-hidden="true" />
          <p className="body-copy">{journey.description}</p>
          <p className="body-copy">
            We can shape this experience around your dates, family and preferred
            pace, with thoughtful local coordination throughout your journey.
          </p>
          <div className="button-row">
            <a
              className="button button-gold"
              href={whatsappUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              Enquire About This Journey
            </a>
            <Link className="button button-outline" href="/journeys">
              All Journeys
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
