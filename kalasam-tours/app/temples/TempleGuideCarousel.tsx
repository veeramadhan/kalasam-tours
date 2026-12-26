"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { temples } from "@/data/temples";
import type { HomeImage } from "@/types/homepage";
import { ImageCard } from "@/app/_components/shared/ImageCard";

const guideImages: Record<string, HomeImage> = {
  thirukadaiyur: {
    src: "/images/temple-towns.webp",
    alt: "A colorful South Indian temple tower above a temple-town street",
  },
  "vaitheeswaran-koil": {
    src: "/images/living-traditions-v2.webp",
    alt: "Oil lamps and flower garlands in a traditional temple setting",
  },
  thirunallar: {
    src: "/images/temple-heritage.webp",
    alt: "A historic stone temple complex in warm evening light",
  },
  "brihadisvara-thanjavur": {
    src: "/images/chola-circuit.webp",
    alt: "A monumental Chola-era stone temple and courtyard",
  },
  "airavatesvara-darasuram": {
    src: "/images/ancient-architecture.webp",
    alt: "Intricate carvings on a South Indian stone temple",
  },
  "gangaikonda-cholapuram-temple": {
    src: "/images/temple-heritage.webp",
    alt: "A historic South Indian stone temple in golden light",
  },
  rameswaram: {
    src: "/images/hero-temple.webp",
    alt: "A South Indian temple tower against the evening sky",
  },
};

export function TempleGuideCarousel() {
  const trackRef = useRef<HTMLDivElement>(null);
  const [activeIndex, setActiveIndex] = useState(0);

  function moveCarousel(direction: -1 | 1) {
    const nextIndex = Math.max(
      0,
      Math.min(temples.length - 1, activeIndex + direction),
    );
    const nextSlide = trackRef.current?.children.item(nextIndex);

    if (nextSlide instanceof HTMLElement) {
      trackRef.current?.scrollTo({
        left: nextSlide.offsetLeft - (trackRef.current?.offsetLeft ?? 0),
        behavior: "smooth",
      });
      setActiveIndex(nextIndex);
    }
  }

  function updateActiveSlide() {
    const track = trackRef.current;
    if (!track) {
      return;
    }

    const slides = Array.from(track.children);
    const closestIndex = slides.reduce(
      (closest, slide, index) => {
        const distance =
          slide instanceof HTMLElement
            ? Math.abs(
                slide.offsetLeft - track.offsetLeft - track.scrollLeft,
              )
            : Number.POSITIVE_INFINITY;
        return distance < closest.distance
          ? { index, distance }
          : closest;
      },
      { index: 0, distance: Number.POSITIVE_INFINITY },
    ).index;

    setActiveIndex(closestIndex);
  }

  return (
    <div className="temple-carousel" aria-label="Temple guide carousel">
      <div className="temple-carousel__controls">
        <div className="temple-carousel__count" aria-live="polite">
          <span>{String(activeIndex + 1).padStart(2, "0")}</span>
          <span aria-hidden="true"> / </span>
          {String(temples.length).padStart(2, "0")}
        </div>
        <div className="temple-carousel__buttons">
          <button
            type="button"
            className="temple-carousel__button"
            aria-label="Previous temple guide"
            disabled={activeIndex === 0}
            onClick={() => moveCarousel(-1)}
          >
            <span aria-hidden="true">←</span>
          </button>
          <button
            type="button"
            className="temple-carousel__button"
            aria-label="Next temple guide"
            disabled={activeIndex === temples.length - 1}
            onClick={() => moveCarousel(1)}
          >
            <span aria-hidden="true">→</span>
          </button>
        </div>
      </div>

      <div
        ref={trackRef}
        className="temple-carousel__track"
        onScroll={updateActiveSlide}
        role="region"
        aria-label="Temple guides"
        tabIndex={0}
      >
        {temples.map((temple, index) => (
          <article className="temple-story" key={temple.slug}>
            <div className="temple-story__image">
              <ImageCard
                image={guideImages[temple.slug]}
                sizes="(max-width: 700px) 90vw, (max-width: 1100px) 45vw, 380px"
              />
              <span className="temple-story__number" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
            </div>
            <div className="temple-story__content">
              <div className="eyebrow">{temple.location}</div>
              <h2>{temple.name}</h2>
              <div className="ornament ornament-left" aria-hidden="true" />
              <p>{temple.significance}</p>
              <Link
                className="text-link"
                href={`/temples/${temple.slug}`}
                aria-label={`Read the ${temple.name} temple guide`}
              >
                Explore temple guide <span aria-hidden="true">→</span>
              </Link>
            </div>
          </article>
        ))}
      </div>

      <div
        className="temple-carousel__progress"
        role="progressbar"
        aria-label="Temple guide carousel position"
        aria-valuemin={1}
        aria-valuemax={temples.length}
        aria-valuenow={activeIndex + 1}
      >
        <span
          style={{ transform: `scaleX(${(activeIndex + 1) / temples.length})` }}
        />
      </div>
    </div>
  );
}
