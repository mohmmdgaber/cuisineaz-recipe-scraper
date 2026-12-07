from __future__ import annotations

import argparse
import csv
import json
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Sequence

import matplotlib

matplotlib.use("Agg")

from matplotlib.axes import Axes
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter

ROOT = Path(__file__).resolve().parent
CHARTS_DIR = ROOT / "charts"
CUISINEAZ_SCRAPPED_DIR = ROOT / "CuisineAZ" / "scrapped"
DEFAULT_SCRAPPED_DIR = (
    CUISINEAZ_SCRAPPED_DIR
    if CUISINEAZ_SCRAPPED_DIR.is_dir()
    else ROOT / "scrapped"
)
DEFAULT_OUTPUT = CHARTS_DIR / "monthly_average_recipe_costs_2017_2023.png"
DEFAULT_MATCH_PCT_OUTPUT = (
    CHARTS_DIR / "monthly_average_ingredient_price_match_pct_2017_2023.png"
)
DEFAULT_MODEL_ONLY_OUTPUT = (
    CHARTS_DIR / "monthly_average_recipe_costs_model_only_2017_2023.png"
)
DEFAULT_INGREDIENT_AMOUNT_OUTPUT = (
    CHARTS_DIR / "monthly_ingredient_amount_index_2017_2023.png"
)
DEFAULT_DESSERT_MEAL_OUTPUT = (
    CHARTS_DIR / "monthly_dessert_vs_non_dessert_share_2017_2023.png"
)
DEFAULT_INGREDIENT_COUNT_OUTPUT = (
    CHARTS_DIR / "monthly_average_ingredient_count_2017_2023.png"
)
DEFAULT_RECIPE_TYPE_MIX_OUTPUT = (
    CHARTS_DIR / "monthly_recipe_type_mix_vs_2017_2019_baseline_2017_2023.png"
)
DEFAULT_RECIPE_TIMES_OUTPUT = (
    CHARTS_DIR / "monthly_average_prep_and_cook_times_2017_2023.png"
)
DEFAULT_PIZZA_COUNT_OUTPUT = CHARTS_DIR / "monthly_pizza_recipe_count_2017_2023.png"
DEFAULT_SUSHI_COUNT_OUTPUT = CHARTS_DIR / "monthly_sushi_recipe_count_2017_2023.png"
DEFAULT_CUISINE_COUNT_OUTPUT = (
    CHARTS_DIR / "quarterly_inferred_cuisine_distribution_2017_2023.png"
)
DEFAULT_DIETARY_SHARE_OUTPUT = (
    CHARTS_DIR / "monthly_vegan_vegetarian_meat_percentages_2017_2023.png"
)
DEFAULT_PICNIC_SHARE_OUTPUT = (
    CHARTS_DIR / "monthly_picnic_recipe_percentage_2017_2023.png"
)
START_YEAR = 2017
END_YEAR = 2023
COVID_START = date(2020, 3, 1)
COVID_END = date(2022, 1, 1)
METADATA_PATTERN = re.compile(r"^cuisineaz_recipe_metadata_\d{4}\.csv$")
PRICED_SOURCES = {"matched", "model_estimated"}
TRACKED_INGREDIENTS = (
    "butter",
    "chicken breast",
    "eggs",
    "cheese",
    "ground beef",
    "salmon",
    "chocolate",
)
PLOTTED_INGREDIENTS = ("butter", "cheese", "eggs", "chocolate")
_INGREDIENT_PATTERNS = {
    "butter": re.compile(r"\b(?:butter|beurre)\b"),
    "chicken breast": re.compile(
        r"\b(?:chicken breasts?|breast of chicken|chicken fillets?|"
        r"chicken filets?|filets? de poulet)\b"
    ),
    "eggs": re.compile(r"\b(?:eggs?|oeufs?)\b"),
    "cheese": re.compile(
        r"\b(?:cheese|fromage|mozzarella|ricotta|parmesan|parmigiano|"
        r"cheddar|brie|camembert|emmental|gruyere|roquefort|comte|feta|"
        r"raclette|gorgonzola|reblochon|cantal|gouda|tomme|mascarpone|"
        r"pecorino|halloumi|stilton|edam|beaufort|bleu|boursin|brocciu|"
        r"cancoillotte|chaource|chevre|coulommiers|mimolette|munster|"
        r"morbier|vacherin|taleggio|provolone|burrata|fontina|havarti|"
        r"colby|epoisses|pont leveque|saint nectaire|saint marcellin)\b"
    ),
    "ground beef": re.compile(
        r"\b(?:ground beef|minced beef|beef mince|hache de boeuf|"
        r"boeuf hache)\b"
    ),
    "salmon": re.compile(r"\b(?:salmon|saumon)\b"),
    "chocolate": re.compile(r"\b(?:chocolate|chocolat)\b"),
}
_AMOUNT_PATTERN = re.compile(
    r"^\s*(?P<number>\d+(?:[.,]\d+)?|\d+\s*/\s*\d+)\s*"
    r"(?P<unit>g|kg|ml|l|pieces?|pcs?|units?)\s*$",
    re.IGNORECASE,
)
_DURATION_PATTERN = re.compile(
    r"^P(?:(?P<days>\d+)D)?"
    r"(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$"
)
_AMOUNT_UNITS = {
    "g": ("mass", "g", Decimal("1")),
    "kg": ("mass", "g", Decimal("1000")),
    "ml": ("volume", "ml", Decimal("1")),
    "l": ("volume", "ml", Decimal("1000")),
    "piece": ("count", "pieces", Decimal("1")),
    "pieces": ("count", "pieces", Decimal("1")),
    "pc": ("count", "pieces", Decimal("1")),
    "pcs": ("count", "pieces", Decimal("1")),
    "unit": ("count", "pieces", Decimal("1")),
    "units": ("count", "pieces", Decimal("1")),
}
_AMOUNT_DIMENSION_PREFERENCE = ("mass", "count", "volume")
RECIPE_TYPE_LABEL_PATTERNS = {
    "Quick recipes": re.compile(r"\brapides?\b"),
    "Breakfast and snacks": re.compile(r"\b(?:petit dejeuner|gouter)\b"),
    "Traditional dishes": re.compile(r"\bplats? traditionnels?\b"),
    "Cakes": re.compile(r"\bgateaux?\b"),
}
_PIZZA_PATTERN = re.compile(r"\bpizzas?\b")
_PIZZA_DOUGH_PATTERN = re.compile(
    r"^(?:recette(?:\s+de)?\s+)?pate\b.*\bpizza\b"
)
_SUSHI_PATTERN = re.compile(r"\bsushis?\b")
_CUISINE_PATTERNS = {
    "Caribbean": re.compile(
        r"\b(?:antillais(?:e|es)?|caribbean|creole|jamaican)\b"
    ),
    "Chinese": re.compile(r"\b(?:chinois(?:e|es)?|chinese)\b"),
    "French": re.compile(r"\b(?:francais(?:e|es)?|french)\b"),
    "Greek": re.compile(r"\b(?:grec(?:que|ques)?|greek|moussaka)\b"),
    "Indian": re.compile(
        r"\b(?:indien(?:ne|nes)?|indian|tandoori|masala|naan|tikka|biryani)\b"
    ),
    "Italian": re.compile(
        r"\b(?:italien(?:ne|nes)?|italian|pasta|pates?|pizzas?|risotto|"
        r"tiramisu|lasagne|pesto)\b"
    ),
    "Japanese": re.compile(
        r"\b(?:japonais(?:e|es)?|japanese|sushi|maki|ramen|teriyaki)\b"
    ),
    "Korean": re.compile(r"\b(?:coreen(?:ne|nes)?|korean|kimchi|bulgogi)\b"),
    "Lebanese": re.compile(r"\b(?:libanais(?:e|es)?|lebanese|taboule libanais)\b"),
    "Mexican": re.compile(
        r"\b(?:mexicain(?:e|es)?|mexican|tacos?|burritos?|quesadillas?|"
        r"enchiladas?|guacamole)\b"
    ),
    "North African / Middle Eastern": re.compile(
        r"\b(?:marocain(?:e|es)?|moroccan|couscous|tajines?|maghreb|"
        r"oriental(?:e|es)?|algerien(?:ne|nes)?|tunisien(?:ne|nes)?)\b"
    ),
    "Portuguese": re.compile(r"\b(?:portugais(?:e|es)?|portuguese|bacalhau)\b"),
    "Spanish": re.compile(
        r"\b(?:espagnol(?:e|es)?|spanish|paella|tapas)\b"
    ),
    "Thai": re.compile(r"\b(?:thai|thailandais(?:e|es)?|pad thai)\b"),
    "Turkish / Middle Eastern": re.compile(
        r"\b(?:turc(?:que|ques)?|turkish|kebab)\b"
    ),
    "Vietnamese": re.compile(
        r"\b(?:vietnamien(?:ne|nes)?|vietnamese|nems?|pho)\b"
    ),
}
_VEGAN_PATTERN = re.compile(r"\b(?:vegan|vegetalien(?:ne|nes|s)?)\b")
_VEGETARIAN_PATTERN = re.compile(r"\bvegetarien(?:ne|nes|s)?\b")
_NO_MEAT_PATTERN = re.compile(
    r"\b(?:sans viande|sans viandes|without meat|no meat|meat[- ]free)\b"
)
_MEAT_RECIPE_PATTERN = re.compile(
    r"\b(?:viandes?|meat|beef|boeuf|pork|porc|chicken|poulet|turkey|"
    r"dinde|lamb|agneau|veal|veau|duck|canard|goose|oie|rabbit|lapin|"
    r"ham|jambon|bacon|lard|sausage|saucisse|charcuterie|steak|boudin|"
    r"chorizo|merguez|saucisson|salami|foie gras)\b"
)
_PICNIC_OUTDOORS_PATTERN = re.compile(
    r"\b(?:picnics?|pique[\s-]?niques?|outdoors?|outside|plein air|"
    r"grand air|exterieur|dehors|camping)\b"
)
_PICNIC_FOOD_PATTERN = re.compile(
    r"\b(?:sandwich(?:es|s)?|hot[\s-]?dogs?|wraps?|paninis?|bagels?|"
    r"tartines?|bentos?|lunch[\s-]?box(?:es)?)\b"
)


