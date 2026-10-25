import Link from "next/link";
import { cholaCircuitImage, cholaCircuitSteps } from "@/data/homepage";
import { ImageCard } from "../_components/shared/ImageCard";
import { Reveal } from "../_components/shared/Reveal";

export default function TempleCircuitsPage() {
  return (
    <section id="circuits" className="section dark-section">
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
            <h1>The Chola Temple Circuit</h1>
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
            <Link className="button button-gold circuit-button" href="/contact">
              Build This Journey
            </Link>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
