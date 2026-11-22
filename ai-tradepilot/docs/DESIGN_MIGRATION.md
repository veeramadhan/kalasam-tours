# Design migration

The approved HTML uses dark navy surfaces, blue-gray borders, cyan controls, green and red candles, and gold risk accents. DM Sans handles body text and Space Grotesk handles headings. The desktop shell has a fixed 238 px sidebar, 4 overview metrics, 2 dashboard columns, and horizontally scrollable tables. It collapses dashboard columns at 1180 px and uses a drawer and single-column feature pages at 760 px.

## Checklist

- [x] Carry over the palette, typography, card hierarchy, watchlist, signal panel, and capital protection panel.
- [x] Replace hash navigation and injected markup with individual App Router pages, shared navigation, page titles, and an active link state.
- [x] Keep the existing selector, feedback, preview, and browser-local risk preference interactions.
- [x] Add AI Analyst in the same visual system using clearly labeled offline research examples.
- [x] Make symbol and timeframe selection change the illustrative chart. Label overlays according to their actual calculations.
- [x] Keep contract quotes, backtest results, and model performance in their appropriate empty states.
- [x] Check direct route loading, mobile drawer behavior, narrow content, keyboard interaction, lint, and strict TypeScript.

## Phase 1 verification

Headless Chrome loaded all ten production routes directly and verified the matching page titles and active navigation. The responsive checks covered 1440, 900, 375, and 320 px, including the single-column tablet dashboard, horizontal overflow on phone routes, and drawer navigation and Escape dismissal. Interaction checks covered chart switches, order preview feedback, and persistence of risk preferences across a reload.

Tailwind utilities and shared local components retain the reference styles. The migration uses the installed Lightweight Charts library for rendering and self-hosted fonts. The example Analyst page extends the reference with scripted responses.
