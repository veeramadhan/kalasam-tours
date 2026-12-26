import Link from "next/link";
import type { Metadata } from "next";
import { templeCircuits } from "@/data/temple-circuits";

export const metadata: Metadata = {
  title: "Temple Circuits",
  description:
    "Explore South India pilgrimage circuits including Navagraha, Pancha Bhoota, Arupadai Veedu, Chola temples and Rameswaram.",
};

export default function TempleCircuitsPage() {
  return (
    <section id="circuits" className="section circuits-section">
      <div className="container">
        <div className="services-intro">
          <div className="eyebrow">Pilgrimage Journeys</div>
          <h1>Temple Circuits of South India</h1>
          <p>
            Explore a circuit and enquire about planning around your dates and
            pace. Final routes, travel times, access and temple arrangements
            need confirmation before booking.
          </p>
        </div>
        <div className="circuit-grid">
          {templeCircuits.map((circuit) => (
            <article className="circuit-card" key={circuit.slug}>
              <div className="eyebrow">{circuit.temples.length} temple stops listed</div>
              <h2>{circuit.title}</h2>
              <p>{circuit.description}</p>
              <ul>
                {circuit.temples.slice(0, 3).map((temple) => (
                  <li key={temple.slug}>{temple.name}</li>
                ))}
                {circuit.temples.length > 3 && (
                  <li>And {circuit.temples.length - 3} more stops</li>
                )}
              </ul>
              <Link
                className="text-link"
                href={`/temple-circuits/${circuit.slug}`}
              >
                View circuit <span aria-hidden="true">→</span>
              </Link>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
