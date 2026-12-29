# AMCAP capability catalog

The 25 packages are available in `capabilities/` under `org.amcap`. Skills Only packages use version 1.0.0 and Skills + Tools packages use version 1.0.1.

## Skills Only

| Capability | Purpose |
| --- | --- |
| [Project planning](../capabilities/project-planning/skills/default/SKILL.md) | Break a project into milestones and tasks. |
| [Meeting facilitation](../capabilities/meeting-facilitation/skills/default/SKILL.md) | Prepare and summarize productive meetings. |
| [Technical writing](../capabilities/technical-writing/skills/default/SKILL.md) | Write clear technical documentation. |
| [Research synthesis](../capabilities/research-synthesis/skills/default/SKILL.md) | Synthesize supplied research into findings. |
| [Decision records](../capabilities/decision-record/skills/default/SKILL.md) | Document tradeoffs and decisions. |
| [Learning plans](../capabilities/learning-plan/skills/default/SKILL.md) | Design a practical study plan. |
| [Product briefs](../capabilities/product-brief/skills/default/SKILL.md) | Draft a concise product brief. |
| [Editorial review](../capabilities/editorial-review/skills/default/SKILL.md) | Review writing for clarity and structure. |
| [Data storytelling](../capabilities/data-storytelling/skills/default/SKILL.md) | Explain supplied data for a business audience. |
| [Project retrospective](../capabilities/retrospective/skills/default/SKILL.md) | Facilitate a constructive retrospective. |

## Skills + Tools

| Capability | Purpose |
| --- | --- |
| [Word count](../capabilities/word-count/capability.json) | Count words and characters in text. |
| [Slug maker](../capabilities/slug-maker/capability.json) | Convert a title to a URL slug. |
| [Reading time](../capabilities/reading-time/capability.json) | Estimate reading time at a chosen pace. |
| [Number summary](../capabilities/number-summary/capability.json) | Calculate count, minimum, maximum and mean. |
| [Percentage change](../capabilities/percentage-change/capability.json) | Calculate relative change between two values. |
| [Length converter](../capabilities/unit-converter/capability.json) | Convert between meters, kilometers and centimeters. |
| [Date offset](../capabilities/date-offset/capability.json) | Add days to an ISO date. |
| [Date interval](../capabilities/date-interval/capability.json) | Calculate days between ISO dates. |
| [Checklist builder](../capabilities/checklist/capability.json) | Build a structured checklist from task names. |
| [Unique items](../capabilities/deduplicate/capability.json) | Remove duplicate strings while preserving order. |
| [Budget total](../capabilities/budget-total/capability.json) | Calculate line item totals and a tax amount. |
| [CSV export](../capabilities/csv-export/capability.json) | Write tabular rows to a CSV file. |
| [Markdown report](../capabilities/markdown-report/capability.json) | Write a Markdown report to a local file. |
| [Word report](../capabilities/word-report/capability.json) | Create a formatted Word report. |
| [Chart image](../capabilities/chart-image/capability.json) | Render a bar chart as a PNG file. |

Search with `amcap search org.amcap`, inspect with `amcap inspect org.amcap.word-count`, and install with `amcap install org.amcap.word-count --user <id> --yes`.

Word report requires python-docx and Chart image requires Pillow. Auto Mode provisions declared dependencies. Provision them before using Manual Mode offline.

To regenerate the source packages, run `python scripts/build_catalog.py` from the repository root.
