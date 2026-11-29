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
mascarpone product is exported as a per-kilogram price. Product rows remain in
the separate product CSV even when their package size is unknown. The ingredient
processor can use product-name matches when no category price matches; this
increases coverage but can introduce false matches for branded or processed
products, so check the `matched_price_source` column in `ingredients.csv` when
reviewing product-derived costs.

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
