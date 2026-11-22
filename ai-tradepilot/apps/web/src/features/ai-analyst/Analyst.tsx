"use client";

import { useState } from "react";

const examples = [
  {
    question: "Why is the workspace showing NO TRADE?",
    answer: "The demo has no verified option quote or contract specifications. Execution remains unavailable until those inputs reach the backend risk checks.",
    source: "Demo signal queue and paper order preview",
  },
  {
    question: "What market regime is active?",
    answer: "The regime is unknown. The demo chart uses synthetic candles. A regime assessment requires verified observations and a validated classification method.",
    source: "Demo market regime monitor",
  },
  {
    question: "How did the strategies perform?",
    answer: "There are no backtest results in this workspace. Performance comparisons require a chronological replay on licensed data with transaction costs.",
    source: "Demo Strategy Lab",
  },
];

export function Analyst() {
  const [selected, select] = useState(0);
  const example = examples[selected];
  return (
    <>
      <p className="section-intro">Explore offline examples of the analyst’s research explanations. Live data and model responses are unavailable in this demo.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Example Questions</h2>
          <div className="question-list grid gap-2">
            {examples.map(({ question }, index) => (
              <button type="button" key={question} className={selected === index ? "chip active" : "chip"}
                aria-pressed={selected === index} onClick={() => select(index)}>{question}</button>
            ))}
          </div>
        </section>
        <section className="card feature-card" aria-live="polite">
          <h2>Research Explanation</h2>
          <p>{example.answer}</p>
          <div className="muted-note">Source · {example.source}</div>
        </section>
      </div>
    </>
  );
}
