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

By default, the processor also uses the
`CuisineAZ/ingredient_price_model_hybrid_20epoch.pt` checkpoint to estimate
costs for items without a confirmed grocery-price match. Install PyTorch with:

```bash
python -m pip install -r CuisineAZ/requirements-ingredient-price-model.txt
```

If the checkpoint is missing, create it from the project root with:

```bash
python CuisineAZ/train_ingredient_price_model.py train \
  --country France \
  --epochs 20 \
  --model-output CuisineAZ/ingredient_price_model_hybrid_20epoch.pt
```
Use `--price-model PATH` to select another checkpoint or `--no-price-model` to
disable these estimates.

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
Entries whose tokenized name has no usable ingredient words are skipped from
the derived `ingredients.csv` and `ingredient_pairs`; the original scraped
ingredient list remains unchanged, and the processor reports how many entries
it skipped.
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

The PyTorch fallback writes `model_estimated_cost_eur` and
`model_estimate_status` separately. It does not replace `cost_eur` or change
`cost_status`, so model predictions are not counted as confirmed grocery-price
matches or in confirmed recipe totals. It supports metric mass/volume and piece
amounts; unsupported quantities such as handfuls are left without a model
estimate.

Run `python CuisineAZ/extract_grocery_prices.py` from the project root to export
category prices to `grocery_prices_eur.csv` and EUR product observations to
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

The ingredient processor also adds `rough estimate match` and `rough cost`
columns to `ingredients.csv`. These are populated only for otherwise-unmatched
ingredients when the classified candidate is present in its saved shortlist,
exists in the current price catalog, has relation `exact`, `equivalent`, or
`contains`, and has model confidence of at least 0.5. Rejected, unrelated, and
no-match classifications are ignored. The rough match records the candidate,
relation, and confidence. Rough costs use the same latest EUR unit prices and
unit-compatibility checks as regular costs; the cost remains blank if the
quantity is missing or units cannot be safely converted. Rough costs are kept
separate and are not included in confirmed recipe cost totals.

The product price titles can be normalized using the local Open Food Facts
barcode export:

```bash
./.conda/bin/python CuisineAZ/enrich_grocery_prices_with_openfoodfacts.py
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
`main_ingredient_type`, `main_ingredient_tuple`, `total_ingredient_cost_eur`,
`ingredient_cost_tuples_with_estimates`, and
`total_ingredient_cost_eur_with_estimates`, `ingredient_cost_tuples_model_only`,
and `total_ingredient_cost_eur_model_only`. The original tuples and total use
confirmed matched prices only. The new tuples use a matched price when
available, otherwise the PyTorch estimate from `ingredients.csv`; each entry
is `[tokenized_item, amount, cost_eur, price_source]`, where `price_source` is
`matched`, `model_estimated`, or `unpriced`. The new total sums matched prices
and model estimates, leaving ingredients without either price out of the sum.
The percentage remains the share with `cost_status=matched`, not model
coverage. The main ingredient is still the highest-cost price-matched item.
Recipes with no ingredient rows have blank percentage and total fields.
English translation CSVs are not changed.

The model-only tuples run the PyTorch price model for every ingredient,
including ingredients with confirmed grocery-price matches. Each entry is
`[tokenized_item, amount, model_estimated_cost_eur, estimate_status]`.
Ingredients the model cannot estimate retain a `null` cost and their status;
the model-only total sums available model estimates without substituting
confirmed prices, so the total can be partial when some amounts or units are
unsupported. Use `--price-model PATH` to select the checkpoint; by default
`CuisineAZ/ingredient_price_model_hybrid_20epoch.pt` is used.

## Run tests

From the project root:

```bash
python -m unittest discover -s CuisineAZ -v
```

## Monthly recipe charts

The `CuisineAZ/plot_monthly_recipe_costs.py` script generates monthly cost,
ingredient, recipe-category, and recipe-time charts. Install dependencies
with `python -m pip install -r CuisineAZ/requirements.txt`, then run
`python CuisineAZ/plot_monthly_recipe_costs.py` after preparing compatible enriched
metadata and `ingredients.csv`. The script reads `CuisineAZ/scrapped/` when
that directory exists; otherwise it reads `scrapped/`. Its cost charts require
model-enriched metadata fields that are not present in the currently tracked
CSV files. Chart outputs default to `CuisineAZ/charts/`; the raw price exports
and 14 GB Open Food Facts source remain local-only.

[`monthly_ingredient_amount_index_2017_2023.png`](charts/monthly_ingredient_amount_index_2017_2023.png)
shows trailing 12-month, recipe-count-weighted per-portion amounts for butter,
cheese, eggs, and chocolate, indexed to the pre-COVID weighted average (=100).
The COVID-period averages are 62%, 102%, 84%, and 58% of pre-COVID respectively.
[`monthly_dessert_vs_non_dessert_share_2017_2023.png`](charts/monthly_dessert_vs_non_dessert_share_2017_2023.png)
shows trailing 12-month recipe-count-weighted dessert shares, with pre-COVID
reference lines and a dotted, count-weighted linear trend over the COVID
period. In the generated data, the trend is -0.66 percentage points per month;
individual months can still rise. The non-dessert share is the complement and
is only a proxy for savory recipes.
