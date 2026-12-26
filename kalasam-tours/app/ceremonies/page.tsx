import type { Metadata } from "next";
import Link from "next/link";
import { ceremonyImage } from "@/data/homepage";
import { ImageCard } from "../_components/shared/ImageCard";
import { Reveal } from "../_components/shared/Reveal";

export const metadata: Metadata = {
  title: "Family Religious Ceremonies",
  description:
    "Discuss South India temple journeys and travel coordination for meaningful family religious ceremonies.",
};

export default function CeremoniesPage() {
  return (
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
        <h1 id="ceremony-title">Celebrate Your Family&apos;s Story</h1>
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
  );
}
