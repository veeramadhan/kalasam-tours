import Link from "next/link";
import {
  assistanceFeatures,
  ceremonyImage,
  cholaCircuitImage,
  cholaCircuitSteps,
  destinations,
  journeys,
  seniorImage,
  travelPartners,
} from "@/data/homepage";
import { templeCircuits } from "@/data/temple-circuits";
import { temples } from "@/data/temples";
import { getJourneySlug } from "@/lib/journeys";
import { createWhatsAppUrl } from "@/lib/whatsapp";
import { ImageCard } from "./_components/shared/ImageCard";
import { Reveal } from "./_components/shared/Reveal";
import { SectionHeading } from "./_components/shared/SectionHeading";

const heroImage = {
  src: "/images/hero-temple.webp",
  alt: "A towering South Indian temple gopuram illuminated by the warm evening sun",
};

const countries = ["🇲🇾 Malaysia", "🇸🇬 Singapore", "🇱🇰 Sri Lanka"];

export default function HomePage() {
  return (
    <>
      <section id="top" className="hero" aria-labelledby="hero-title">
        <div className="hero-media">
          <ImageCard
            image={heroImage}
            sizes="100vw"
            preload
            className="hero-image"
          />
        </div>
        <div className="hero-shade" aria-hidden="true" />
        <div className="hero-fade" aria-hidden="true" />
        <Reveal className="hero-content">
          <div className="kicker">Kalasam Tours · South India</div>
          <h1 id="hero-title">
            Journeys Beyond
            <br />
            Destinations
          </h1>
          <div className="ornament" aria-hidden="true" />
          <p className="hero-copy">
            A premium South India spiritual DMC &amp; concierge for thoughtful
            pilgrimage journeys, temple enquiries and family travel planning.
          </p>
          <div className="button-row">
            <Link className="button button-gold" href="/journeys">
              Explore Journeys
            </Link>
            <Link className="button button-outline" href="/contact">
              Plan My Journey
            </Link>
          </div>
        </Reveal>
        <Link className="scroll-cue" href="/journeys">
          SCROLL TO DISCOVER ↓
        </Link>
      </section>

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
              const journeySlug = getJourneySlug(journey.title);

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
                      <Link
                        className="text-link"
                        href={`/journeys/${journeySlug}`}
                      >
                        Explore journey <span aria-hidden="true">→</span>
                      </Link>
                    </div>
                  </article>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      <section
        id="spiritual-services"
        className="section pooja-section"
        aria-labelledby="pooja-title"
      >
        <div className="container pooja-layout">
          <div>
            <div className="eyebrow">Spiritual Enquiries</div>
            <h2 id="pooja-title">Pariharam &amp; Special Pooja</h2>
            <p className="body-copy">
              Looking for information about Pariharam or a Special Pooja?
              Share what you have in mind and our team can discuss your enquiry.
              Arrangements and availability need to be confirmed individually.
            </p>
          </div>
          <Link className="button button-gold" href="/spiritual-services">
            Explore Spiritual Services
          </Link>
        </div>
      </section>

      <section className="section dark-section">
        <div className="container circuit-layout">
          <Reveal>
            <div className="circuit-image">
              <ImageCard
                image={cholaCircuitImage}
                sizes="(max-width: 850px) 100vw, 50vw"
              />
            </div>
          </Reveal>
          <Reveal>
            <div className="circuit-copy">
              <div className="eyebrow">Signature Experience</div>
              <h2>The Chola Temple Circuit</h2>
              <div className="ornament ornament-left" aria-hidden="true" />
              <p className="body-copy">
                A thoughtfully paced pilgrimage through the architectural
                brilliance of the Chola era — created for travellers who want
                more than a checklist of destinations.
              </p>
              <div className="steps">
                {cholaCircuitSteps.map((step, index) => (
                  <div className="step" key={step.place}>
                    <span className="step-number">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="step-copy">
                      <strong>{step.place}</strong>
                      <br />
                      {step.description}
                    </span>
                  </div>
                ))}
              </div>
              <Link
                className="button button-gold circuit-button"
                href="/contact"
              >
                Build This Journey
              </Link>
            </div>
          </Reveal>
        </div>
      </section>

      <section
        id="circuits"
        className="section home-catalog-section"
        aria-labelledby="home-circuits-title"
      >
        <div className="container">
          <Reveal>
            <SectionHeading
              eyebrow="Temple Circuits"
              title="Choose a Pilgrimage Path"
              description="Explore established South Indian temple groupings. Route order, duration, access and availability should be confirmed for your dates."
            />
          </Reveal>
          <div className="home-catalog-grid">
            {templeCircuits.map((circuit, index) => (
              <Reveal key={circuit.slug}>
                <article className="home-catalog-card">
                  <div className="eyebrow">
                    Circuit {String(index + 1).padStart(2, "0")} ·{" "}
                    {circuit.temples.length} temples
                  </div>
                  <h3>{circuit.title}</h3>
                  <p>{circuit.description}</p>
                  <Link
                    className="text-link"
                    href={`/temple-circuits/${circuit.slug}`}
                  >
                    Explore circuit <span aria-hidden="true">→</span>
                  </Link>
                </article>
              </Reveal>
            ))}
          </div>
          <div className="home-catalog-action">
            <Link className="button button-outline-dark" href="/temple-circuits">
              View All Temple Circuits
            </Link>
          </div>
        </div>
      </section>

      <section
        id="temple-guides"
        className="section home-catalog-section home-temple-guides"
        aria-labelledby="home-temple-guides-title"
      >
        <div className="container">
          <Reveal>
            <SectionHeading
              eyebrow="Temple Guides"
              title="Get to Know Sacred Places"
              description="Read available temple background and travel notes. Official services, opening details and access must be checked with the relevant temple authority."
            />
          </Reveal>
          <div className="home-catalog-grid home-guide-grid">
            {temples.slice(0, 3).map((temple) => (
              <Reveal key={temple.slug}>
                <article className="home-catalog-card">
                  <div className="eyebrow">{temple.location}</div>
                  <h3>{temple.name}</h3>
                  <p>{temple.significance}</p>
                  <Link className="text-link" href={`/temples/${temple.slug}`}>
                    Read temple guide <span aria-hidden="true">→</span>
                  </Link>
                </article>
              </Reveal>
            ))}
          </div>
          <div className="home-catalog-action">
            <Link className="button button-outline-dark" href="/temples">
              Browse All Temple Guides
            </Link>
          </div>
        </div>
      </section>

      <section id="destinations" className="section destinations-section">
        <div className="container">
          <Reveal>
            <SectionHeading
              eyebrow="Destinations"
              title="South India, Curated Beautifully"
            />
          </Reveal>
          <div className="destination-grid">
            {destinations.map((destination, index) => (
              <Reveal className="destination" key={destination.title}>
                <ImageCard
                  image={destination.image}
                  sizes={
                    index === 0
                      ? "(max-width: 600px) 100vw, (max-width: 850px) 100vw, 50vw"
                      : "(max-width: 600px) 100vw, (max-width: 850px) 50vw, 25vw"
                  }
                />
                <div className="destination-label">
                  <small>{destination.region}</small>
                  <h3>{destination.title}</h3>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      <section className="section international-section">
        <div className="container international-layout">
          <Reveal>
            <div className="international-copy">
              <div className="eyebrow">For Our Global Tamil Community</div>
              <h2>
                From Malaysia, Singapore &amp; Sri Lanka to Sacred South India
              </h2>
              <div className="ornament ornament-left" aria-hidden="true" />
              <p className="body-copy">
                Whether you are returning to your roots, travelling with parents
                or bringing the whole family, Kalasam designs the journey around
                your purpose — not simply a fixed package.
              </p>
              <Link className="button button-gold" href="/contact">
                Tell Us Your Story
              </Link>
            </div>
          </Reveal>
          <Reveal>
            <aside className="passport-card" aria-label="Welcome home">
              <div className="eyebrow">Welcome Home</div>
              <h2>
                Your heritage.
                <br />
                Your journey.
              </h2>
              <p>
                Airport assistance · Comfortable stays · Temple guidance ·
                Private transfers · Family-friendly pacing
              </p>
              <div className="country-list">
                {countries.map((country) => (
                  <span className="country" key={country}>
                    {country}
                  </span>
                ))}
              </div>
            </aside>
          </Reveal>
        </div>
      </section>

      <section
        id="ceremonies"
        className="ceremony-section"
        aria-labelledby="ceremony-title"
      >
        <Reveal>
          <div className="ceremony-image">
            <ImageCard
              image={ceremonyImage}
              sizes="(max-width: 850px) 100vw, 50vw"
            />
          </div>
        </Reveal>
        <Reveal className="ceremony-copy">
          <div className="eyebrow">Life&apos;s Sacred Milestones</div>
          <h2 id="ceremony-title">Celebrate Your Family&apos;s Story</h2>
          <div className="ornament ornament-left" aria-hidden="true" />
          <p className="body-copy">
            Mark your 60th marriage anniversary, family ceremony or spiritual
            milestone with a journey designed around the people who matter most.
          </p>
          <p className="body-copy">
            From temple coordination and accommodation to transport and
            day-by-day assistance, every detail is thoughtfully arranged.
          </p>
          <Link className="button button-gold" href="/contact">
            Plan a Family Ceremony
          </Link>
        </Reveal>
      </section>

      <section id="senior" className="section senior-section">
        <div className="container senior-layout">
          <Reveal>
            <div className="senior-image">
              <ImageCard
                image={seniorImage}
                sizes="(max-width: 850px) 100vw, 40vw"
              />
            </div>
          </Reveal>
          <Reveal>
            <div className="senior-copy">
              <div className="eyebrow">Travel With Confidence</div>
              <h2>Care for Every Generation</h2>
              <div className="ornament ornament-left" aria-hidden="true" />
              <p className="body-copy">
                For senior travellers, comfort is not an extra. Our journeys
                can be planned with gentle pacing, convenient stays, assisted
                transfers and thoughtful support throughout the experience.
              </p>
              <div className="feature-grid">
                {assistanceFeatures.map((feature) => (
                  <div className="feature" key={feature.title}>
                    <strong>{feature.title}</strong>
                    <span>{feature.description}</span>
                  </div>
                ))}
              </div>
            </div>
          </Reveal>
        </div>
      </section>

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
                  <h3>{partner.title}</h3>
                  <p>{partner.description}</p>
                </article>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      <section id="plan" className="final-cta">
        <Reveal>
          <div className="eyebrow">Begin Your Journey</div>
          <h2>Tell us where your heart wants to go.</h2>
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
    </>
  );
}
