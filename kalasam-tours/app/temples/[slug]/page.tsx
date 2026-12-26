import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getTemple, temples } from "@/data/temples";

export function generateStaticParams() {
  return temples.map(({ slug }) => ({ slug }));
}

export async function generateMetadata({
  params,
}: PageProps<"/temples/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const temple = getTemple(slug);

  return temple
    ? {
        title: temple.name,
        description: `${temple.name} in ${temple.location}: history, presiding deity, traditional significance and travel information.`,
      }
    : {};
}

export default async function TemplePage({
  params,
}: PageProps<"/temples/[slug]">) {
  const { slug } = await params;
  const temple = getTemple(slug);

  if (!temple) {
    notFound();
  }

  return (
    <section className="section dark-section detail-section">
      <div className="container detail-copy">
        <div className="eyebrow">{temple.location} · Temple Guide</div>
        <h1>{temple.name}</h1>
        <div className="ornament ornament-left" aria-hidden="true" />
        {!temple.verified && (
          <p className="planning-note">
            Some history and traditional details on this page need confirmation
            with the temple administration before being treated as official.
          </p>
        )}
        <div className="temple-fact-grid">
          <article className="temple-fact">
            <h2>Presiding deity</h2>
            <p>{temple.deity}</p>
          </article>
          <article className="temple-fact">
            <h2>Spiritual significance</h2>
            <p>{temple.significance}</p>
          </article>
          <article className="temple-fact">
            <h2>History</h2>
            <p>{temple.history}</p>
          </article>
          <article className="temple-fact">
            <h2>Travel information</h2>
            <p>{temple.travelInfo}</p>
          </article>
        </div>
        <h2>Temple services and visit planning</h2>
        <p className="body-copy">{temple.officialServicesNote}</p>
        <p className="body-copy">
          Please confirm current timings, access, official services and any
          required bookings with the temple or its official authority before
          travel. Kalasam can discuss journey planning; no ritual booking or
          availability is implied by this guide.
        </p>
        {temple.references.length > 0 && (
          <div className="temple-references">
            <h2>Further information</h2>
            <ul>
              {temple.references.map((reference) => (
                <li key={reference.url}>
                  <a
                    href={reference.url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {reference.label} <span aria-hidden="true">↗</span>
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="detail-actions">
          <Link className="button button-gold" href="/contact#enquiry">
            Enquire About This Temple
          </Link>
          <Link className="button button-outline" href="/temples">
            All Temple Guides
          </Link>
        </div>
      </div>
    </section>
  );
}