@dataclass(frozen=True)
class MonthlyCostSummary:
    average_costs_eur: dict[date, Decimal]
    recipe_counts: dict[date, int]
    average_match_percentages: dict[date, Decimal]
    match_pct_recipe_counts: dict[date, int]
    average_model_only_costs_eur: dict[date, Decimal]
    model_only_recipe_counts: dict[date, int]
    included_recipe_count: int
    excluded_unpriced_count: int
    match_pct_included_recipe_count: int
    missing_match_pct_count: int
    model_only_included_recipe_count: int
    missing_model_only_total_count: int
    recipes_without_positive_yield_count: int
    skipped_invalid_date_count: int


@dataclass(frozen=True)
class IngredientAmountSummary:
    average_amounts_by_month: dict[date, dict[str, float]]
    indices_by_month: dict[date, dict[str, float]]
    monthly_valid_recipe_counts: dict[date, dict[str, int]]
    units: dict[str, str]
    baseline_average_amounts: dict[str, float]


@dataclass(frozen=True)
class DessertMealSummary:
    dessert_shares_by_month: dict[date, float]
    non_dessert_shares_by_month: dict[date, float]
    recipe_counts: dict[date, int]


@dataclass(frozen=True)
class RecipeFamilyCountSummary:
    recipe_counts_by_month: dict[date, int]
    all_recipe_counts_by_month: dict[date, int]


@dataclass(frozen=True)
class CuisineDistributionSummary:
    recipe_counts_by_cuisine_and_quarter: dict[date, dict[str, int]]
    classified_recipe_counts_by_quarter: dict[date, int]
    total_recipe_counts_by_quarter: dict[date, int]


@dataclass(frozen=True)
class DietaryRecipeShareSummary:
    recipe_counts_by_type_and_month: dict[date, dict[str, int]]
    total_recipe_counts_by_month: dict[date, int]


@dataclass(frozen=True)
class PicnicRecipeShareSummary:
    picnic_recipe_counts_by_month: dict[date, int]
    total_recipe_counts_by_month: dict[date, int]


@dataclass(frozen=True)
class IngredientCountSummary:
    average_ingredient_counts_by_month: dict[date, float]
    recipe_counts: dict[date, int]


@dataclass(frozen=True)
class RecipeTypeMixSummary:
    share_changes_by_month: dict[date, dict[str, float]]
    recipe_counts_by_month: dict[date, int]
    baseline_shares_by_calendar_month: dict[int, dict[str, float]]


@dataclass(frozen=True)
class MonthlyRecipeTimeSummary:
    average_prep_times_minutes: dict[date, float]
    average_cook_times_minutes: dict[date, float]
    prep_time_recipe_counts: dict[date, int]
    cook_time_recipe_counts: dict[date, int]


def _highlight_covid_period(axis: Axes) -> None:
    axis.axvspan(
        COVID_START,
        COVID_END,
        color="gray",
        alpha=0.15,
        zorder=0,
    )
    axis.text(
        date(2021, 1, 1),
        0.97,
        "COVID period (Mar 2020–Dec 2021)",
        transform=axis.get_xaxis_transform(),
        ha="center",
        va="top",
        fontsize=8,
        color="dimgray",
    )


def _normalize_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return (
        normalized.encode("ascii", "ignore")
        .decode("ascii")
        .casefold()
        .strip()
    )


def _matching_ingredients(row: dict[str, str]) -> tuple[str, ...]:
    name = " ".join(
        (
            row.get("tokenized_item_translation", ""),
            row.get("tokenized_item", ""),
        )
    )
    normalized_name = _normalize_label(name)
    matches = [
        ingredient
        for ingredient in TRACKED_INGREDIENTS
        if _INGREDIENT_PATTERNS[ingredient].search(normalized_name)
    ]
    if "butter" in matches and re.search(
        r"\b(?:cocoa|cacao|peanut|hazelnut|almond|cashew|shea|nut)\b",
        normalized_name,
    ):
        matches.remove("butter")
    if "eggs" in matches and re.search(
        r"\b(?:easter|chocolate|salmon|roe)\b",
        normalized_name,
    ):
        matches.remove("eggs")
    if "salmon" in matches and re.search(r"\b(?:eggs?|roe)\b", normalized_name):
        matches.remove("salmon")
    return tuple(matches)


def _parse_ingredient_amount(
    amount: str,
) -> tuple[Decimal, str, str] | None:
    match = _AMOUNT_PATTERN.fullmatch(amount)
    if match is None:
        return None

    number = match.group("number").replace(",", ".")
    if "/" in number:
        numerator, denominator = number.split("/", 1)
        divisor = Decimal(denominator.strip())
        if divisor == 0:
            return None
        quantity = Decimal(numerator.strip()) / divisor
    else:
        quantity = Decimal(number)

    unit_key = match.group("unit").casefold()
    dimension, canonical_unit, multiplier = _AMOUNT_UNITS[unit_key]
    return quantity * multiplier, dimension, canonical_unit


def _parse_recipe_yield(value: str) -> Decimal | None:
    value = value.strip()
    if not value:
        return None
    try:
        recipe_yield = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"Invalid recipe yield: {value!r}") from error
    if not recipe_yield.is_finite() or recipe_yield < 0:
        raise ValueError(f"Invalid recipe yield: {value!r}")
    return recipe_yield


def _parse_iso_duration_minutes(duration: str) -> Decimal:
    match = _DURATION_PATTERN.fullmatch(duration)
    if match is None:
        raise ValueError(f"Invalid ISO 8601 duration: {duration!r}")
    components = match.groupdict()
    if not any(value is not None for value in components.values()):
        raise ValueError(f"Invalid ISO 8601 duration: {duration!r}")
    if "T" in duration and not any(
        components[component] is not None
        for component in ("hours", "minutes", "seconds")
    ):
        raise ValueError(f"Invalid ISO 8601 duration: {duration!r}")

    return (
        Decimal(match.group("days") or "0") * Decimal("1440")
        + Decimal(match.group("hours") or "0") * Decimal("60")
        + Decimal(match.group("minutes") or "0")
        + Decimal(match.group("seconds") or "0") / Decimal("60")
    )


def _is_dessert_label(label: str) -> bool:
    normalized = _normalize_label(label)
    if re.search(r"\bsale(?:e|es|s)?\b", normalized):
        return False
    if re.search(r"\b(?:dessert|desserts)\b", normalized):
        return True
    if re.search(
        r"\b(?:gateau|gateaux|patisserie|patisseries|cake|cakes|pastry|"
        r"pastries)\b",
        normalized,
    ):
        return True
    return re.search(r"\b(?:tarte|tartes|tart|tarts)\b", normalized) is not None


def _is_pizza_recipe(title: str, labels: Sequence[str]) -> bool:
    normalized_title = _normalize_label(title)
    if _PIZZA_DOUGH_PATTERN.search(normalized_title):
        return False
    if _PIZZA_PATTERN.search(normalized_title):
        return True
    return any(
        _PIZZA_PATTERN.search(normalized_label)
        and not _PIZZA_DOUGH_PATTERN.search(normalized_label)
        for normalized_label in (_normalize_label(label) for label in labels)
    )


def _is_sushi_recipe(title: str, labels: Sequence[str]) -> bool:
    return any(
        _SUSHI_PATTERN.search(_normalize_label(value))
        for value in (title, *labels)
    )


def _recipe_labels(
    row: dict[str, str],
    metadata_path: Path,
    row_number: int,
) -> list[str]:
    labels: list[str] = []
    for column in ("categories", "tags"):
        try:
            values = json.loads(row.get(column) or "[]")
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid {column} JSON in {metadata_path}, "
                f"row {row_number}."
            ) from error
        if not isinstance(values, list):
            raise ValueError(
                f"Expected {column} to be a JSON list in "
                f"{metadata_path}, row {row_number}."
            )
        labels.extend(str(value) for value in values)
    return labels


def _infer_recipe_cuisine(labels: Sequence[str]) -> str:
    matches = {
        cuisine
        for cuisine, pattern in _CUISINE_PATTERNS.items()
        if any(pattern.search(_normalize_label(label)) for label in labels)
    }
    if not matches:
        return "Unclassified"
    if len(matches) > 1:
        return "Multiple cuisines"
    return next(iter(matches))


def _classify_diet_type(title: str, labels: Sequence[str]) -> str | None:
    normalized_values = [
        _normalize_label(value) for value in (title, *labels)
    ]
    if any(_VEGAN_PATTERN.search(value) for value in normalized_values):
        return "Vegan"
    if any(_VEGETARIAN_PATTERN.search(value) for value in normalized_values):
        return "Vegetarian"
    if any(_NO_MEAT_PATTERN.search(value) for value in normalized_values):
        return None
    if any(_MEAT_RECIPE_PATTERN.search(value) for value in normalized_values):
        return "Meat"
    return None


def _is_picnic_related_recipe(
    title: str,
    labels: Sequence[str],
    description: str,
) -> bool:
    title_and_labels = [
        _normalize_label(value) for value in (title, *labels)
    ]
    if any(
        _PICNIC_OUTDOORS_PATTERN.search(value)
        for value in (*title_and_labels, _normalize_label(description))
    ):
        return True
    return any(
        _PICNIC_FOOD_PATTERN.search(value)
        for value in title_and_labels
    )


def _metadata_files(scrapped_dir: Path) -> list[Path]:
    if not scrapped_dir.is_dir():
        raise FileNotFoundError(f"Metadata directory not found: {scrapped_dir}")
    return sorted(
        path
        for path in scrapped_dir.iterdir()
        if path.is_file() and METADATA_PATTERN.fullmatch(path.name)
    )


