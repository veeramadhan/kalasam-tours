import Link from "next/link";
import type { Metadata } from "next";
import { spiritualServices } from "@/data/spiritual-services";
import { ImageCard } from "../_components/shared/ImageCard";

export const metadata: Metadata = {
  title: "Spiritual Services",
  description:
    "Enquire about Pariharam, Special Pooja, temple observances, family religious ceremonies and temple concierge assistance.",
};

export default function SpiritualServicesPage() {
  return (
    <section className="section services-section">
      <div className="container">
        <div className="services-intro">
          <div className="eyebrow">Spiritual Services</div>
          <h1>Thoughtful support for your temple journey</h1>
          <p>
            Tell us what you are planning. Temple-specific rituals and
            arrangements are subject to confirmation with the relevant temple;
            no availability or outcome is guaranteed.
          </p>
        </div>
        <div className="service-grid">
          {spiritualServices.map((service) => (
            <article className="service-card" key={service.slug}>
              <div className="service-card__image">
                <ImageCard
                  image={service.image}
                  sizes="(max-width: 600px) 100vw, (max-width: 850px) 80vw, 560px"
                />
              </div>
              <div className="service-card__body">
                <div className="eyebrow">Kalasam Spiritual Concierge</div>
                <h2>{service.title}</h2>
                <p>{service.summary}</p>
                <Link
                  className="text-link"
                  href={`/spiritual-services/${service.slug}`}
                >
                  Learn more <span aria-hidden="true">→</span>
                </Link>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
