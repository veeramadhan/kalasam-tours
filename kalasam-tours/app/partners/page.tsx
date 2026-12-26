import type { Metadata } from "next";
import { travelPartners } from "@/data/homepage";
import { Reveal } from "../_components/shared/Reveal";
import { SectionHeading } from "../_components/shared/SectionHeading";
import { PartnerEnquiryForm } from "./PartnerEnquiryForm";

export const metadata: Metadata = {
  title: "Travel Partners",
  description:
    "Discuss South India spiritual travel, ground-handling and itinerary coordination with Kalasam Tours.",
};

export default function PartnersPage() {
  return (
    <section id="partners" className="section partner-section">
      <div className="container">
        <Reveal>
          <SectionHeading
            eyebrow="For Travel Partners"
            title="Your South India Spiritual DMC & Concierge"
            description="Discuss local ground-handling and itinerary coordination for spiritual, heritage and family journeys with your customers."
          />
        </Reveal>
        <div className="partner-content-grid">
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
        <div className="partner-service-panel">
          <h2>Ground-handling enquiries</h2>
          <p>
            Discuss itinerary planning, temple-destination coordination,
            local transfer enquiries and family or senior-traveller
            requirements. Scope, availability, service levels and net rates
            are agreed directly for each partner enquiry.
          </p>
          <h3>Potential partner benefits to discuss</h3>
          <ul>
            <li>Local coordination, subject to agreed scope and capacity</li>
            <li>Itinerary planning around a group&apos;s travel needs</li>
            <li>Partner-specific scope and commercial terms agreed directly</li>
          </ul>
          <p className="form-note">
            No fixed net rates or service guarantees are published here.
          </p>
        </div>
        </div>
        <div className="partner-form-wrap">
          <PartnerEnquiryForm />
        </div>
      </div>
    </section>
  );
}