def average_ingredient_amounts_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
    ingredients_path: Path | None = None,
) -> IngredientAmountSummary:
    """Calculate monthly per-portion amounts against a 2017–2019 baseline."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    ingredients_path = ingredients_path or scrapped_dir / "ingredients.csv"
    if not ingredients_path.is_file():
        raise FileNotFoundError(
            f"Ingredient dataset not found: {ingredients_path}"
        )

    recipe_dates: dict[str, date] = {}
    recipe_yields: dict[str, Decimal | None] = {}
    monthly_portion_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"url", "date_published", "recipe_yield"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue
                recipe_url = (row.get("url") or "").strip()
                if not recipe_url:
                    raise ValueError(
                        f"Missing recipe URL in {metadata_path}, row {row_number}."
                    )
                if recipe_url in recipe_dates:
                    raise ValueError(
                        f"Duplicate recipe URL {recipe_url!r} in the metadata "
                        f"files for {START_YEAR}–{END_YEAR}."
                    )
                recipe_dates[recipe_url] = published
                try:
                    recipe_yield = _parse_recipe_yield(
                        row.get("recipe_yield") or ""
                    )
                except ValueError as error:
                    raise ValueError(
                        f"Invalid recipe yield in {metadata_path}, "
                        f"row {row_number}."
                    ) from error
                recipe_yields[recipe_url] = recipe_yield
                if recipe_yield is not None and recipe_yield > 0:
                    monthly_portion_recipe_counts[
                        date(published.year, published.month, 1)
                    ] += 1

    if not recipe_dates:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )
    if not monthly_portion_recipe_counts:
        raise ValueError(
            f"No recipes with a positive yield were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    ingredient_rows: list[
        tuple[str, str, tuple[Decimal, str, str] | None]
    ] = []
    dimension_counts: dict[str, dict[str, int]] = {
        ingredient: defaultdict(int) for ingredient in TRACKED_INGREDIENTS
    }
    with ingredients_path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        required_fields = {
            "recipe_url",
            "amount",
            "tokenized_item",
            "tokenized_item_translation",
        }
        missing_fields = required_fields - set(reader.fieldnames or ())
        if missing_fields:
            raise ValueError(
                f"{ingredients_path} is missing required columns: "
                f"{', '.join(sorted(missing_fields))}."
            )
        for row in reader:
            recipe_url = (row.get("recipe_url") or "").strip()
            if recipe_url not in recipe_dates:
                continue
            recipe_yield = recipe_yields[recipe_url]
            if recipe_yield is None or recipe_yield <= 0:
                continue
            matches = _matching_ingredients(row)
            if not matches:
                continue
            parsed_amount = _parse_ingredient_amount(row.get("amount") or "")
            for ingredient in matches:
                ingredient_rows.append((recipe_url, ingredient, parsed_amount))
                if parsed_amount is not None:
                    dimension_counts[ingredient][parsed_amount[1]] += 1

    dimensions: dict[str, str] = {}
    units: dict[str, str] = {}
    for ingredient, counts in dimension_counts.items():
        if counts:
            dimensions[ingredient] = max(
                counts,
                key=lambda dimension: (
                    counts[dimension],
                    -_AMOUNT_DIMENSION_PREFERENCE.index(dimension),
                ),
            )

    recipe_amounts: dict[str, dict[str, Decimal]] = {
        ingredient: defaultdict(Decimal) for ingredient in TRACKED_INGREDIENTS
    }
    invalid_recipe_amounts: dict[str, set[str]] = {
        ingredient: set() for ingredient in TRACKED_INGREDIENTS
    }
    for recipe_url, ingredient, parsed_amount in ingredient_rows:
        dimension = dimensions.get(ingredient)
        if dimension is None or parsed_amount is None or parsed_amount[1] != dimension:
            invalid_recipe_amounts[ingredient].add(recipe_url)
            continue
        recipe_amounts[ingredient][recipe_url] += parsed_amount[0]
        units[ingredient] = parsed_amount[2]

    monthly_amount_totals: dict[str, dict[date, Decimal]] = {
        ingredient: defaultdict(Decimal) for ingredient in TRACKED_INGREDIENTS
    }
    monthly_valid_recipe_counts: dict[str, dict[date, int]] = {
        ingredient: defaultdict(int) for ingredient in TRACKED_INGREDIENTS
    }
    for ingredient in TRACKED_INGREDIENTS:
        for recipe_url, published in recipe_dates.items():
            month = date(published.year, published.month, 1)
            recipe_yield = recipe_yields[recipe_url]
            if recipe_yield is None or recipe_yield <= 0:
                continue
            if recipe_url in invalid_recipe_amounts[ingredient]:
                continue
            monthly_valid_recipe_counts[ingredient][month] += 1
            monthly_amount_totals[ingredient][month] += recipe_amounts[
                ingredient
            ].get(recipe_url, Decimal("0")) / recipe_yield

    average_amounts_by_month: dict[date, dict[str, float]] = defaultdict(dict)
    indices_by_month: dict[date, dict[str, float]] = defaultdict(dict)
    baseline_average_amounts: dict[str, float] = {}
    for ingredient in TRACKED_INGREDIENTS:
        baseline_total = Decimal("0")
        baseline_count = 0
        for month, total in monthly_amount_totals[ingredient].items():
            count = monthly_valid_recipe_counts[ingredient][month]
            if count == 0:
                continue
            average = total / count
            average_amounts_by_month[month][ingredient] = float(average)
            if START_YEAR <= month.year <= 2019:
                baseline_total += total
                baseline_count += count
        if baseline_count == 0:
            continue
        baseline = baseline_total / baseline_count
        if baseline <= 0:
            continue
        baseline_average_amounts[ingredient] = float(baseline)
        for month, average_by_ingredient in average_amounts_by_month.items():
            if ingredient in average_by_ingredient:
                indices_by_month[month][ingredient] = (
                    average_by_ingredient[ingredient] / float(baseline) * 100
                )

    return IngredientAmountSummary(
        average_amounts_by_month=dict(average_amounts_by_month),
        indices_by_month=dict(indices_by_month),
        monthly_valid_recipe_counts={
            month: {
                ingredient: counts[month]
                for ingredient, counts in monthly_valid_recipe_counts.items()
                if counts.get(month, 0)
            }
            for month in monthly_portion_recipe_counts
        },
        units=units,
        baseline_average_amounts=baseline_average_amounts,
    )


def _weighted_ingredient_average_for_period(
    summary: IngredientAmountSummary,
    ingredient: str,
    start: date,
    end: date,
) -> tuple[float, int]:
    months = [
        month
        for month, amounts in summary.average_amounts_by_month.items()
        if start <= month < end
        and ingredient in amounts
        and summary.monthly_valid_recipe_counts.get(month, {}).get(
            ingredient,
            0,
        )
        > 0
    ]
    recipe_count = sum(
        summary.monthly_valid_recipe_counts[month][ingredient]
        for month in months
    )
    if not recipe_count:
        return math.nan, 0
    total_amount = sum(
        summary.average_amounts_by_month[month][ingredient]
        * summary.monthly_valid_recipe_counts[month][ingredient]
        for month in months
    )
    return total_amount / recipe_count, recipe_count


def _trailing_12_month_ingredient_indices(
    summary: IngredientAmountSummary,
    ingredient: str,
    months: Sequence[date],
    baseline_average: float,
) -> list[float]:
    indices = []
    for index, _month in enumerate(months):
        window = months[max(0, index - 11) : index + 1]
        included_months = [
            month
            for month in window
            if ingredient in summary.average_amounts_by_month.get(month, {})
            and summary.monthly_valid_recipe_counts.get(month, {}).get(
                ingredient,
                0,
            )
            > 0
        ]
        recipe_count = sum(
            summary.monthly_valid_recipe_counts[month][ingredient]
            for month in included_months
        )
        total_amount = sum(
            summary.average_amounts_by_month[month][ingredient]
            * summary.monthly_valid_recipe_counts[month][ingredient]
            for month in included_months
        )
        indices.append(
            total_amount / recipe_count / baseline_average * 100
            if recipe_count and baseline_average > 0
            else math.nan
        )
    return indices


def plot_monthly_ingredient_amount_index(
    summary: IngredientAmountSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    covid_indices = []
    for ingredient in PLOTTED_INGREDIENTS:
        pre_covid_average, pre_covid_count = (
            _weighted_ingredient_average_for_period(
                summary,
                ingredient,
                date(START_YEAR, 1, 1),
                COVID_START,
            )
        )
        covid_average, covid_count = _weighted_ingredient_average_for_period(
            summary,
            ingredient,
            COVID_START,
            COVID_END,
        )
        if pre_covid_count and pre_covid_average > 0 and covid_count:
            covid_indices.append(
                f"{ingredient} {covid_average / pre_covid_average * 100:.0f}%"
            )
        else:
            covid_indices.append(f"{ingredient} n/a")
        values = _trailing_12_month_ingredient_indices(
            summary,
            ingredient,
            months,
            pre_covid_average,
        )
        unit = summary.units.get(ingredient, "unit unavailable")
        axis.plot(
            months,
            values,
            marker="o",
            markersize=3,
            linewidth=1.5,
            label=f"{ingredient} ({unit})",
        )

    axis.axhline(
        100,
        color="dimgray",
        linestyle="--",
        linewidth=1,
        label="Pre-COVID weighted average = 100",
    )
    axis.set_title(
        "12-month rolling ingredient amount per portion (pre-COVID = 100)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("12-month weighted amount index (pre-COVID = 100)")
    axis.set_yscale("symlog", linthresh=10)
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper right", ncol=2)
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    figure.text(
        0.5,
        0.015,
        (
            "COVID weighted amounts vs pre-COVID: "
            f"{'; '.join(covid_indices)}.\n"
            "12-month averages use valid per-portion recipe counts; missing "
            "ingredients count as zero, while invalid yields and incomparable "
            "units are excluded."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def average_dessert_shares_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> DessertMealSummary:
    """Calculate monthly dessert and non-dessert shares from recipe labels."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    monthly_recipe_counts: dict[date, int] = defaultdict(int)
    monthly_dessert_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"date_published", "categories", "tags"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue
                labels = _recipe_labels(row, metadata_path, row_number)
                month = date(published.year, published.month, 1)
                monthly_recipe_counts[month] += 1
                if any(_is_dessert_label(label) for label in labels):
                    monthly_dessert_counts[month] += 1

    if not monthly_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    dessert_shares = {
        month: monthly_dessert_counts.get(month, 0) * 100 / count
        for month, count in monthly_recipe_counts.items()
    }
    non_dessert_shares = {
        month: 100 - share for month, share in dessert_shares.items()
    }
    return DessertMealSummary(
        dessert_shares_by_month=dessert_shares,
        non_dessert_shares_by_month=non_dessert_shares,
        recipe_counts=dict(monthly_recipe_counts),
    )


