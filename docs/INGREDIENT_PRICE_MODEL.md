# Grocery ingredient price estimator

This PyTorch workflow preprocesses `grocery_products_eur.csv`, trains a text-and-quantity regression model, and estimates recipe ingredient costs. It runs locally and uses the existing Open Food Facts names/categories; it does not call an external translator or send data elsewhere.

## Install and train

```bash
python -m pip install -r CuisineAZ/requirements-ingredient-price-model.txt
python CuisineAZ/extract_grocery_prices.py
python CuisineAZ/enrich_grocery_prices_with_openfoodfacts.py
python CuisineAZ/train_ingredient_price_model.py train
```

The large `grocery_products_eur.csv` and Open Food Facts export are local input
files and are not included in Git. Put `grocery_products_eur.csv` in the
project root before training. Enrichment matches product barcodes against the
local Open Food Facts export and adds generic names and categories. Training
requires a recognized food category, so non-food products and products without
enough category information are excluded rather than guessed. It defaults to
the most recent 365 days and France. It resolves the source OSM location IDs
to countries with Nominatim and caches those results in
`.ingredient_price_country_cache.json`. This needs internet access on the first
run; subsequent runs reuse the cache. Use `--start-date`, `--end-date`, and
`--country` to change the scope, or `--all-countries` to disable the country
filter.

The script writes `grocery_products_training.csv` with normalized names,
categories, quantities in kg/l/pieces, and package prices in EUR. It also
writes `grocery_products_price_audit.csv`, which reports each in-scope clean
row, its comparison group and robust unit-price bounds. It compares by
normalized ingredient and unit when there are at least five observations,
otherwise falls back to a sufficiently populated, specific food category.
Prices outside 1.5 times the interquartile range on log unit prices are flagged
as outliers and excluded from training; rows with too few comparable
observations are marked `insufficient_comparables` and retained. The default
split holds out product codes so observations of one barcode do not appear in
both train and validation sets. The default checkpoint path is
`CuisineAZ/ingredient_price_model_hybrid_20epoch.pt`, which is also the
processor's default estimator.

For example, to train on a different recent window and country:

```bash
python CuisineAZ/train_ingredient_price_model.py train \
  --start-date 2025-01-01 --end-date 2025-12-31 --country France
```

## Estimate an ingredient cost

```bash
python CuisineAZ/train_ingredient_price_model.py estimate \
  --name "chicken breast" --quantity 300 --unit g
python CuisineAZ/train_ingredient_price_model.py estimate \
  --name "eggs" --quantity 3 --unit piece
```

Units accepted are `g`, `kg`, `ml`, `l`, `pc`, `pcs`, `piece`, and `pieces`. Quantity is converted to kg/l/pieces before inference. Optional `--categories` supplies a category hint.

## Data assumptions

- The target is the observed EUR price divided by normalized package quantity (EUR/kg, EUR/l, or EUR/piece). At inference, the estimator first uses the training-set median for an exact normalized ingredient/unit with at least three examples, then the most specific supplied category/unit median with at least five examples. PyTorch predicts the unit rate when neither lookup is supported. All results scale linearly to the requested amount. The validation report gives both hybrid and neural-only errors so the lookup contribution is visible.
- Barcode-matched Open Food Facts package quantities take precedence over sizes parsed from product titles, which can contain ambiguous decimal notation. If the two gram/ml amounts differ by a factor of about 1,000, the larger amount is used to correct likely misplaced decimal separators (for example, `0.250 g` versus `250 g`). When no clear barcode quantity exists, a single unambiguous package size is parsed. Explicit piece counts are retained as piece observations. Rows with ambiguous/missing quantity, missing ingredient name, or non-positive price are dropped rather than assigned a guessed unit.
- Ingredient text is accent-folded and common French food terms are mapped to English equivalents; common chicken-breast phrases are unified. Preparation and product-form descriptors such as fresh, frozen, canned, organic, and chopped are retained so those price-distinct forms are not collapsed together. Open Food Facts categories are additional text features. This is a conservative glossary, not a general-purpose translator.
- Categories, brand, store, region, and date are incomplete or not used as separate model features. The estimate is a broad historical EUR approximation; recipe quantities in g/ml should be converted to the corresponding accepted units.

The reported validation MAE is in EUR at the sampled package/quantity sizes; the median percentage error is also shown. Neither metric guarantees accuracy for rare ingredients or quantities far outside the training range.
