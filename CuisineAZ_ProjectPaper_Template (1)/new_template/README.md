# Project paper template

Adapted from the group's prior WFI project paper structure (same program,
same paper type), restructured for the CuisineAZ ingredient/COVID-recession
project.

## Compile

Needs a standard LaTeX distribution (TeX Live, MiKTeX, Overleaf). Uses
`natbib` + classic `bibtex`, not `biblatex`/`biber`, so it works even on a
minimal install.

```
pdflatex main.tex
bibtex main
pdflatex main.tex
pdflatex main.tex
```

On Overleaf: upload this whole folder as a project, set the compiler to
`pdfLaTeX`, and it should build as-is (with placeholders). Already
test-compiled locally (14 pages, no errors) -- see `sample_compiled_output.pdf`.

## Structure / who owns what (per the task sheet)

| File | Section | Owner |
|---|---|---|
| `Chapters/02_introduction.tex` | Introduction, motivation, problem, solution, research question | John (+ Subash for the research question wording) |
| `Chapters/03_literature_review.tex` | Literature review | Debasis |
| `Chapters/04_data_and_methodology.tex` | Technicality, site choice, mining hardships, data caveats | Muhammed |
| `Chapters/05_results.tex` | Findings | whoever runs the ingredient analysis |
| `Chapters/06_discussion.tex` | Interpretation, limitations | group |
| `Chapters/07_conclusion.tex` | Conclusion | group |
| `Chapters/08_affidavit.tex` | Declaration of academic integrity | everyone signs |
| `main.tex` | Title page, abstract, packages | edit title/authors/assessor |
| `references.bib` | Bibliography | add sources as you cite them |

## Before submitting

- Fill in every `[PLACEHOLDER]` in `main.tex` (title, surnames, matriculation
  numbers, semester, assessor name) and `Chapters/08_affidavit.tex`.
- Confirm with whoever supervises this seminar that this structure/format is
  acceptable -- it matches a prior accepted WFI project paper, but formats can
  differ by course.
- Re-check the affidavit wording against what you actually did -- don't leave
  in a claim about AI use (or its absence) that isn't true, given the
  no-AI-for-the-paper rule on the task sheet.
- Verify the bibliography placeholder entries (author/year) against the
  actual sources before citing them.