def _weighted_dessert_share_for_period(
    summary: DessertMealSummary,
    start: date,
    end: date,
) -> tuple[float, int]:
    months = [
        month
        for month, share in summary.dessert_shares_by_month.items()
        if start <= month < end
        and summary.recipe_counts.get(month, 0) > 0
    ]
    recipe_count = sum(summary.recipe_counts[month] for month in months)
    if not recipe_count:
        return math.nan, 0
    weighted_share = sum(
        summary.dessert_shares_by_month[month] * summary.recipe_counts[month]
        for month in months
    )
    return weighted_share / recipe_count, recipe_count


def _trailing_12_month_dessert_shares(
    summary: DessertMealSummary,
    months: Sequence[date],
) -> tuple[list[float], list[float]]:
    dessert_shares = []
    non_dessert_shares = []
    for index, _month in enumerate(months):
        window = months[max(0, index - 11) : index + 1]
        included_months = [
            month
            for month in window
            if month in summary.dessert_shares_by_month
            and summary.recipe_counts.get(month, 0) > 0
        ]
        recipe_count = sum(summary.recipe_counts[month] for month in included_months)
        dessert_total = sum(
            summary.dessert_shares_by_month[month]
            * summary.recipe_counts[month]
            for month in included_months
        )
        dessert_share = (
            dessert_total / recipe_count if recipe_count else math.nan
        )
        dessert_shares.append(dessert_share)
        non_dessert_shares.append(
            100 - dessert_share if recipe_count else math.nan
        )
    return dessert_shares, non_dessert_shares


def _weighted_linear_trend(
    points: Sequence[tuple[int, float, int]],
) -> tuple[float, float]:
    valid_points = [
        (x, y, weight)
        for x, y, weight in points
        if math.isfinite(y) and weight > 0
    ]
    total_weight = sum(weight for _, _, weight in valid_points)
    if not total_weight:
        return math.nan, math.nan
    mean_x = sum(x * weight for x, _, weight in valid_points) / total_weight
    mean_y = sum(y * weight for _, y, weight in valid_points) / total_weight
    x_variance = sum(
        weight * (x - mean_x) ** 2 for x, _, weight in valid_points
    )
    if not x_variance:
        return math.nan, math.nan
    slope = sum(
        weight * (x - mean_x) * (y - mean_y)
        for x, y, weight in valid_points
    ) / x_variance
    return mean_y - slope * mean_x, slope


def _recipe_family_counts_by_month(
    scrapped_dir: Path,
    is_recipe_family: Callable[[str, Sequence[str]], bool],
) -> RecipeFamilyCountSummary:
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    family_counts: dict[date, int] = defaultdict(int)
    all_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {
                "date_published",
                "title",
                "categories",
                "tags",
            }
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                labels = _recipe_labels(row, metadata_path, row_number)
                month = date(published.year, published.month, 1)
                all_recipe_counts[month] += 1
                if is_recipe_family(row.get("title") or "", labels):
                    family_counts[month] += 1

    if not all_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    return RecipeFamilyCountSummary(
        recipe_counts_by_month=dict(family_counts),
        all_recipe_counts_by_month=dict(all_recipe_counts),
    )


def pizza_recipe_counts_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> RecipeFamilyCountSummary:
    """Count pizza recipes per publication month using titles and labels."""
    return _recipe_family_counts_by_month(scrapped_dir, _is_pizza_recipe)


def sushi_recipe_counts_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> RecipeFamilyCountSummary:
    """Count sushi recipes per publication month using titles and labels."""
    return _recipe_family_counts_by_month(scrapped_dir, _is_sushi_recipe)


