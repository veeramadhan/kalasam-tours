import type { Metadata } from "next";
import Link from "next/link";
import { TempleGuideCarousel } from "./TempleGuideCarousel";

export const metadata: Metadata = {
  title: "Temple Guides",
  description:
    "Browse South India temple guides with deity, historical context, spiritual significance and travel enquiry information.",
};

export default function TemplesPage() {
  return (
    <section className="section temple-guides-page">
      <div className="container">
        <div className="services-intro">
          <div className="eyebrow">Temple Guides</div>
          <h1>Sacred places, thoughtfully explored</h1>
          <p>
            Discover the places, stories and traditions behind South India&apos;s
            sacred destinations. Confirm current services, timings and access
            with the temple or relevant authority before travel.
          </p>
        </div>
        <TempleGuideCarousel />
        <div className="temple-guides-note">
          <span className="eyebrow">Planning note</span>
          <p>
            Guide imagery is illustrative. Official ritual availability,
            timings, access and travel arrangements should be confirmed for
            your dates.
          </p>
        </div>
        <div className="detail-actions">
          <Link className="button button-gold" href="/temple-circuits">
            Explore Temple Circuits
          </Link>
        </div>
      </div>
    </section>
  );
}
