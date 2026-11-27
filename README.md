# CuisineAZ recipe scraper

The scraper collects recipe metadata from CuisineAZ recipe pages listed in its
sitemaps. It respects `robots.txt` and stops if the site returns an access
challenge; it does not attempt to bypass one.

## Installation

From the project root, create and activate a Python environment, then install
the scraper dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r CuisineAZ/requirements.txt
```

The scraper translates French text locally using Argos Translate. Install its
French-to-English model once:

```bash
python CuisineAZ/scrape_cuisineaz_metadata.py --install-translation-model
```

The default scraper uses Python's HTTP client. `--selenium` is optional and
requires Chrome to be installed.

## Scrape one year

Replace `2019` in both dates to choose another year:

```bash
python CuisineAZ/scrape_cuisineaz_metadata.py \
  --start-date 2019-01-01 \
  --end-date 2019-12-31 \
  --confirm-large-scan
```

The date range is inclusive and uses each recipe URL's sitemap `lastmod` date.
The scraper creates separate files under `CuisineAZ/scrapped/`, for example:

- `cuisineaz_recipe_metadata_2019.csv`
- `cuisineaz_recipe_metadata_english_2019.csv`

The URL inventory is stored separately at
`CuisineAZ/cuisineaz_recipe_urls.csv`.

## Resume an interrupted run

Rerun the same year with `--resume` added. This continues using the yearly CSVs
and inventory instead of starting new outputs:

```bash
python CuisineAZ/scrape_cuisineaz_metadata.py \
  --start-date 2019-01-01 \
  --end-date 2019-12-31 \
  --confirm-large-scan \
  --resume
```

Keep the existing yearly output files when resuming. If the run reports that
completed inventory rows are missing from the yearly metadata output, restore
that output or refresh the corresponding inventory rows before retrying.

## Build the ingredient dataset

After scraping, run the ingredient processor separately:

```bash
python CuisineAZ/cuisineaz_ingredients.py
```

It reads the yearly French metadata CSVs in `CuisineAZ/scrapped/`, writes one
row per ingredient to `CuisineAZ/scrapped/ingredients.csv`, and adds an
`ingredient_pairs` column to each yearly French metadata file. Each pair is
stored as a JSON two-item array: `[amount, tokenized_item]`. For example:
`[["400 ml", "eau"], ["", "orange"]]`.

Recognized metric mass and volume amounts are normalized to grams or
millilitres (`kg`/`g`/`mg` and `l`/`cl`/`ml`). Other quantities are not
converted; their original text remains available in `ingredients.csv`, and
their pair amount is empty. The processor does not modify the English
translation CSVs and can be rerun to rebuild the dataset and pair column.
