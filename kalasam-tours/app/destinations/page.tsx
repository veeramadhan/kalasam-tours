import type { Metadata } from "next";
import { destinations } from "@/data/homepage";
import { ImageCard } from "../_components/shared/ImageCard";
import { Reveal } from "../_components/shared/Reveal";
import { SectionHeading } from "../_components/shared/SectionHeading";

export const metadata: Metadata = {
  title: "South India Destinations",
  description:
    "Explore temple towns, heritage and cultural destinations across Tamil Nadu, Kerala and Karnataka.",
};

export default function DestinationsPage() {
  return (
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
  );
}
