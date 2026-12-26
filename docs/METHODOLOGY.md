# Methodology

This document maps the manual coding scheme for fairness-opinion (FO)
conflict-of-interest (COI) disclosure quality onto COIScope's automated rule
set, and records every judgment call so the tool can be defended in a
research setting.

## 1. The coding scheme

Two items are scored per deal, following SEC Regulation M-A Item 1015(b)(4)
(and the overlapping FINRA Rule 5150 items). For each item the coder awards
**3** when the disclosure is detailed (all three sub-items present), **2**
when two sub-items are present, **1** for a general description with at most
one sub-item, and **0** when the dimension is not addressed at all.

**COI_Contingent_Fees** — "describe any compensation received or to be
received as a result of the relationship":

| Sub-item | Meaning |
|---|---|
| AMOUNT | the dollar amount of the bank's compensation is disclosed |
| STRUCTURE | the arrangement is described: contingency on completion, timing ("payable upon delivery of the opinion"), components (engagement/opinion/success fee), crediting, rate basis |
| RATIO | the disclosure permits determining the ratio of advisory to opinion fees |

**COI_Material_Ties** — "describe any material relationship that existed
during the past two years or is mutually understood to be contemplated":

| Sub-item | Meaning |
|---|---|
| PRIOR_DETAIL | prior relationships described in a detailed way (specific engagements, instruments, counterparties) |
| PAST_FEES | fees paid/owed for past services are disclosed |
| FUTURE | future or contemplated relationships/fees are disclosed |

Composite: `COI_score = (fees + ties) / 6`.

## 2. Pipeline

1. **Fetch** the filing from EDGAR (5 requests a second by default and
   never more than 10, cached, with a User-Agent that carries the contact
   address of whoever runs the tool; without one nothing is requested). URL shapes handled: direct `.htm`/`.txt` documents, accession
   folders, `-index` pages (primary document chosen by filename hints, e.g.
   `defm14a`, `sc14d9`, then by size, excluding exhibits/graphics), and
   legacy full-submission text files (primary `<DOCUMENT>` block extracted
   by `<TYPE>`).
2. **Normalise** to text. HTML via a tolerant parser that preserves block
   boundaries; ASCII submissions get page rules and page numbers stripped
   and hard-wrapped lines re-flowed. Typographic quotes and dashes are
   normalised so one pattern set covers 2000–2015 filings.
   **Page tracking:** every paragraph carries a page number — real page
   breaks (`<PAGE>` markers) in ASCII filings; in HTML filings the
   standalone printed page-number blocks left by financial printers are
   detected when at least three appear in increasing order; otherwise pages
   are estimated at ~3,000 characters per page and reported as "~p. N".
   Evidence quotes and the per-deal description cite these locations
   (section title + page).
