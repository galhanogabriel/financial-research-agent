# Public-readiness and Git-history security review (Milestone V, S0)

- Date: 2026-10-23. Reviewed at `a20ac1a` (`master`), covering every ref on `origin` (17 branches, 3 tags) and all 43 commits.
- Scope: **inspection and reporting only.** Nothing was remediated, rewritten or published. The repository stays private until the owner decides otherwise.
- Method: every blob reachable from any ref was scanned for credential patterns (Google, OpenAI-style, Groq and GitHub keys; private-key blocks; bearer tokens; key assignments and query parameters), email addresses and local user paths. The configured API key and SEC User-Agent were compared against all history and the local `runs/` and `.cache/` folders by equality only; no value was printed or recorded. Commit metadata, file names ever added, large blobs, `.gitignore`, the license and third-party content were reviewed.

## Findings

| # | Severity | Finding | Recommendation |
|---|---|---|---|
| F1 | **Medium (privacy)** | The first 20 commits (`7c3baec` … `3d5dc79`, Phases 0–1) record the owner's personal email address as author and committer. Later commits and the `phase2.5-complete` tagger use the GitHub noreply address. Both Phase 1 baseline tags point to commits in that range. Publishing the repository makes the address public. | Owner decision before publication; options below. |
| F2 | Low (hygiene) | A git bundle, `fra-update-2026-09-29.bundle` (21 KB), was committed in `0e28f7a` and deleted in `826b547`. Its contents were verified: it holds only commits `c7a9601..8455136`, all already in history, and no other objects. Nearby commit messages ("update", "Fix") are uninformative. | Accept. Rewriting history for 21 KB of redundant data is not justified. |
| F3 | Low (false-positive risk) | `tests/integration/test_eval_campaign.py` (since `df1b49a`) contains two key-shaped strings, a Google-style and an OpenAI-style key, used as fixtures for the redaction test. Neither equals the configured key. Public secret scanners may still flag them. | Optionally replace them with obviously fake values (for example a fixed repeated character). That is a test change (Tier 2), not part of S0. |
| F4 | Pass | No real API key, SEC User-Agent value, non-placeholder email address, local user path, `.env`, database, cache or run folder in any commit on any ref. The local `runs/` and `.cache/` contain neither the key nor the User-Agent value. `.gitignore` covers `.env`, `.cache/` and `runs/`. | None. |
| F5 | Info (licensing) | MIT license; copyright holder is the GitHub handle. Tracked data includes trimmed SEC EDGAR filings (public government data) and recorded Gemini outputs in test fixtures and evaluation results. | Decide whether the copyright line should use the handle or a legal name. Review the model provider's terms on publishing generated output before publication; this review does not give legal advice. |
| F6 | Info | Commit trailers name the AI assistant on 32 of 43 commits; the README states how AI assistance was used. Disclosure is consistent. | None. |
| F7 | Not checked | GitHub repository settings (secret scanning, push protection, branch protection, Actions permissions) could not be read: the GitHub CLI is not installed here. | The owner checks them in the GitHub UI before publication. |

## Options for F1

| Option | Effect | Cost |
|---|---|---|
| A. Accept | The address becomes visible in the commit history | None; nothing changes |
| B. Rewrite history (e.g. a mailmap-based rewrite) | The address disappears from history | Every commit hash changes: both frozen Phase 1 baseline tags, `phase2.5-complete`, and every commit named in result files, baselines, ADRs and PROGRESS would no longer match. This conflicts with the frozen-evidence rule. **Not recommended.** |
| C. Publish a new repository from a fresh snapshot | Public history starts clean; this repository stays private as the evidence archive | Public commits no longer match the hashes named in the docs and result files; provenance must be explained |

**Recommendation:** A, if the owner is comfortable with that address being public; otherwise C. Independently of the choice, the GitHub email privacy settings ("Keep my email addresses private", "Block command line pushes that expose my email") prevent recurrence; they are the owner's account settings.

## Before publication (owner checklist)

1. Decide F1 (A or C).
2. Decide F3 (replace the fixtures, or accept scanner warnings).
3. Confirm the license holder name (F5) and the provider-terms question.
4. Check the GitHub settings (F7).
5. Re-run this review at the commit to be published.
