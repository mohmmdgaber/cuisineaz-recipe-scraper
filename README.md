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
`[["400 ml", "eau"], ["1 piece", "orange"]]`.

Recognized metric mass and volume amounts are normalized to grams or
millilitres (`kg`/`g`/`mg` and `l`/`cl`/`ml`). Tablespoons and teaspoons are
converted using 15 ml per tablespoon and 5 ml per teaspoon; unqualified counted
ingredients are recorded in pieces. Other quantities are not converted; their
original text remains available in `ingredients.csv`.
`tokenized_item_translation` uses a local culinary glossary for known ingredient
phrases, then falls back to the local Argos French-to-English model. Add reviewed
phrase corrections to `cuisineaz_translation.py`; for example, both forms of
`vermicelle(s) de riz` are translated as `rice noodles`, and the common
`nid vermicelle de riz` phrase is translated as `rice vermicelli nest`.

The processor also looks up each item in the project-root
`grocery_prices_eur.csv` and adds `cost_eur`, `cost_status`,
`matched_price_category`, and `matched_price_date`. It uses the most recent
price date for a category and the median when that category has multiple
observations on the same date. Names are fuzzy-matched conservatively; ambiguous
or unmatched items have a blank cost. Costs are calculated only when ingredient
and price units are compatible: grams with price per kilogram, millilitres with
price per litre, or pieces with price per unit. Spoon measures convert to
millilitres, but are not converted to grams without ingredient-specific density
data. The processor does not modify the English recipe translation CSVs and can
be rerun to rebuild the dataset and pair column.

Run `python extract_grocery_prices.py` from the project root to export category
prices to `grocery_prices_eur.csv` and EUR product observations to
`grocery_products_eur.csv`. The category-price CSV also includes product
observations whenever the product name has a clear package size. Their
unit prices are normalized to euros per kilogram or litre, and the package size
is removed from the title for ingredient matching. For example, the 250 g
mascarpone product is exported as a per-kilogram price. Product rows remain in the separate product CSV even when their package size is
unknown. The ingredient processor can use product-name matches when no category
price matches. If the category price has incompatible units, it retries only an
exact product-title match with compatible units; it does not infer a conversion
between pieces, mass, or volume. A small explicit alias list maps known
equivalents for matching without deleting recipe ingredient rows. Check the
`matched_price_source` column in `ingredients.csv` when reviewing product-derived
costs.

### Optional local AI match review

Start a local Ollama service and pull a small multilingual model such as
`qwen2.5:3b`:

```bash
ollama pull qwen2.5:3b
python CuisineAZ/cuisineaz_local_matcher.py --model qwen2.5:3b
```

The matcher sends requests only to an Ollama server on `localhost`. It compares
unique unresolved ingredient names with a shortlist from the existing local
price catalog; it cannot invent a price or quantity. It writes suggestions to
`CuisineAZ/scrapped/ai_ingredient_match_suggestions.csv` with
`decision=review`. Inspect each candidate and change the decision to `approved`
only when its relation is `exact` or `equivalent`. Rerunning the suggestion
script reuses results when the model input and shortlist are unchanged, and
preserves the decision if the selected candidate is unchanged. The ingredient
processor uses approved candidates only when the recipe amount and candidate
price units are compatible. It rejects stale candidate IDs and unapproved or
`contains` relationships. Candidate IDs are constrained to the supplied
shortlist; any invalid model response is recorded with its response and shortlist
for review, and does not stop the rest of the run. Each completed suggestion is
saved to a checkpoint beside the output file, so rerunning the same command after
an interruption reuses completed classifications instead of repeating those
model requests. The checkpoint is removed after the final CSV is successfully
written.

The product price titles can be normalized using the local Open Food Facts
barcode export:

```bash
./.conda/bin/python enrich_grocery_prices_with_openfoodfacts.py
```

This streams the large tab-separated Open Food Facts file and builds a compact
SQLite lookup index on first run. It joins by barcode, uses the generic product
name as the canonical matching name, and can use Open Food Facts' package
quantity when the price record's product name does not provide one. It retains
the raw name, Open Food Facts categories, and match status for review. The
ingredient processor uses canonical names but does not treat a composite
product's listed sub-ingredients as separately priced items. Regenerate the
price CSVs before rerunning this enrichment step if the Open Prices source
changes.

To add ingredient costs to each yearly French recipe metadata row, run this
from the project root after rebuilding `ingredients.csv`:

```bash
./.conda/bin/python CuisineAZ/cuisineaz_recipe_costs.py
```

The script adds `ingredient_cost_tuples`, `ingredient_price_match_pct`,
`main_ingredient_type`, `main_ingredient_tuple`, and
`total_ingredient_cost_eur`. The first column is a JSON list of
`[tokenized_item, amount, cost_eur]` arrays; unmatched costs are `null`. The
percentage is the share of ingredient rows with `cost_status=matched`. The
main ingredient is the highest-cost price-matched item. Its tuple is a JSON
array of `[tokenized_item, amount, cost_eur]`; the type is assigned from food
families such as meat, fish/seafood, vegetables, fruit, dairy/eggs, and
grains/legumes. If no ingredient has a matched price, the type is `unknown
dish` and the tuple is empty. The total sums matched ingredient costs only, so
it is a partial subtotal when the percentage is below 100%. Recipes with no
ingredient rows have blank percentage and total fields. English translation
CSVs are not changed.

## Monthly recipe charts

The root-level `plot_monthly_recipe_costs.py` generates monthly cost,
ingredient, recipe-category, and recipe-time charts. Install dependencies
with `python -m pip install -r requirements.txt`, then run
`python plot_monthly_recipe_costs.py` after preparing compatible enriched
metadata and `ingredients.csv`. The script reads `CuisineAZ/scrapped/` when
that directory exists; otherwise it reads `scrapped/`. Its cost charts require
model-enriched metadata fields that are not present in the currently tracked
CSV files. The chart images below are generated snapshots; source datasets and
model files are not included.

`monthly_ingredient_amount_index_2017_2023.png` shows trailing 12-month,
recipe-count-weighted per-portion amounts for butter, cheese, eggs, and
chocolate, indexed to the pre-COVID weighted average (=100). The COVID-period
averages are 62%, 102%, 84%, and 58% of pre-COVID respectively.
`monthly_dessert_vs_non_dessert_share_2017_2023.png` shows trailing 12-month
recipe-count-weighted dessert shares, with pre-COVID reference lines and a
dotted, count-weighted linear trend over the COVID period. In the generated
data, the trend is -0.66 percentage points per month; individual months can
still rise. The non-dessert share is the complement and is only a proxy for
savory recipes.
