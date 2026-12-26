import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getTempleCircuit, templeCircuits } from "@/data/temple-circuits";
import { getTemple } from "@/data/temples";

export function generateStaticParams() {
  return templeCircuits.map(({ slug }) => ({ slug }));
}

export async function generateMetadata({
  params,
}: PageProps<"/temple-circuits/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const circuit = getTempleCircuit(slug);

  return circuit
    ? {
        title: circuit.title,
        description: circuit.description,
      }
    : {};
}

export default async function TempleCircuitPage({
  params,
}: PageProps<"/temple-circuits/[slug]">) {
  const { slug } = await params;
  const circuit = getTempleCircuit(slug);

  if (!circuit) {
    notFound();
  }

  return (
    <section className="section circuits-section">
      <div className="container">
        <div className="services-intro">
          <div className="eyebrow">Temple Circuit · South India</div>
          <h1>{circuit.title}</h1>
          <p>{circuit.description}</p>
          <div className="circuit-planning-grid">
            <p>
              <strong>Starting city:</strong> Confirmed during enquiry based on
              your travel plans.
            </p>
            <p>
              <strong>Duration:</strong> To be planned and confirmed for your
              dates and selected stops.
            </p>
          </div>
          <p className="planning-note">{circuit.planningNote}</p>
        </div>
        <div className="temple-list">
          {circuit.temples.map((temple, index) => (
            <article className="temple-list-item" key={temple.slug}>
              <span className="temple-list-number">
                {String(index + 1).padStart(2, "0")}
              </span>
              <div>
                <h2>
                  {getTemple(temple.slug) ? (
                    <Link href={`/temples/${temple.slug}`}>{temple.name}</Link>
                  ) : (
                    temple.name
                  )}
                </h2>
                <p>{temple.location}</p>
              </div>
            </article>
          ))}
        </div>
        <div className="detail-actions">
          <Link className="button button-gold" href="/contact#enquiry">
            Enquire About This Circuit
          </Link>
          <Link className="button button-outline-dark" href="/temple-circuits">
            All Temple Circuits
          </Link>
          <Link className="button button-outline-dark" href="/temples">
            Temple Guides
          </Link>
        </div>
      </div>
    </section>
  );
}
