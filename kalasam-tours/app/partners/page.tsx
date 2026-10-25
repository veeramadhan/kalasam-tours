import { travelPartners } from "@/data/homepage";
import { Reveal } from "../_components/shared/Reveal";
import { SectionHeading } from "../_components/shared/SectionHeading";

export default function PartnersPage() {
  return (
    <section id="partners" className="section partner-section">
      <div className="container">
        <Reveal>
          <SectionHeading
            eyebrow="For Travel Partners"
            title="Build South India Journeys Together"
            description="Partner with Kalasam for curated spiritual, heritage and family journeys for your customers."
          />
        </Reveal>
        <div className="partner-grid">
          {travelPartners.map((partner) => (
            <Reveal key={partner.number}>
              <article className="partner-card">
                <div className="eyebrow">{partner.number}</div>
                <h2>{partner.title}</h2>
                <p>{partner.description}</p>
              </article>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
