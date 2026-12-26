"use client";

import type { AnalystContext, AnalystSection } from "@/lib/analyst-contracts";

export function AnalystMarkdown({ text }: { text: string }) {
  // The supported Markdown subset becomes React text nodes. HTML and links stay plain text.
  const paragraphs = text.split(/\n\s*\n/);
  return paragraphs.map((paragraph, index) => {
    const lines = paragraph.split("\n");
    const heading = /^#{1,3} (.+)$/.exec(lines[0]);
    if (heading) lines.shift();
    return <div key={index}>
      {heading && <h3>{heading[1]}</h3>}
      {lines.length > 0 && lines.every((line) => line.startsWith("- "))
        ? <ul>{lines.map((line, item) => <li key={item}>{line.slice(2)}</li>)}</ul>
        : lines.length > 0 && <p>{lines.join(" ")}</p>}
    </div>;
  });
}

export function ContextStamp({ context }: { context: AnalystContext }) {
  return <p className="muted-note">{context.instrument} · {context.interval} · Session {context.session} · {context.source}
    {" · "}Checked {context.checked_at} IST
    {context.quote_at && <> · Quote {context.quote_at} ({context.freshness.replaceAll("_", " ")})</>}
    {context.candle_at && <> · Candle start {context.candle_at}</>}
    {context.candle_completed_at && <> · Completed {context.candle_completed_at}</>}
    {context.candle_freshness && <> · Candles {context.candle_freshness.replaceAll("_", " ")}</>}
    {context.candle_freshness === "delayed" && context.candle_expected_at &&
      <> · Expected completion {context.candle_expected_at}</>}
  </p>;
}

export function EvidenceSections({ sections }: { sections: AnalystSection[] }) {
  return <div className="analyst-evidence">{sections.map((section) => <article key={section.topic}>
    <AnalystMarkdown text={section.markdown} />
    <ul className="analyst-sources" aria-label={`${section.title} sources`}>
      {section.sources.map((source, index) =>
        <li key={index}>{source.label}{source.as_of ? ` · ${source.as_of}` : " · timestamp unavailable"}</li>)}
    </ul>
  </article>)}</div>;
}

export function GenerationStatus({ busy, stopping, phase, generationMs }: {
  busy: boolean; stopping?: boolean; phase?: string; generationMs?: number;
}) {
  if (busy) return <p role="status">{stopping ? "Stopping generation…" :
    phase === "ollama" ? "Generating a response from verified evidence…" : "Preparing verified market context…"}</p>;
  return generationMs === undefined ? null :
    <p role="status">Response generation took {(generationMs / 1000).toFixed(1)} s.</p>;
}