def _plot_monthly_recipe_family_counts(
    summary: RecipeFamilyCountSummary,
    output_path: Path,
    family_label: str,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        [
            summary.recipe_counts_by_month.get(month, 0)
            for month in months
        ],
        marker="o",
        markersize=3,
        linewidth=1.5,
    )
    axis.set_title(
        f"Monthly number of {family_label} recipes (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel(f"Number of {family_label} recipes")
    axis.set_xlim(months[0], months[-1])
    axis.set_ylim(bottom=0)
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))

    family_2023_count = sum(
        count
        for month, count in summary.recipe_counts_by_month.items()
        if month.year == 2023
    )
    recipes_2023_count = sum(
        count
        for month, count in summary.all_recipe_counts_by_month.items()
        if month.year == 2023
    )
    recipe_word = "recipe" if family_2023_count == 1 else "recipes"
    figure.text(
        0.5,
        0.015,
        (
            "Counts are based on title/category/tag labels; "
            f"2023 has {family_2023_count} {family_label} {recipe_word} among "
            f"{recipes_2023_count} dated recipes. Coverage varies."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def plot_monthly_pizza_recipe_counts(
    summary: RecipeFamilyCountSummary,
    output_path: Path,
) -> None:
    _plot_monthly_recipe_family_counts(summary, output_path, "pizza")


def plot_monthly_sushi_recipe_counts(
    summary: RecipeFamilyCountSummary,
    output_path: Path,
) -> None:
    _plot_monthly_recipe_family_counts(summary, output_path, "sushi")


def inferred_cuisine_distribution_by_quarter(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> CuisineDistributionSummary:
    """Classify recipes by cuisine keywords and group them by quarter."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    counts_by_cuisine_and_quarter: dict[date, dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    classified_recipe_counts: dict[date, int] = defaultdict(int)
    total_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"date_published", "categories", "tags"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                quarter = date(
                    published.year,
                    ((published.month - 1) // 3) * 3 + 1,
                    1,
                )
                labels = _recipe_labels(row, metadata_path, row_number)
                cuisine = _infer_recipe_cuisine(labels)
                counts_by_cuisine_and_quarter[quarter][cuisine] += 1
                total_recipe_counts[quarter] += 1
                if cuisine != "Unclassified":
                    classified_recipe_counts[quarter] += 1

    if not total_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    return CuisineDistributionSummary(
        recipe_counts_by_cuisine_and_quarter={
            quarter: dict(cuisine_counts)
            for quarter, cuisine_counts in counts_by_cuisine_and_quarter.items()
        },
        classified_recipe_counts_by_quarter=dict(classified_recipe_counts),
        total_recipe_counts_by_quarter=dict(total_recipe_counts),
    )


def plot_quarterly_cuisine_distribution(
    summary: CuisineDistributionSummary,
    output_path: Path,
) -> None:
    quarters = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in (1, 4, 7, 10)
    ]
    cuisines = sorted(
        {
            cuisine
            for monthly_counts in (
                summary.recipe_counts_by_cuisine_and_quarter.values()
            )
            for cuisine in monthly_counts
            if cuisine != "Unclassified"
        },
        key=str.casefold,
    )

    positions = list(range(len(quarters)))
    figure, (distribution_axis, coverage_axis) = plt.subplots(
        2,
        1,
        figsize=(15, 9),
        sharex=True,
        gridspec_kw={"height_ratios": (3, 1)},
    )
    quarter_index = {
        quarter: index for index, quarter in enumerate(quarters)
    }
    counts_by_quarter = summary.recipe_counts_by_cuisine_and_quarter
    classified_counts = summary.classified_recipe_counts_by_quarter
    total_counts = summary.total_recipe_counts_by_quarter

    def covid_position(value: date) -> float:
        quarter = date(value.year, ((value.month - 1) // 3) * 3 + 1, 1)
        quarter_end_month = quarter.month + 3
        quarter_end = date(
            quarter.year + (quarter_end_month - 1) // 12,
            (quarter_end_month - 1) % 12 + 1,
            1,
        )
        quarter_fraction = (value - quarter).days / (quarter_end - quarter).days
        return quarter_index[quarter] - 0.5 + quarter_fraction

    covid_start = covid_position(COVID_START)
    covid_end = covid_position(COVID_END)
    for axis in (distribution_axis, coverage_axis):
        axis.axvspan(covid_start, covid_end, color="gray", alpha=0.15, zorder=0)
    bottoms = [0.0] * len(quarters)
    palette = plt.get_cmap("tab20").colors
    for index, cuisine in enumerate(cuisines):
        shares = [
            (
                counts_by_quarter.get(quarter, {}).get(cuisine, 0)
                / classified_counts.get(quarter, 0)
                * 100
                if classified_counts.get(quarter, 0)
                else 0
            )
            for quarter in quarters
        ]
        distribution_axis.bar(
            positions,
            shares,
            bottom=bottoms,
            width=0.85,
            label=cuisine,
            color=palette[index % len(palette)],
        )
        bottoms = [bottom + share for bottom, share in zip(bottoms, shares)]

    coverage = [
        (
            classified_counts.get(quarter, 0)
            / total_counts.get(quarter, 1)
            * 100
        )
        for quarter in quarters
    ]
    coverage_axis.plot(
        positions,
        coverage,
        marker="o",
        markersize=3,
        linewidth=1.5,
        color="black",
    )
    coverage_axis.text(
        (covid_start + covid_end) / 2,
        0.97,
        "COVID period (Mar 2020–Dec 2021)",
        transform=coverage_axis.get_xaxis_transform(),
        ha="center",
        va="top",
        fontsize=8,
        color="dimgray",
    )
    distribution_axis.set_title(
        "Quarterly recipe cuisine distribution inferred from category/tag labels "
        "(2017–2023)"
    )
    distribution_axis.set_ylabel("Share of classified recipes")
    distribution_axis.set_ylim(0, 100)
    distribution_axis.yaxis.set_major_formatter(PercentFormatter(xmax=100))
    distribution_axis.grid(True, axis="y", alpha=0.3)
    if cuisines:
        distribution_axis.legend(
            loc="upper left",
            bbox_to_anchor=(1.01, 1),
            fontsize=8,
        )
    else:
        distribution_axis.text(
            0.5,
            0.5,
            "No cuisine labels were recognized.",
            transform=distribution_axis.transAxes,
            ha="center",
        )

    coverage_axis.set_ylabel("Classifier coverage")
    coverage_axis.set_xlabel("Recipe publication quarter")
    coverage_axis.set_ylim(0, 100)
    coverage_axis.yaxis.set_major_formatter(PercentFormatter(xmax=100))
    coverage_axis.set_xticks(positions)
    coverage_axis.set_xticklabels(
        [
            f"Q{(quarter.month - 1) // 3 + 1} {quarter.year}"
            for quarter in quarters
        ],
        rotation=55,
        ha="right",
    )
    coverage_axis.grid(True, axis="y", alpha=0.3)
    coverage_axis.set_xlim(-0.5, len(quarters) - 0.5)

    classified_total = sum(classified_counts.values())
    dated_total = sum(total_counts.values())
    figure.text(
        0.5,
        0.015,
        (
            "Cuisine labels are heuristic matches in categories/tags. The "
            "distribution excludes unclassified recipes; the lower panel shows "
            f"classifier coverage ({classified_total:,} of {dated_total:,} "
            "dated recipes overall)."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    figure.tight_layout(rect=(0, 0.06, 0.68, 1))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def dietary_recipe_shares_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> DietaryRecipeShareSummary:
    """Count explicitly labeled diet types and meat recipes by month."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    counts_by_type_and_month: dict[date, dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    total_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"date_published", "title", "categories", "tags"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                month = date(published.year, published.month, 1)
                labels = _recipe_labels(row, metadata_path, row_number)
                diet_type = _classify_diet_type(
                    row.get("title") or "",
                    labels,
                )
                total_recipe_counts[month] += 1
                if diet_type is not None:
                    counts_by_type_and_month[month][diet_type] += 1

    if not total_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    return DietaryRecipeShareSummary(
        recipe_counts_by_type_and_month={
            month: dict(type_counts)
            for month, type_counts in counts_by_type_and_month.items()
        },
        total_recipe_counts_by_month=dict(total_recipe_counts),
    )


def plot_monthly_dietary_recipe_shares(
    summary: DietaryRecipeShareSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    for diet_type in ("Vegan", "Vegetarian", "Meat"):
        percentages = []
        for month in months:
            total_count = summary.total_recipe_counts_by_month.get(month, 0)
            percentages.append(
                (
                    summary.recipe_counts_by_type_and_month.get(
                        month,
                        {},
                    ).get(diet_type, 0)
                    / total_count
                    * 100
                    if total_count
                    else math.nan
                )
            )
        axis.plot(
            months,
            percentages,
            marker="o",
            markersize=3,
            linewidth=1.5,
            label=diet_type,
        )
    axis.set_title(
        "Monthly percentages of vegan, vegetarian and meat recipes (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Share of all dated recipes")
    axis.yaxis.set_major_formatter(PercentFormatter(xmax=100))
    axis.set_xlim(months[0], months[-1])
    axis.set_ylim(bottom=0)
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))

    classified_count = sum(
        sum(type_counts.values())
        for type_counts in summary.recipe_counts_by_type_and_month.values()
    )
    total_count = sum(summary.total_recipe_counts_by_month.values())
    figure.text(
        0.5,
        0.015,
        (
            "Keyword labels from title/category/tag fields "
            f"({classified_count:,} of {total_count:,} recipes classified).\n"
            "Vegan/vegetarian take precedence; seafood is excluded from meat. "
            "Percentages use all dated recipes, so groups need not sum to 100%."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def picnic_recipe_shares_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> PicnicRecipeShareSummary:
    """Count picnic-related recipes by publication month."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    picnic_recipe_counts: dict[date, int] = defaultdict(int)
    total_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {
                "date_published",
                "title",
                "categories",
                "tags",
                "description",
            }
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                month = date(published.year, published.month, 1)
                labels = _recipe_labels(row, metadata_path, row_number)
                total_recipe_counts[month] += 1
                if _is_picnic_related_recipe(
                    row.get("title") or "",
                    labels,
                    row.get("description") or "",
                ):
                    picnic_recipe_counts[month] += 1

    if not total_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    return PicnicRecipeShareSummary(
        picnic_recipe_counts_by_month=dict(picnic_recipe_counts),
        total_recipe_counts_by_month=dict(total_recipe_counts),
    )


def _trailing_12_month_picnic_percentages(
    summary: PicnicRecipeShareSummary,
    months: Sequence[date],
) -> list[float]:
    percentages = []
    for index, _month in enumerate(months):
        window = months[max(0, index - 11) : index + 1]
        picnic_count = sum(
            summary.picnic_recipe_counts_by_month.get(month, 0)
            for month in window
        )
        total_count = sum(
            summary.total_recipe_counts_by_month.get(month, 0)
            for month in window
        )
        percentages.append(
            picnic_count / total_count * 100 if total_count else math.nan
        )
    return percentages


def plot_monthly_picnic_recipe_share(
    summary: PicnicRecipeShareSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    percentages = _trailing_12_month_picnic_percentages(summary, months)

    def rate_for_period(start: date, end: date) -> tuple[float, int, int]:
        period_months = [
            month for month in months if start <= month < end
        ]
        picnic_count = sum(
            summary.picnic_recipe_counts_by_month.get(month, 0)
            for month in period_months
        )
        total_count = sum(
            summary.total_recipe_counts_by_month.get(month, 0)
            for month in period_months
        )
        return (
            picnic_count / total_count * 100 if total_count else math.nan,
            picnic_count,
            total_count,
        )

    pre_covid_rate, pre_covid_count, pre_covid_total = rate_for_period(
        date(START_YEAR, 1, 1),
        COVID_START,
    )
    covid_rate, covid_count, covid_total = rate_for_period(
        COVID_START,
        COVID_END,
    )
    august_2020 = date(2020, 8, 1)
    august_count = summary.picnic_recipe_counts_by_month.get(august_2020, 0)
    august_total = summary.total_recipe_counts_by_month.get(august_2020, 0)
    august_rate = august_count / august_total * 100 if august_total else math.nan

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        percentages,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Trailing 12-month weighted share",
    )
    axis.axhline(
        pre_covid_rate,
        color="dimgray",
        linestyle="--",
        linewidth=1,
        label=f"Pre-COVID weighted rate ({pre_covid_rate:.1f}%)",
    )
    axis.set_title(
        "12-month rolling percentage of picnic-related recipes (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("12-month weighted share of all dated recipes")
    axis.yaxis.set_major_formatter(PercentFormatter(xmax=100))
    axis.set_xlim(months[0], months[-1])
    axis.set_ylim(bottom=0)
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))

    figure.text(
        0.5,
        0.015,
        (
            "Count-weighted rates: pre-COVID "
            f"{pre_covid_rate:.2f}% ({pre_covid_count:,}/{pre_covid_total:,}); "
            f"COVID {covid_rate:.2f}% ({covid_count:,}/{covid_total:,}). "
            "The raw August 2020 point was "
            f"{august_rate:.1f}% ({august_count}/{august_total}), a small sample."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def recipe_type_mix_vs_baseline_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> RecipeTypeMixSummary:
    """Compare monthly recipe-type shares with same-month 2017–2019 baselines."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    monthly_recipe_counts: dict[date, int] = defaultdict(int)
    monthly_type_counts: dict[date, dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"date_published", "categories", "tags"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                labels = [
                    _normalize_label(label)
                    for label in _recipe_labels(row, metadata_path, row_number)
                ]
                month = date(published.year, published.month, 1)
                monthly_recipe_counts[month] += 1
                for recipe_type, pattern in RECIPE_TYPE_LABEL_PATTERNS.items():
                    if any(pattern.search(label) for label in labels):
                        monthly_type_counts[month][recipe_type] += 1

    if not monthly_recipe_counts:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    baseline_recipe_counts: dict[int, int] = defaultdict(int)
    baseline_type_counts: dict[int, dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    for month, recipe_count in monthly_recipe_counts.items():
        if not START_YEAR <= month.year <= 2019:
            continue
        baseline_recipe_counts[month.month] += recipe_count
        for recipe_type in RECIPE_TYPE_LABEL_PATTERNS:
            baseline_type_counts[month.month][recipe_type] += (
                monthly_type_counts[month].get(recipe_type, 0)
            )

    if not baseline_recipe_counts:
        raise ValueError(
            "No recipes from 2017 through 2019 were found for the "
            "recipe-type baseline."
        )

    baseline_shares = {
        calendar_month: {
            recipe_type: (
                baseline_type_counts[calendar_month].get(recipe_type, 0)
                * 100
                / recipe_count
            )
            for recipe_type in RECIPE_TYPE_LABEL_PATTERNS
        }
        for calendar_month, recipe_count in baseline_recipe_counts.items()
    }
    share_changes = {
        month: {
            recipe_type: (
                monthly_type_counts[month].get(recipe_type, 0)
                * 100
                / recipe_count
                - baseline_shares[month.month][recipe_type]
            )
            for recipe_type in RECIPE_TYPE_LABEL_PATTERNS
        }
        for month, recipe_count in monthly_recipe_counts.items()
        if month.month in baseline_shares
    }
    return RecipeTypeMixSummary(
        share_changes_by_month=share_changes,
        recipe_counts_by_month=dict(monthly_recipe_counts),
        baseline_shares_by_calendar_month=baseline_shares,
    )


def average_recipe_times_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
) -> MonthlyRecipeTimeSummary:
    """Average reported preparation and cooking durations by publication month."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    monthly_prep_totals: dict[date, Decimal] = defaultdict(Decimal)
    monthly_prep_counts: dict[date, int] = defaultdict(int)
    monthly_cook_totals: dict[date, Decimal] = defaultdict(Decimal)
    monthly_cook_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"date_published", "prep_time", "cook_time"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue

                month = date(published.year, published.month, 1)
                for field, totals, counts in (
                    ("prep_time", monthly_prep_totals, monthly_prep_counts),
                    ("cook_time", monthly_cook_totals, monthly_cook_counts),
                ):
                    duration = (row.get(field) or "").strip()
                    if not duration:
                        continue
                    try:
                        total_minutes = _parse_iso_duration_minutes(duration)
                    except ValueError as error:
                        raise ValueError(
                            f"Invalid {field} in {metadata_path}, "
                            f"row {row_number}: {duration!r}."
                        ) from error
                    totals[month] += total_minutes
                    counts[month] += 1

    if not monthly_prep_counts:
        raise ValueError(
            f"No recipes with preparation times were found for "
            f"{START_YEAR} through {END_YEAR}."
        )
    if not monthly_cook_counts:
        raise ValueError(
            f"No recipes with cooking times were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    return MonthlyRecipeTimeSummary(
        average_prep_times_minutes={
            month: float(total / monthly_prep_counts[month])
            for month, total in monthly_prep_totals.items()
        },
        average_cook_times_minutes={
            month: float(total / monthly_cook_counts[month])
            for month, total in monthly_cook_totals.items()
        },
        prep_time_recipe_counts=dict(monthly_prep_counts),
        cook_time_recipe_counts=dict(monthly_cook_counts),
    )


def plot_monthly_recipe_times(
    summary: MonthlyRecipeTimeSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        [
            summary.average_prep_times_minutes.get(month, math.nan)
            for month in months
        ],
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Average preparation time",
    )
    axis.plot(
        months,
        [
            summary.average_cook_times_minutes.get(month, math.nan)
            for month in months
        ],
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Average cooking time",
    )
    axis.set_title(
        "Monthly average recipe preparation and cooking times (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Average reported time (minutes)")
    axis.set_xlim(months[0], months[-1])
    axis.set_ylim(bottom=0)
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    prep_2023_count = sum(
        count
        for month, count in summary.prep_time_recipe_counts.items()
        if month.year == 2023
    )
    cook_2023_count = sum(
        count
        for month, count in summary.cook_time_recipe_counts.items()
        if month.year == 2023
    )
    figure.text(
        0.5,
        0.015,
        (
            "Missing durations are excluded. 2023 reported-time counts: "
            f"prep {prep_2023_count:,}, cooking {cook_2023_count:,}."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def plot_monthly_recipe_type_mix(
    summary: RecipeTypeMixSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    for recipe_type in RECIPE_TYPE_LABEL_PATTERNS:
        values = [
            summary.share_changes_by_month.get(month, {}).get(
                recipe_type,
                math.nan,
            )
            for month in months
        ]
        axis.plot(
            months,
            values,
            marker="o",
            markersize=3,
            linewidth=1.5,
            label=recipe_type,
        )
    axis.axhline(0, color="black", linewidth=0.8, alpha=0.6)
    axis.set_title(
        "Monthly recipe-type mix vs same-month 2017–2019 baseline "
        "(2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Difference from baseline (percentage points)")
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left", ncol=2)
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    monthly_sample_sizes = list(summary.recipe_counts_by_month.values())
    recipes_2023 = sum(
        count
        for month, count in summary.recipe_counts_by_month.items()
        if month.year == 2023
    )
    months_2023 = sum(
        month.year == 2023 for month in summary.recipe_counts_by_month
    )
    figure.text(
        0.5,
        0.015,
        (
            "Types can overlap; monthly sample sizes range from "
            f"{min(monthly_sample_sizes):,} to {max(monthly_sample_sizes):,}. "
            f"2023 has {recipes_2023:,} recipes across {months_2023} months."
        ),
        ha="center",
        va="bottom",
        fontsize=7,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def plot_monthly_dessert_vs_non_dessert(
    summary: DessertMealSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    dessert_values, non_dessert_values = _trailing_12_month_dessert_shares(
        summary,
        months,
    )
    pre_covid_dessert_share, pre_covid_recipe_count = (
        _weighted_dessert_share_for_period(
            summary,
            date(START_YEAR, 1, 1),
            COVID_START,
        )
    )
    covid_dessert_share, covid_recipe_count = _weighted_dessert_share_for_period(
        summary,
        COVID_START,
        COVID_END,
    )
    covid_trend_points = []
    for index, month in enumerate(months):
        if not COVID_START <= month < COVID_END:
            continue
        window = months[max(0, index - 11) : index + 1]
        rolling_recipe_count = sum(
            summary.recipe_counts.get(window_month, 0)
            for window_month in window
        )
        covid_trend_points.append(
            (index, dessert_values[index], rolling_recipe_count)
        )
    trend_intercept, trend_slope = _weighted_linear_trend(covid_trend_points)
    if math.isfinite(trend_slope):
        covid_trend_values = [
            trend_intercept + trend_slope * index
            if COVID_START <= month < COVID_END
            else math.nan
            for index, month in enumerate(months)
        ]
        axis_trend_label = (
            f"COVID trend ({trend_slope:+.2f} pp/month)"
        )
    else:
        covid_trend_values = [math.nan] * len(months)
        axis_trend_label = "COVID trend unavailable"

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        dessert_values,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Dessert recipes",
    )
    axis.plot(
        months,
        non_dessert_values,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="All non-dessert recipes (savory proxy)",
    )
    if math.isfinite(trend_slope):
        axis.plot(
            months,
            covid_trend_values,
            color="dimgray",
            linestyle=":",
            linewidth=2,
            label=axis_trend_label,
        )
    if pre_covid_recipe_count:
        axis.axhline(
            pre_covid_dessert_share,
            color="tab:blue",
            linestyle="--",
            linewidth=1,
            label=f"Pre-COVID dessert average ({pre_covid_dessert_share:.1f}%)",
        )
        axis.axhline(
            100 - pre_covid_dessert_share,
            color="tab:orange",
            linestyle="--",
            linewidth=1,
            label=(
                "Pre-COVID non-dessert average "
                f"({100 - pre_covid_dessert_share:.1f}%)"
            ),
        )
    axis.set_title(
        "Trailing 12-month dessert vs non-dessert recipe share (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Share of recipes (%)")
    axis.set_ylim(0, 100)
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="best")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    period_comparison = (
        (
            f"Desserts {pre_covid_dessert_share:.1f}% vs "
            f"{covid_dessert_share:.1f}%"
        )
        if pre_covid_recipe_count and covid_recipe_count
        else "Dessert period comparison unavailable"
    )
    trend_comparison = (
        f"Count-weighted COVID trend: {trend_slope:+.2f} percentage "
        "points/month."
        if math.isfinite(trend_slope)
        else "COVID trend unavailable."
    )
    figure.text(
        0.5,
        0.015,
        (
            "Count-weighted shares (pre-COVID vs COVID): "
            f"{period_comparison}; {trend_comparison}\n"
            "The dotted trend fits the rolling dessert share, weighted by "
            "rolling recipe counts. Dessert labels use categories/tags. "
            "All other recipes count as non-dessert (savory proxy)."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def average_ingredient_counts_by_month(
    scrapped_dir: Path = DEFAULT_SCRAPPED_DIR,
    ingredients_path: Path | None = None,
) -> IngredientCountSummary:
    """Calculate monthly averages of usable ingredient entries per recipe."""
    metadata_files = _metadata_files(scrapped_dir)
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    ingredients_path = ingredients_path or scrapped_dir / "ingredients.csv"
    if not ingredients_path.is_file():
        raise FileNotFoundError(
            f"Ingredient dataset not found: {ingredients_path}"
        )

    recipe_months: dict[str, date] = {}
    monthly_recipe_counts: dict[date, int] = defaultdict(int)
    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {"url", "date_published"}
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}."
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    published = date.fromisoformat(
                        (row.get("date_published") or "").strip()[:10]
                    )
                except ValueError:
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue
                recipe_url = (row.get("url") or "").strip()
                if not recipe_url:
                    raise ValueError(
                        f"Missing recipe URL in {metadata_path}, row {row_number}."
                    )
                if recipe_url in recipe_months:
                    raise ValueError(
                        f"Duplicate recipe URL {recipe_url!r} in the metadata "
                        f"files for {START_YEAR}–{END_YEAR}."
                    )
                month = date(published.year, published.month, 1)
                recipe_months[recipe_url] = month
                monthly_recipe_counts[month] += 1

    if not recipe_months:
        raise ValueError(
            f"No recipes with valid publication dates were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    recipe_ingredient_indices: dict[str, set[int]] = defaultdict(set)
    with ingredients_path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        required_fields = {"recipe_url", "ingredient_index"}
        missing_fields = required_fields - set(reader.fieldnames or ())
        if missing_fields:
            raise ValueError(
                f"{ingredients_path} is missing required columns: "
                f"{', '.join(sorted(missing_fields))}."
            )
        for row_number, row in enumerate(reader, start=2):
            recipe_url = (row.get("recipe_url") or "").strip()
            if recipe_url not in recipe_months:
                continue
            try:
                ingredient_index = int(row.get("ingredient_index", ""))
            except ValueError as error:
                raise ValueError(
                    f"Invalid ingredient_index in {ingredients_path}, "
                    f"row {row_number}."
                ) from error
            recipe_ingredient_indices[recipe_url].add(ingredient_index)

    monthly_ingredient_totals: dict[date, int] = defaultdict(int)
    for recipe_url, month in recipe_months.items():
        monthly_ingredient_totals[month] += len(
            recipe_ingredient_indices.get(recipe_url, set())
        )
    average_counts = {
        month: total / monthly_recipe_counts[month]
        for month, total in monthly_ingredient_totals.items()
    }
    return IngredientCountSummary(
        average_ingredient_counts_by_month=average_counts,
        recipe_counts=dict(monthly_recipe_counts),
    )


def plot_monthly_average_ingredient_counts(
    summary: IngredientCountSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    values = [
        summary.average_ingredient_counts_by_month.get(month, math.nan)
        for month in months
    ]

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        values,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Average usable ingredient entries per recipe",
    )
    axis.set_title(
        "Average number of ingredients per recipe by month (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Average usable ingredient entries")
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="best")
    axis.text(
        0.01,
        0.98,
        "Recipes with no usable ingredient entries count as zero.",
        transform=axis.transAxes,
        ha="left",
        va="top",
    )
    figure.autofmt_xdate()
    figure.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def average_costs_by_month(scrapped_dir: Path) -> MonthlyCostSummary:
    """Average full and model-only recipe costs per positive-yield portion."""
    metadata_files = sorted(
        path
        for path in scrapped_dir.iterdir()
        if path.is_file() and METADATA_PATTERN.fullmatch(path.name)
    )
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    monthly_totals: dict[date, Decimal] = defaultdict(Decimal)
    recipe_counts: dict[date, int] = defaultdict(int)
    monthly_match_pct_totals: dict[date, Decimal] = defaultdict(Decimal)
    match_pct_recipe_counts: dict[date, int] = defaultdict(int)
    monthly_model_only_totals: dict[date, Decimal] = defaultdict(Decimal)
    model_only_recipe_counts: dict[date, int] = defaultdict(int)
    included_recipe_count = 0
    excluded_unpriced_count = 0
    match_pct_included_recipe_count = 0
    missing_match_pct_count = 0
    model_only_included_recipe_count = 0
    missing_model_only_total_count = 0
    recipes_without_positive_yield_count = 0
    skipped_invalid_date_count = 0

    for metadata_path in metadata_files:
        with metadata_path.open("r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            required_fields = {
                "date_published",
                "recipe_yield",
                "ingredient_cost_tuples_with_estimates",
                "total_ingredient_cost_eur_with_estimates",
                "ingredient_price_match_pct",
                "total_ingredient_cost_eur_model_only",
            }
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise ValueError(
                    f"{metadata_path} is missing required columns: "
                    f"{', '.join(sorted(missing_fields))}. Run "
                    "`CuisineAZ/cuisineaz_recipe_costs.py` first."
                )

            for row_number, row in enumerate(reader, start=2):
                published_text = (row.get("date_published") or "").strip()
                try:
                    published = date.fromisoformat(published_text[:10])
                except ValueError:
                    skipped_invalid_date_count += 1
                    continue
                if not START_YEAR <= published.year <= END_YEAR:
                    continue
                try:
                    recipe_yield = _parse_recipe_yield(
                        row.get("recipe_yield") or ""
                    )
                except ValueError as error:
                    raise ValueError(
                        f"Invalid recipe yield in {metadata_path}, "
                        f"row {row_number}."
                    ) from error
                has_positive_yield = (
                    recipe_yield is not None and recipe_yield > 0
                )
                if not has_positive_yield:
                    recipes_without_positive_yield_count += 1
                month = date(published.year, published.month, 1)

                model_only_total_text = (
                    row.get("total_ingredient_cost_eur_model_only") or ""
                ).strip()
                if model_only_total_text:
                    try:
                        model_only_total = Decimal(model_only_total_text)
                    except InvalidOperation as error:
                        raise ValueError(
                            f"Invalid model-only recipe total in {metadata_path}, "
                            f"row {row_number}."
                        ) from error
                    if not model_only_total.is_finite() or model_only_total < 0:
                        raise ValueError(
                            f"Invalid model-only recipe total in {metadata_path}, "
                            f"row {row_number}."
                        )
                    if recipe_yield is not None and recipe_yield > 0:
                        monthly_model_only_totals[month] += (
                            model_only_total / recipe_yield
                        )
                        model_only_recipe_counts[month] += 1
                        model_only_included_recipe_count += 1
                else:
                    missing_model_only_total_count += 1

                match_pct_text = (row.get("ingredient_price_match_pct") or "").strip()
                if match_pct_text:
                    try:
                        match_pct = Decimal(match_pct_text)
                    except InvalidOperation as error:
                        raise ValueError(
                            f"Invalid ingredient price match percentage in "
                            f"{metadata_path}, row {row_number}."
                        ) from error
                    if (
                        not match_pct.is_finite()
                        or not Decimal("0") <= match_pct <= Decimal("100")
                    ):
                        raise ValueError(
                            f"Invalid ingredient price match percentage in "
                            f"{metadata_path}, row {row_number}."
                        )
                    monthly_match_pct_totals[month] += match_pct
                    match_pct_recipe_counts[month] += 1
                    match_pct_included_recipe_count += 1
                else:
                    missing_match_pct_count += 1

                tuple_text = row.get("ingredient_cost_tuples_with_estimates", "")
                try:
                    ingredient_tuples = json.loads(tuple_text)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid estimated ingredient tuples in {metadata_path}, "
                        f"row {row_number}."
                    ) from error
                if not isinstance(ingredient_tuples, list):
                    raise ValueError(
                        f"Expected a list of estimated ingredient tuples in "
                        f"{metadata_path}, row {row_number}."
                    )
                sources: list[str] = []
                for ingredient in ingredient_tuples:
                    if (
                        not isinstance(ingredient, list)
                        or len(ingredient) != 4
                        or not isinstance(ingredient[3], str)
                    ):
                        raise ValueError(
                            f"Invalid estimated ingredient tuple in "
                            f"{metadata_path}, row {row_number}."
                        )
                    sources.append(ingredient[3])

                if not PRICED_SOURCES.intersection(sources):
                    excluded_unpriced_count += 1
                    continue

                total_text = (
                    row.get("total_ingredient_cost_eur_with_estimates") or ""
                ).strip()
                try:
                    total_cost = Decimal(total_text)
                except InvalidOperation as error:
                    raise ValueError(
                        f"Invalid estimated recipe total in {metadata_path}, "
                        f"row {row_number}."
                    ) from error
                if not total_cost.is_finite() or total_cost < 0:
                    raise ValueError(
                        f"Invalid estimated recipe total in {metadata_path}, "
                        f"row {row_number}."
                    )

                if recipe_yield is None or recipe_yield <= 0:
                    continue
                monthly_totals[month] += total_cost / recipe_yield
                recipe_counts[month] += 1
                included_recipe_count += 1

    if not included_recipe_count:
        raise ValueError(
            f"No priced recipes with positive yields were found for "
            f"{START_YEAR} through {END_YEAR}."
        )
    if not model_only_included_recipe_count:
        raise ValueError(
            f"No model-only recipe totals with positive yields were found for "
            f"{START_YEAR} through {END_YEAR}."
        )

    average_costs = {
        month: total / recipe_counts[month]
        for month, total in monthly_totals.items()
    }
    average_match_percentages = {
        month: total / match_pct_recipe_counts[month]
        for month, total in monthly_match_pct_totals.items()
    }
    average_model_only_costs = {
        month: total / model_only_recipe_counts[month]
        for month, total in monthly_model_only_totals.items()
    }
    return MonthlyCostSummary(
        average_costs_eur=average_costs,
        recipe_counts=dict(recipe_counts),
        average_match_percentages=average_match_percentages,
        match_pct_recipe_counts=dict(match_pct_recipe_counts),
        average_model_only_costs_eur=average_model_only_costs,
        model_only_recipe_counts=dict(model_only_recipe_counts),
        included_recipe_count=included_recipe_count,
        excluded_unpriced_count=excluded_unpriced_count,
        match_pct_included_recipe_count=match_pct_included_recipe_count,
        missing_match_pct_count=missing_match_pct_count,
        model_only_included_recipe_count=model_only_included_recipe_count,
        missing_model_only_total_count=missing_model_only_total_count,
        recipes_without_positive_yield_count=(
            recipes_without_positive_yield_count
        ),
        skipped_invalid_date_count=skipped_invalid_date_count,
    )


def _trailing_12_month_weighted_costs(
    averages_by_month: dict[date, Decimal],
    counts_by_month: dict[date, int],
    months: Sequence[date],
) -> list[float]:
    values = []
    for index, _month in enumerate(months):
        window = months[max(0, index - 11) : index + 1]
        included_months = [
            month
            for month in window
            if month in averages_by_month and counts_by_month.get(month, 0) > 0
        ]
        recipe_count = sum(counts_by_month[month] for month in included_months)
        total_cost = sum(
            (
                averages_by_month[month] * counts_by_month[month]
                for month in included_months
            ),
            Decimal(0),
        )
        values.append(
            float(total_cost / recipe_count) if recipe_count else math.nan
        )
    return values


def _weighted_cost_for_period(
    averages_by_month: dict[date, Decimal],
    counts_by_month: dict[date, int],
    start: date,
    end: date,
) -> tuple[float, int]:
    months = [
        month
        for month in averages_by_month
        if start <= month < end and counts_by_month.get(month, 0) > 0
    ]
    recipe_count = sum(counts_by_month[month] for month in months)
    if not recipe_count:
        return math.nan, 0
    total_cost = sum(
        (
            averages_by_month[month] * counts_by_month[month]
            for month in months
        ),
        Decimal(0),
    )
    return float(total_cost / recipe_count), recipe_count


def plot_monthly_average_costs(
    summary: MonthlyCostSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    values = _trailing_12_month_weighted_costs(
        summary.average_costs_eur,
        summary.recipe_counts,
        months,
    )
    pre_covid_average, pre_covid_count = _weighted_cost_for_period(
        summary.average_costs_eur,
        summary.recipe_counts,
        date(START_YEAR, 1, 1),
        COVID_START,
    )
    covid_average, covid_count = _weighted_cost_for_period(
        summary.average_costs_eur,
        summary.recipe_counts,
        COVID_START,
        COVID_END,
    )

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        values,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Trailing 12-month weighted average",
    )
    if pre_covid_count:
        axis.axhline(
            pre_covid_average,
            color="dimgray",
            linestyle="--",
            linewidth=1,
            label=f"Pre-COVID weighted average (€{pre_covid_average:.2f})",
        )
    if covid_count:
        axis.hlines(
            covid_average,
            COVID_START,
            COVID_END,
            color="tab:orange",
            linestyle=":",
            linewidth=1.5,
            label=f"COVID weighted average (€{covid_average:.2f})",
        )
    axis.set_title(
        "12-month rolling average recipe cost per portion (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("12-month weighted average cost per portion (€)")
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    figure.text(
        0.5,
        0.015,
        (
            "Count-weighted period averages: pre-COVID "
            f"€{pre_covid_average:.2f} ({pre_covid_count:,} recipes); COVID "
            f"€{covid_average:.2f} ({covid_count:,} recipes). Values are "
            "per portion; monthly sample sizes vary."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def plot_monthly_average_match_pct(
    summary: MonthlyCostSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    values = [
        float(summary.average_match_percentages[month])
        if month in summary.average_match_percentages
        else math.nan
        for month in months
    ]

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(months, values, marker="o", markersize=3, linewidth=1.5)
    axis.set_title(
        "Average ingredient price match percentage by month (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("Average matched ingredients per recipe (%)")
    axis.set_ylim(0, 100)
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.text(
        0.01,
        0.98,
        (
            f"Recipes with match data: "
            f"{summary.match_pct_included_recipe_count:,}; "
            f"missing match data: {summary.missing_match_pct_count:,}"
        ),
        transform=axis.transAxes,
        ha="left",
        va="top",
    )
    figure.autofmt_xdate()
    figure.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def plot_monthly_average_model_only_costs(
    summary: MonthlyCostSummary,
    output_path: Path,
) -> None:
    months = [
        date(year, month, 1)
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    values = _trailing_12_month_weighted_costs(
        summary.average_model_only_costs_eur,
        summary.model_only_recipe_counts,
        months,
    )
    pre_covid_average, pre_covid_count = _weighted_cost_for_period(
        summary.average_model_only_costs_eur,
        summary.model_only_recipe_counts,
        date(START_YEAR, 1, 1),
        COVID_START,
    )
    covid_average, covid_count = _weighted_cost_for_period(
        summary.average_model_only_costs_eur,
        summary.model_only_recipe_counts,
        COVID_START,
        COVID_END,
    )

    figure, axis = plt.subplots(figsize=(13, 6))
    _highlight_covid_period(axis)
    axis.plot(
        months,
        values,
        marker="o",
        markersize=3,
        linewidth=1.5,
        label="Trailing 12-month weighted average",
    )
    if pre_covid_count:
        axis.axhline(
            pre_covid_average,
            color="dimgray",
            linestyle="--",
            linewidth=1,
            label=f"Pre-COVID weighted average (€{pre_covid_average:.2f})",
        )
    if covid_count:
        axis.hlines(
            covid_average,
            COVID_START,
            COVID_END,
            color="tab:orange",
            linestyle=":",
            linewidth=1.5,
            label=f"COVID weighted average (€{covid_average:.2f})",
        )
    axis.set_title(
        "12-month rolling model-only cost per portion (2017–2023)"
    )
    axis.set_xlabel("Recipe publication month")
    axis.set_ylabel("12-month weighted average cost per portion (€)")
    axis.set_xlim(months[0], months[-1])
    axis.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    axis.grid(True, alpha=0.3)
    axis.legend(loc="upper left")
    figure.autofmt_xdate()
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    figure.text(
        0.5,
        0.015,
        (
            "Count-weighted period averages: pre-COVID "
            f"€{pre_covid_average:.2f} ({pre_covid_count:,} recipes); COVID "
            f"€{covid_average:.2f} ({covid_count:,} recipes). Model-only "
            "totals may be partial; monthly sample sizes vary."
        ),
        ha="center",
        va="bottom",
        fontsize=8,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Plot rolling recipe costs, monthly ingredient and dietary trends, "
            "recipe times, and recipe counts from 2017 through 2023."
        )
    )
    parser.add_argument("--scrapped-dir", type=Path, default=DEFAULT_SCRAPPED_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--match-pct-output",
        type=Path,
        default=DEFAULT_MATCH_PCT_OUTPUT,
    )
    parser.add_argument(
        "--model-only-output",
        type=Path,
        default=DEFAULT_MODEL_ONLY_OUTPUT,
    )
    parser.add_argument(
        "--ingredient-amount-output",
        type=Path,
        default=DEFAULT_INGREDIENT_AMOUNT_OUTPUT,
    )
    parser.add_argument(
        "--dessert-meal-output",
        type=Path,
        default=DEFAULT_DESSERT_MEAL_OUTPUT,
    )
    parser.add_argument(
        "--ingredient-count-output",
        type=Path,
        default=DEFAULT_INGREDIENT_COUNT_OUTPUT,
    )
    parser.add_argument(
        "--recipe-type-mix-output",
        type=Path,
        default=DEFAULT_RECIPE_TYPE_MIX_OUTPUT,
    )
    parser.add_argument(
        "--recipe-times-output",
        type=Path,
        default=DEFAULT_RECIPE_TIMES_OUTPUT,
    )
    parser.add_argument(
        "--pizza-count-output",
        type=Path,
        default=DEFAULT_PIZZA_COUNT_OUTPUT,
    )
    parser.add_argument(
        "--sushi-count-output",
        type=Path,
        default=DEFAULT_SUSHI_COUNT_OUTPUT,
    )
    parser.add_argument(
        "--cuisine-count-output",
        type=Path,
        default=DEFAULT_CUISINE_COUNT_OUTPUT,
    )
    parser.add_argument(
        "--dietary-share-output",
        type=Path,
        default=DEFAULT_DIETARY_SHARE_OUTPUT,
    )
    parser.add_argument(
        "--picnic-share-output",
        type=Path,
        default=DEFAULT_PICNIC_SHARE_OUTPUT,
    )
    args = parser.parse_args(argv)

    summary = average_costs_by_month(args.scrapped_dir)
    plot_monthly_average_costs(summary, args.output)
    plot_monthly_average_match_pct(summary, args.match_pct_output)
    plot_monthly_average_model_only_costs(summary, args.model_only_output)
    ingredient_summary = average_ingredient_amounts_by_month(args.scrapped_dir)
    plot_monthly_ingredient_amount_index(
        ingredient_summary,
        args.ingredient_amount_output,
    )
    dessert_meal_summary = average_dessert_shares_by_month(args.scrapped_dir)
    plot_monthly_dessert_vs_non_dessert(
        dessert_meal_summary,
        args.dessert_meal_output,
    )
    ingredient_count_summary = average_ingredient_counts_by_month(
        args.scrapped_dir
    )
    plot_monthly_average_ingredient_counts(
        ingredient_count_summary,
        args.ingredient_count_output,
    )
    recipe_type_mix_summary = recipe_type_mix_vs_baseline_by_month(
        args.scrapped_dir
    )
    plot_monthly_recipe_type_mix(
        recipe_type_mix_summary,
        args.recipe_type_mix_output,
    )
    recipe_time_summary = average_recipe_times_by_month(args.scrapped_dir)
    plot_monthly_recipe_times(recipe_time_summary, args.recipe_times_output)
    pizza_count_summary = pizza_recipe_counts_by_month(args.scrapped_dir)
    plot_monthly_pizza_recipe_counts(
        pizza_count_summary,
        args.pizza_count_output,
    )
    sushi_count_summary = sushi_recipe_counts_by_month(args.scrapped_dir)
    plot_monthly_sushi_recipe_counts(
        sushi_count_summary,
        args.sushi_count_output,
    )
    cuisine_distribution_summary = inferred_cuisine_distribution_by_quarter(
        args.scrapped_dir
    )
    plot_quarterly_cuisine_distribution(
        cuisine_distribution_summary,
        args.cuisine_count_output,
    )
    dietary_share_summary = dietary_recipe_shares_by_month(args.scrapped_dir)
    plot_monthly_dietary_recipe_shares(
        dietary_share_summary,
        args.dietary_share_output,
    )
    picnic_share_summary = picnic_recipe_shares_by_month(args.scrapped_dir)
    plot_monthly_picnic_recipe_share(
        picnic_share_summary,
        args.picnic_share_output,
    )
    print(
        f"Included {summary.included_recipe_count:,} priced per-portion "
        f"recipes; "
        f"excluded {summary.excluded_unpriced_count:,} with no matched or "
        f"model-estimated ingredient prices; "
        f"{summary.recipes_without_positive_yield_count:,} had no positive "
        f"yield for per-portion charts. Averaged match percentages for "
        f"{summary.match_pct_included_recipe_count:,} recipes; "
        f"{summary.missing_match_pct_count:,} had no match percentage. "
        f"Averaged model-only per-portion totals for "
        f"{summary.model_only_included_recipe_count:,} recipes; "
        f"{summary.missing_model_only_total_count:,} had no model-only total. "
        f"Skipped "
        f"{summary.skipped_invalid_date_count:,} with invalid publication dates. "
        f"Saved cost plot to {args.output.resolve()} and match plot to "
        f"{args.match_pct_output.resolve()}, model-only plot to "
        f"{args.model_only_output.resolve()}, ingredient amount plot to "
        f"{args.ingredient_amount_output.resolve()}, and dessert/non-dessert "
        f"plot to {args.dessert_meal_output.resolve()}, and ingredient count "
        f"plot to {args.ingredient_count_output.resolve()}, and recipe-type "
        f"mix plot to {args.recipe_type_mix_output.resolve()}, and recipe "
        f"time plot to {args.recipe_times_output.resolve()}, and pizza-count "
        f"plot to {args.pizza_count_output.resolve()}, and sushi-count plot to "
        f"{args.sushi_count_output.resolve()}, and quarterly cuisine "
        f"distribution plot to "
        f"{args.cuisine_count_output.resolve()} and dietary percentage plot "
        f"to {args.dietary_share_output.resolve()}, and picnic percentage "
        f"plot to {args.picnic_share_output.resolve()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
