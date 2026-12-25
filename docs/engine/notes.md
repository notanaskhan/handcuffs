# Control engine: decisions and measurements

- 2026-12-25, measured on this Mac (Chrome, separate profile, self-made page + Wikipedia, DuckDuckGo HTML,
  Hacker News): waking the page (role read on the app, then poll for a non-empty AXWebArea) 104–292 ms cold,
  40 ms warm; once not ready after 3 s (keep the three outcomes separate). `AXUIElementsForSearchPredicate`
  pass A (buttons, links, controls, text fields, visible only) 0–5 ms for 27–123 results; pass B (any type +
  text) < 6 ms; pass C (any visible + action reads) 4–144 ms. Well under the 20 ms target: the live map is viable.
- In Chrome's basic mode a `<div onclick>` "Select" box appears only as AXStaticText and no plain group lists
  AXPress; with AXEnhancedUserInterface on (the app already leases it while working, ADR 0082) such a div is
  an AXGroup listing AXPress. Pass C therefore runs with the enhanced flag on; vision stays the fallback.
- The design file `realtime-control-engine.md` and `page-control-test.zip` were not provided yet; the plan's
  section 10 is the working spec.