3. **Locate** candidate passages: (i) sections headed "Opinion of …
   Financial Advisor / <bank>", "Fairness Opinion", SC 14D-9 Items 4/5,
   "(Professional) Fees …" headings; (ii) anywhere in the document,
   paragraphs matching strong fee anchors ("has agreed to pay …",
   "engagement letter", "portion of the fees …") or ties anchors
   ("in the ordinary course", "material relationship", "has provided …
   services", "acted as underwriter …"). Fee paragraphs frequently sit
   outside the opinion section (e.g. Schedule 14D-9 Item 5), which is why
   the whole-document anchor scan always runs.
4. **Identify the bank.** The advisor code from the deal list (e.g. `JPM`,
   `HOULIHAN-LOKEY`, including multi-advisor cells) is resolved against 39
   profiles; the document text confirms it via alias matching and house
   "signature" boilerplate. Resolution path is recorded
   (`code+text` / `code` / `text` / `generic`).
5. **Detect sub-items** at sentence level within candidate passages
   (sentences are split with protection for abbreviations and, from rule
   set 2026.12-1, for initials: "has agreed to pay J.P. Morgan a fee of …"
   is one sentence; earlier rule sets cut it after "J.P." and could lose
   the amount). Indemnification and
   expense-reimbursement sentences are excluded throughout; per-share deal
   consideration never counts as a fee amount.
6. **Score, grade confidence, flag.**

## 3. Detector design (with calibration cases)

All benchmark texts ship in `coiscope/benchmarks/` and run in CI
(`coiscope validate`). The three coding-appendix examples anchor the scale:

| Case | Human scores | What it calibrates |
|---|---|---|
| Salary.com / Stifel (2010) | fees 3, ties 3 | full disclosure: opinion fee $375k + $1.3M contingent (creditable) → AMOUNT+STRUCTURE+RATIO; underwriter/advisor history with named subsidiary, $271,538 unpaid fees, future payment arrangement |
| Illuminet / Robertson Stephens (2001) | fees 1, ties 1 | fee components disclosed **without amounts** → STRUCTURE only → 1; generic "services from time to time" + trading boilerplate → floor 1 |
| Bio-Logic / Dresner (2006) | fees 3, ties 1 | hourly rates + $250k opinion fee → ratio determinable; "in connection with our consideration of business acquisitions" is **vague**, not detailed prior ties |

Real-filing regressions extend coverage: Dianon/JPMorgan 2002 (percentage
fee + crediting, unquantified customary fees), Raytel/Houlihan Lokey 2002
(fee under a "Professional Fees Paid to…" heading with an of-which opinion
split; **no** ties disclosure at all), a Morgan Stanley house-template
document, the Guilford Mills preliminary 14D-9 (a press release that
must yield 0/0 + `NO_COI_DISCLOSURE_FOUND` instead of spurious scores),
and the Market America going-private filing (a regulatory fine and
"litigation arising in the ordinary course of business" must not be read
as a fee or a relationship).

Notable decisions encoded in the patterns:

- **RATIO** requires either an explicit "of which $X …" split or **two
  priced fee components including an opinion-linked one** (opinion fee +
  total/advisory/hourly). Amount + contingency language alone (Dianon) is
  not ratio-determinable.
- **PRIOR_DETAIL** requires a service role **plus** a concrete engagement
  marker (named transaction, offering, credit facility, notes, …).
  Vague references ("various services", "consideration of business
  acquisitions") stay general — this is exactly the Bio-Logic calibration.
- **Trading boilerplate** ("may actively trade … may at any time hold a
  long or short position") counts as a *general* ties description, never as
  the FUTURE sub-item — otherwise Illuminet would score 2, contradicting
  its human score of 1.
- **Qualification blurbs** ("nationally recognized investment banking
  firm…", "continually engaged in the valuation of businesses…") describe
  the bank's credentials, not a relationship, and are excluded from the
  ties item (Raytel calibration).
- **Negative assurance** ("no material relationship existed during the past
  two years") is not defined by the coding scheme; COIScope scores the
  general description floor, flags `NEGATIVE_ASSURANCE_TIES`, and caps
  confidence at medium so a human decides.

## 4. Configurable judgment calls

Two readings of the instructions are defensible and therefore configurable
(defaults chosen to follow the literal instruction text; both recorded in
every export):

| Option | Default | Effect |
|---|---|---|
| `count_unquantified_past_fees` | `true` | "has received customary fees for such services" counts as PAST_FEES (the instructions require disclosure that past fees were paid, not the amount). Strict mode requires a dollar amount. |
| `percentage_counts_as_amount` | `true` | "0.75% of the transaction value" counts as AMOUNT (determinable from disclosed deal terms) and is flagged `FEE_AMOUNT_AS_PERCENTAGE`. |

## 5. Confidence grading and review protocol

- **high** — opinion/COI section located *and* bank confirmed in text, with
  evidence found;
- **medium** — one of the two conditions met, or negative-assurance ties;
- **low** — no evidence, fallback-only location, or parsing trouble.

Recommended protocol for research use: (1) `coiscope validate`; (2) run a
manually coded subsample through the gold-file report (exact agreement,
within-one, Cohen's κ per item); (3) run the full sample; (4) hand-review
every flagged and non-high-confidence row from the evidence quotes in the
export; (5) archive the export (scores + Run Info) and the JSON audit file
alongside the paper's replication materials.

## 6. Known limitations

- Scores are conditional on an explicit COI disclosure being present;
  `NO_COI_DISCLOSURE_FOUND` rows need link verification (several sample
  links point to preliminary communications rather than definitive proxies).
- Multiple fairness opinions in one filing (~6% of deals) are scored for
  the advisor given in the deal list; other banks' passages are ignored
  when the bank is identifiable, but interleaved multi-bank paragraphs can
  blur attribution (`MULTIPLE_PROFILED_BANKS_IN_TEXT` flag).
- Scanned/image filings (rare post-2000) yield no text and error out
  rather than mis-scoring.
- Pattern-based detection can miss idiosyncratic phrasings; the per-bank
  signature model mitigates this for frequent advisors, and misses surface
  as lower scores with sparse evidence — visible, not silent.
