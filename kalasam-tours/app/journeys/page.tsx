import { journeys } from "@/data/homepage";
import { createWhatsAppUrl } from "@/lib/whatsapp";
import { ImageCard } from "../_components/shared/ImageCard";
import { Reveal } from "../_components/shared/Reveal";
import { SectionHeading } from "../_components/shared/SectionHeading";

export default function JourneysPage() {
  return (
    <section id="journeys" className="section journeys-section">
      <div className="container">
        <Reveal>
          <SectionHeading
            eyebrow="Sacred South India"
            title="Where Every Journey Has a Story"
            description="Curated spiritual and heritage experiences across Tamil Nadu, Kerala and Karnataka — designed with care for families, elders and travellers from around the world."
          />
        </Reveal>
        <div className="journey-grid">
          {journeys.map((journey) => {
            const enquiryMessage = `Hello Kalasam Tourism, I would like to know more about the ${journey.title} journey in ${journey.region}.`;

            return (
              <Reveal key={journey.number}>
                <article className="journey-card">
                  <div className="journey-card__image">
                    <ImageCard
                      image={journey.image}
                      sizes="(max-width: 600px) 100vw, (max-width: 850px) 80vw, 380px"
                    />
                  </div>
                  <div className="journey-card__body">
                    <div className="journey-card__eyebrow">
                      {journey.number} · {journey.region}
                    </div>
                    <h3>{journey.title}</h3>
                    <p>{journey.description}</p>
                    <a
                      className="text-link"
                      href={createWhatsAppUrl(enquiryMessage)}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`Ask about the ${journey.title} journey on WhatsApp`}
                    >
                      Explore journey <span aria-hidden="true">→</span>
                    </a>
                  </div>
                </article>
              </Reveal>
            );
          })}
        </div>
      </div>
    </section>
  );
}
