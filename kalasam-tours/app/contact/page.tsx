import { createWhatsAppUrl } from "@/lib/whatsapp";
import { Reveal } from "../_components/shared/Reveal";

export default function ContactPage() {
  return (
    <section id="plan" className="final-cta">
      <Reveal>
        <div className="eyebrow">Begin Your Journey</div>
        <h1>Tell us where your heart wants to go.</h1>
        <p>
          Share your dates, family needs, preferred destinations and purpose.
          Our team will shape a thoughtful South Indian journey around you.
        </p>
        <div className="button-row">
          <a
            className="button button-gold"
            href={createWhatsAppUrl()}
            target="_blank"
            rel="noopener noreferrer"
          >
            WhatsApp Us
          </a>
          <a
            className="button button-outline"
            href="mailto:hello@kalasamTours.com"
          >
            Send an Enquiry
          </a>
        </div>
      </Reveal>
    </section>
  );
}
