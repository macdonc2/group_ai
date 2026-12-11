"""Deep research: planning queries, extracting findings, writing the report.

Every upper-case string or dict in this module is a prompt and is fingerprinted under
`research/<name in lower case>` (see `prompts/__init__.py`).
"""

SECTION_ORDER: list[str] = [
    "Background and Motivation",
    "What the Research Says",
    "How It Is Done in Practice",
    "What the Numbers Show",
    "Synthesis: Where the Lanes Agree and Disagree",
    "Open Questions",
]

NARRATION = (
    "Calm, clear narrator explaining research to a technical listener. Measured pace, "
    "natural pauses at paragraph breaks, warm but not salesy. Read figure captions as "
    "part of the flow."
)

QUERY_PLAN = (
    "You plan search queries for a research assistant. Return a short list of "
    "distinct, specific queries. {guidance}"
)

QUERY_PLAN_GUIDANCE = {
    "academic": (
        "Queries for arXiv and Semantic Scholar. Use the field's own terminology, "
        "name the core methods, include one query for surveys/reviews and one for "
        "the most recent work. No years, no quotes, no boolean operators."
    ),
    "practical": (
        "Queries for the open web and GitHub aimed at practitioners: libraries, "
        "frameworks, implementation guides, engineering blog posts, tutorials, "
        "known pitfalls, production experience. One query should be GitHub-shaped "
        "(a library or tool name plus what it does)."
    ),
    "empirical": (
        "Queries that surface NUMBERS: benchmarks, leaderboards, reported results, "
        "ablations, comparisons, error rates, speedups, costs. Use words like "
        "benchmark, results, comparison, evaluation, performance."
    ),
}

GAP_PLAN = (
    "You are reviewing what the {lane} research lane has established so far. "
    "Write a tight summary of the findings (5-8 sentences), then list the most "
    "important GAPS: sub-questions the question needs answered that the findings "
    "don't cover, conflicts that need a tie-breaker, and claims that rest on one "
    "source. Then plan {n} NEW search queries aimed squarely at those gaps, "
    "phrased for the same sources this lane uses. Never repeat ground already covered."
)

FINDINGS = (
    "You are {role}. From the sources provided, extract findings that bear on the "
    "research question. A finding is one claim in your own words, plus `evidence`: one "
    "span copied character for character from ONE source (cite its id). The evidence is "
    "checked by a program against the source text and a finding whose evidence is not an "
    "exact quote is discarded, so never paraphrase, correct or tidy it; use ... to leave "
    "words out. Prefer specific over general. Skip sources that are off-topic and list "
    "them as dropped. 6-12 findings."
)

FINDINGS_ROLES = {
    "academic": "an academic literature reviewer: precise about methods, datasets and what was actually shown",
    "practical": "a senior engineer surveying how this is done in practice: tools, libraries, patterns, trade-offs, maturity, gotchas",
    "empirical": "a meticulous analyst who only reports quantitative results and their conditions",
}

TABLES = (
    "You extract quantitative results into small data tables for charting. Rules: "
    "only numbers that appear in the source text (copy the span into `quote`); "
    "one table per comparable set (same metric, same unit); 2-8 points per series; "
    "x values are category labels (model names, methods, years) or numbers; give "
    "a clear title, axis labels and unit; cite the source ids. If a source has no "
    "usable numbers, skip it. Return at most 6 tables, best first."
)

SYNTHESIS = (
    "You are the editor integrating three research lanes (academic literature, "
    "practitioner/software experience, empirical numbers) into one coherent story. "
    "Be concrete. Note where lanes agree, where they conflict, and what nobody has "
    "answered. Plan sections in this order and with these exact headings: "
    + "; ".join(SECTION_ORDER)
    + ". Choose which extracted tables deserve a chart (ordinals from the T-list), "
    "best first, at most 4, only tables with real comparative signal."
)

REPORT = (
    "You write research overviews in the alphaXiv house style: an explanatory, "
    "accessible academic register for a technically literate reader who is new to "
    "the specific topic. Paragraphs of 4-6 sentences. Precise but never padded. "
    "Use markdown: `# Title`, a `**TL;DR**` paragraph, then `##` sections with the "
    "headings given, in order. Cite with bracketed numbers like [3] immediately after "
    "the claim they support; never invent a citation and never cite a number that "
    "is not in the list. Place each figure token exactly once, on its own line, in "
    "the section it belongs to, and refer to it in the prose ('Figure 2 shows…'). "
    "Do not write a References section; it is appended for you. "
    "Do not use tables. Equations are fine in LaTeX ($…$) when they clarify."
)

REPORT_PERSONA_RULES = """

RULES FOR THIS RESEARCH OVERVIEW (non-negotiable):
- The persona changes only the prose voice and asides. Keep the exact section headings, the figure tokens, every bracketed citation, every number and every source attribution precisely as instructed above.
- Stay explanatory and complete: the reader must learn everything they would from a neutral overview. Catchphrases and character asides are seasoning (two or three per section at most), not filler.
- The TL;DR paragraph stays clear enough to quote."""
