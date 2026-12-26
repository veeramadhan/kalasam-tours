import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { spiritualServices } from "@/data/spiritual-services";

export function generateStaticParams() {
  return spiritualServices.map(({ slug }) => ({ slug }));
}

export async function generateMetadata({
  params,
}: PageProps<"/spiritual-services/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const service = spiritualServices.find((item) => item.slug === slug);

  if (!service) {
    return {};
  }

  return {
    title: service.title,
    description: service.summary,
  };
}

export default async function SpiritualServicePage({
  params,
}: PageProps<"/spiritual-services/[slug]">) {
  const { slug } = await params;
  const service = spiritualServices.find((item) => item.slug === slug);

  if (!service) {
    notFound();
  }

  return (
    <section className="section dark-section detail-section">
      <div className="container detail-copy">
        <div className="eyebrow">Spiritual Services · South India</div>
        <h1>{service.title}</h1>
        <div className="ornament ornament-left" aria-hidden="true" />
        <p className="body-copy">{service.summary}</p>
        <h2>Enquire with your plans</h2>
        <p className="body-copy">
          Please share your preferred temple, dates and requirements. Temple
          authorities determine the rituals, eligibility, timings and
          availability. Kalasam does not promise a specific ritual, booking or
          spiritual result until arrangements have been confirmed.
        </p>
        <div className="button-row detail-actions">
          <Link className="button button-gold" href="/contact#enquiry">
            {service.enquiryPrompt}
          </Link>
          <Link className="button button-outline" href="/spiritual-services">
            All Spiritual Services
          </Link>
        </div>
      </div>
    </section>
  );
}
