from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import torch
from torch import nn

from extract_grocery_prices import _package_size


ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
DEFAULT_INPUT = PROJECT_ROOT / "grocery_products_eur.csv"
DEFAULT_PREPROCESSED = PROJECT_ROOT / "grocery_products_training.csv"
DEFAULT_MODEL = ROOT / "ingredient_price_model_hybrid_20epoch.pt"
DEFAULT_PRICE_AUDIT = PROJECT_ROOT / "grocery_products_price_audit.csv"
DEFAULT_COUNTRY_CACHE = PROJECT_ROOT / ".ingredient_price_country_cache.json"
HASH_SIZE = 65_536
EMBEDDING_SIZE = 32
TRAINING_FIELDS = (
    "source_id",
    "product_code",
    "name",
    "categories",
    "quantity",
    "unit",
    "price_eur",
    "unit_price_eur",
    "quantity_source",
    "date",
    "location_osm_id",
    "location_osm_type",
)
PRICE_AUDIT_FIELDS = (
    *TRAINING_FIELDS,
    "comparison_group",
    "group_count",
    "lower_unit_price_eur",
    "upper_unit_price_eur",
    "audit_status",
    "excluded_from_training",
)
MIN_OUTLIER_GROUP_SIZE = 5
MIN_NAME_MEDIAN_SUPPORT = 3
MIN_CATEGORY_MEDIAN_SUPPORT = 5
GENERIC_CATEGORY_NAMES = {"en groceries", "groceries", "food", "foods"}
NOMINATIM_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"
NON_FOOD_CATEGORY_HINTS = (
    "non-food",
    "non food",
    "open-beauty-facts",
    "pet-food",
    "dog-and-cat-food",
    "household",
    "electronics",
    "cosmetic",
    "beauty",
    "hygiene",
    "cleaning",
    "detergent",
    "suncare",
    "toothpaste",
    "personal-care",
    "office-supplies",
    "feminine-sanitary",
    "health-beauty",
    "battery",
    "batteries",
    "shampoo",
    "laundry",
    "toys",
    "home-garden",
)
FOOD_CATEGORY_HINTS = (
    "food",
    "grocer",
    "beverage",
    "drink",
    "snack",
    "dair",
    "meat",
    "seafood",
    "fish",
    "egg",
    "fruit",
    "vegetable",
    "condiment",
    "dessert",
    "meal",
    "breakfast",
    "sugar",
    "spread",
    "bread",
    "pasta",
    "rice",
    "sauce",
    "syrup",
    "cocoa",
    "chocolate",
    "frozen-food",
    "ferment",
    "cereal",
    "bakery",
    "honey",
    "herb",
    "spice",
    "epice",
    "aromate",
    "oil",
    "fat",
    "nut",
    "seed",
    "flour",
    "pie",
    "sandwich",
    "crepe",
    "plant-based",
    "legume",
    "broth",
    "soup",
    "farming-product",
    "produce",
)

_WORD_PATTERN = re.compile(r"[a-z0-9]+")
_PIECE_QUANTITY_PATTERN = re.compile(
    r"(?<![\w.])(?:(?P<count>\d+(?:[.,]\d+)?)\s*[x×]\s*)?"
    r"(?P<amount>\d+(?:[.,]\d+)?)\s*"
    r"(?:pcs?|pieces?|units?|unites?|oeufs?|eggs?)(?![a-z])",
    re.IGNORECASE,
)
_SIZE_WORDS = re.compile(
    r"\b(kilograms?|kilos?|grams?|grammes?|liters?|litres?|"
    r"milliliters?|millilitres?|centiliters?|centilitres?)\b",
    re.IGNORECASE,
)
_REMOVE_SIZE_PATTERN = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)?\s*"
    r"(?:kg|kgs|g|gr|ml|cl|l|pcs?|pieces?|units?|unites?|"
    r"kilograms?|kilos?|grams?|grammes?|liters?|litres?|"
    r"milliliters?|millilitres?|centiliters?|centilitres?)"
    r"(?![a-z])",
    re.IGNORECASE,
)
_FRENCH_TO_ENGLISH = {
    "agneau": "lamb",
    "ail": "garlic",
    "aubergine": "eggplant",
    "aubergines": "eggplant",
    "boeuf": "beef",
    "bio": "organic",
    "cabillaud": "cod",
    "canard": "duck",
    "conserve": "canned",
    "carotte": "carrot",
    "carottes": "carrot",
    "champignon": "mushroom",
    "champignons": "mushroom",
    "chou": "cabbage",
    "chou-fleur": "cauliflower",
    "citron": "lemon",
    "courgette": "zucchini",
    "courgettes": "zucchini",
    "crevette": "shrimp",
    "crevettes": "shrimp",
    "dinde": "turkey",
    "epinard": "spinach",
    "epinards": "spinach",
    "farine": "flour",
    "frais": "fresh",
    "fraiche": "fresh",
    "fraiches": "fresh",
    "fraise": "strawberry",
    "fraises": "strawberry",
    "fromage": "cheese",
    "fume": "smoked",
    "fumee": "smoked",
    "hache": "chopped",
    "hachee": "chopped",
    "hachees": "chopped",
    "haches": "chopped",
    "lait": "milk",
    "lentille": "lentil",
    "lentilles": "lentil",
    "maïs": "corn",
    "mais": "corn",
    "mouton": "mutton",
    "oeuf": "egg",
    "oeufs": "egg",
    "oignon": "onion",
    "oignons": "onion",
    "pomme": "apple",
    "pommes": "apple",
    "poireau": "leek",
    "poireaux": "leek",
    "poivron": "bell_pepper",
    "poivrons": "bell_pepper",
    "pomme_de_terre": "potato",
    "pommes_de_terre": "potato",
    "poudre": "powdered",
    "porc": "pork",
    "poulet": "chicken",
    "rape": "grated",
    "rapee": "grated",
    "rapees": "grated",
    "rapes": "grated",
    "riz": "rice",
    "saumon": "salmon",
    "seche": "dried",
    "sechee": "dried",
    "sechees": "dried",
    "seches": "dried",
    "surgele": "frozen",
    "surgelee": "frozen",
    "surgelees": "frozen",
    "surgeles": "frozen",
    "thon": "tuna",
    "tomate": "tomato",
    "tomates": "tomato",
    "entier": "whole",
    "entiere": "whole",
    "entieres": "whole",
    "entiers": "whole",
    "epluche": "peeled",
    "epluchee": "peeled",
    "epluchees": "peeled",
    "epluches": "peeled",
    "veau": "veal",
}
_STOP_WORDS = {
    "a",
    "au",
    "aux",
    "avec",
    "de",
    "des",
    "du",
    "en",
    "et",
    "la",
    "le",
    "les",
    "sans",
}
_NAME_FIELDS = (
    "off_generic_name",
    "canonical_title",
    "off_product_name",
    "product_name",
    "raw_title",
)
_UNIT_ALIASES = {
    "g": ("kg", 0.001),
    "kg": ("kg", 1.0),
    "ml": ("l", 0.001),
    "l": ("l", 1.0),
    "piece": ("piece", 1.0),
    "pieces": ("piece", 1.0),
    "pc": ("piece", 1.0),
    "pcs": ("piece", 1.0),
}


@dataclass(frozen=True)
class TrainingExample:
    source_id: str
    product_code: str
    name: str
    categories: str
    quantity: float
    unit: str
    price_eur: float
    quantity_source: str
    date: str = ""
    location_osm_id: str = ""
    location_osm_type: str = ""

    @property
    def unit_price_eur(self) -> float:
        return self.price_eur / self.quantity

    @property
    def split_group(self) -> str:
        return self.product_code or self.name.casefold()


def _fold_text(text: str) -> str:
    return (
        unicodedata.normalize(
            "NFKD",
            text.replace("œ", "oe")
            .replace("Œ", "OE")
            .replace("æ", "ae")
            .replace("Æ", "AE"),
        )
        .encode("ascii", "ignore")
        .decode("ascii")
        .casefold()
    )


def normalize_name(text: str) -> str:
    """Reduce names to accent-insensitive ingredient terms."""
    value = _fold_text(text)
    value = re.sub(
        r"\b(?:blancs?|filets?|escalopes?)\s+de\s+poulet\b|"
        r"\bchicken\s+breasts?\b",
        " chicken_breast ",
        value,
    )
    value = re.sub(
        r"\bcuisses?\s+de\s+poulet\b|\bchicken\s+thighs?\b",
        " chicken_thigh ",
        value,
    )
    value = re.sub(r"\bpommes?\s+de\s+terre\b", " potato ", value)
    value = _REMOVE_SIZE_PATTERN.sub(" ", value)
    value = re.sub(r"\bx\b", " ", value)
    value = re.sub(r"\b\d+(?:[.,]\d+)?\s*%?", " ", value)
    words = _WORD_PATTERN.findall(value)
    normalized = [
        _FRENCH_TO_ENGLISH.get(word, word)
        for word in words
        if word not in _STOP_WORDS
    ]
    return " ".join(dict.fromkeys(normalized))


def _normalized_categories(text: str) -> str:
    categories: list[str] = []
    for category in text.replace(";", ",").split(","):
        normalized = normalize_name(category)
        if normalized and normalized not in categories:
            categories.append(normalized)
    if len(categories) > 16:
        categories = categories[:4] + categories[-12:]
    return " | ".join(categories)


def _positive_number(text: str) -> float | None:
    try:
        number = float(text.replace(",", "."))
    except (AttributeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _quantity_from_value(amount: str, unit: str) -> tuple[float, str] | None:
    quantity = _positive_number(amount)
    unit = unit.strip().casefold()
    if quantity is None or unit not in _UNIT_ALIASES:
        return None
    normalized_unit, multiplier = _UNIT_ALIASES[unit]
    return quantity * multiplier, normalized_unit


def _quantity_from_text(text: str) -> tuple[float, str] | None:
    normalized_text = _SIZE_WORDS.sub(
        lambda match: {
            "kilogram": "kg",
            "kilograms": "kg",
            "kilo": "kg",
            "kilos": "kg",
            "gram": "g",
            "grams": "g",
            "gramme": "g",
            "grammes": "g",
            "liter": "l",
            "liters": "l",
            "litre": "l",
            "litres": "l",
            "milliliter": "ml",
            "milliliters": "ml",
            "millilitre": "ml",
            "millilitres": "ml",
            "centiliter": "cl",
            "centiliters": "cl",
            "centilitre": "cl",
            "centilitres": "cl",
        }[match.group(0).casefold()],
        text,
    )
    amount, unit, _, status = _package_size(normalized_text)
    if status == "parsed_product_name":
        quantity = _quantity_from_value(amount, unit)
        if quantity is not None:
            return quantity

    piece_match = _PIECE_QUANTITY_PATTERN.search(text)
    if piece_match:
        amount_value = _positive_number(piece_match.group("amount"))
        count = _positive_number(piece_match.group("count") or "1")
        if amount_value is not None and count is not None:
            return amount_value * count, "piece"
    pack_match = re.search(r"\bpar\s+(\d+(?:[.,]\d+)?)\b", text, re.IGNORECASE)
    if pack_match:
        amount_value = _positive_number(pack_match.group(1))
        if amount_value is not None:
            return amount_value, "piece"
    return None


def preprocess_row(row: dict[str, str]) -> TrainingExample | None:
    """Return one clean package-price example, or reject an unusable row."""
    name = ""
    for field in _NAME_FIELDS:
        name = normalize_name(row.get(field, ""))
        if name:
            break
    if not name:
        return None

    price = _positive_number(row.get("price", ""))
    if price is None:
        return None

    quantity = _quantity_from_value(
        row.get("package_amount", ""),
        row.get("package_unit", ""),
    )
    quantity_source = "package_fields"
    if quantity is None:
        for field in ("off_quantity", "package_size_text", *_NAME_FIELDS):
            quantity = _quantity_from_text(row.get(field, ""))
            if quantity is not None:
                quantity_source = field
                break
    if quantity is None:
        return None

    amount, unit = quantity
    if not math.isfinite(amount) or amount <= 0:
        return None

    return TrainingExample(
        source_id=row.get("source_id", ""),
        product_code=row.get("product_code", ""),
        name=name,
        categories=_normalized_categories(row.get("off_categories_en", "")),
        quantity=amount,
        unit=unit,
        price_eur=price,
        quantity_source=quantity_source,
        date=row.get("date", "").strip(),
        location_osm_id=row.get("location_osm_id", "").strip(),
        location_osm_type=row.get("location_osm_type", "").strip().upper(),
    )


def _read_product_examples(input_path: Path) -> list[TrainingExample]:
    examples: list[TrainingExample] = []
    with input_path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if (
            not reader.fieldnames
            or "price" not in reader.fieldnames
            or not set(_NAME_FIELDS).intersection(reader.fieldnames)
        ):
            raise ValueError(f"Product CSV is missing expected columns: {input_path}")
        for row in reader:
            example = preprocess_row(row)
            if example is not None:
                examples.append(example)
    return examples


def _is_food_product(row: dict[str, str]) -> bool:
    categories = " ".join(
        (row.get(field) or "")
        for field in ("off_categories_tags", "off_categories_en")
    )
    normalized_categories = _fold_text(categories).casefold()
    if not normalized_categories:
        return False
    if any(hint in normalized_categories for hint in NON_FOOD_CATEGORY_HINTS):
        return False
    return any(hint in normalized_categories for hint in FOOD_CATEGORY_HINTS)


def _read_food_product_examples(
    input_path: Path,
) -> tuple[list[TrainingExample], int, int]:
    examples: list[TrainingExample] = []
    clean_rows = 0
    excluded_non_food = 0
    with input_path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if (
            not reader.fieldnames
            or "price" not in reader.fieldnames
            or not set(_NAME_FIELDS).intersection(reader.fieldnames)
        ):
            raise ValueError(f"Product CSV is missing expected columns: {input_path}")
        for row in reader:
            example = preprocess_row(row)
            if example is None:
                continue
            clean_rows += 1
            if not _is_food_product(row):
                excluded_non_food += 1
                continue
            examples.append(example)
    if not examples:
        raise ValueError(
            "No products have recognizable Open Food Facts food categories. "
            "Run enrich_grocery_prices_with_openfoodfacts.py before training."
        )
    return examples, clean_rows, excluded_non_food


def _write_training_examples(
    examples: list[TrainingExample],
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=TRAINING_FIELDS)
        writer.writeheader()
        for example in examples:
            writer.writerow(
                {
                    "source_id": example.source_id,
                    "product_code": example.product_code,
                    "name": example.name,
                    "categories": example.categories,
                    "quantity": format(example.quantity, ".12g"),
                    "unit": example.unit,
                    "price_eur": format(example.price_eur, ".12g"),
                    "unit_price_eur": format(example.unit_price_eur, ".12g"),
                    "quantity_source": example.quantity_source,
                    "date": example.date,
                    "location_osm_id": example.location_osm_id,
                    "location_osm_type": example.location_osm_type,
                }
            )


def preprocess_products(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_PREPROCESSED,
) -> list[TrainingExample]:
    examples = _read_product_examples(input_path)
    _write_training_examples(examples, output_path)
    return examples


def _location_key(location_osm_type: str, location_osm_id: str) -> str:
    type_prefix = {"NODE": "N", "WAY": "W", "RELATION": "R"}.get(
        location_osm_type.upper()
    )
    if not type_prefix or not location_osm_id:
        raise ValueError(
            f"Unsupported or missing OSM location: "
            f"{location_osm_type!r} {location_osm_id!r}."
        )
    return f"{type_prefix}{location_osm_id}"


def _load_country_cache(cache_path: Path) -> dict[str, dict[str, str]]:
    if not cache_path.exists():
        return {}
    with cache_path.open("r", encoding="utf-8") as cache_file:
        cache = json.load(cache_file)
    if not isinstance(cache, dict):
        raise ValueError(f"Invalid OSM country cache: {cache_path}")
    normalized: dict[str, dict[str, str]] = {}
    for key, value in cache.items():
        if value is None:
            normalized[str(key)] = {}
        elif isinstance(value, dict):
            normalized[str(key)] = {
                str(field): str(field_value)
                for field, field_value in value.items()
                if field in {"country", "country_code"}
            }
        else:
            raise ValueError(f"Invalid OSM country cache entry for {key!r}.")
    return normalized


def _save_country_cache(
    cache_path: Path,
    cache: dict[str, dict[str, str]],
) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = cache_path.with_name(f".{cache_path.name}.tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as cache_file:
            json.dump(cache, cache_file, ensure_ascii=True, indent=2, sort_keys=True)
            cache_file.write("\n")
        temporary_path.replace(cache_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _country_details_for_locations(
    locations: set[tuple[str, str]],
    cache_path: Path,
) -> dict[str, dict[str, str]]:
    cache = _load_country_cache(cache_path)
    keys = {
        _location_key(location_type, location_id)
        for location_type, location_id in locations
    }
    missing = sorted(keys - cache.keys())
    for start in range(0, len(missing), 50):
        batch = missing[start : start + 50]
        query = urlencode(
            {
                "osm_ids": ",".join(batch),
                "format": "jsonv2",
                "addressdetails": "1",
            }
        )
        request = Request(
            f"{NOMINATIM_LOOKUP_URL}?{query}",
            headers={
                "User-Agent": "ingredient-price-model/1.0 (local training data preparation)"
            },
        )
        with urlopen(request, timeout=30) as response:
            results = json.load(response)
        if not isinstance(results, list):
            raise ValueError("Unexpected response from the OSM Nominatim lookup.")
        for key in batch:
            cache[key] = {}
        for result in results:
            if not isinstance(result, dict):
                continue
            osm_type = str(result.get("osm_type", "")).upper()
            osm_id = str(result.get("osm_id", ""))
            key = _location_key(osm_type, osm_id)
            address = result.get("address", {})
            if not isinstance(address, dict):
                continue
            country = str(address.get("country", "")).strip()
            country_code = str(address.get("country_code", "")).strip().casefold()
            cache[key] = {
                "country": country,
                "country_code": country_code,
            }
        _save_country_cache(cache_path, cache)
        if start + 50 < len(missing):
            time.sleep(1)
    return cache


def _filter_examples_by_scope(
    examples: list[TrainingExample],
    *,
    start_date: date,
    end_date: date,
    country: str | None,
    country_details: dict[str, dict[str, str]],
) -> tuple[list[TrainingExample], int, int, int]:
    if start_date > end_date:
        raise ValueError("Start date must not be after end date.")
    if country is not None and not country.strip():
        raise ValueError("Country must be a non-empty name or ISO code.")
    selected_dates: list[TrainingExample] = []
    for example in examples:
        try:
            example_date = date.fromisoformat(example.date)
        except ValueError:
            continue
        if start_date <= example_date <= end_date:
            selected_dates.append(example)

    if country is None:
        return selected_dates, len(examples) - len(selected_dates), 0, 0

    country_match = country.strip().casefold()
    selected_country: list[TrainingExample] = []
    country_excluded = 0
    unresolved_country = 0
    for example in selected_dates:
        try:
            key = _location_key(example.location_osm_type, example.location_osm_id)
        except ValueError:
            unresolved_country += 1
            continue
        details = country_details.get(key, {})
        resolved_country = details.get("country", "").casefold()
        resolved_code = details.get("country_code", "").casefold()
        if not resolved_country and not resolved_code:
            unresolved_country += 1
            continue
        if country_match in {resolved_country, resolved_code}:
            selected_country.append(example)
        else:
            country_excluded += 1
    return (
        selected_country,
        len(examples) - len(selected_dates),
        country_excluded,
        unresolved_country,
    )


def _audit_unit_prices(
    examples: list[TrainingExample],
    audit_path: Path,
) -> tuple[list[TrainingExample], int]:
    valid_indices = [
        index
        for index, example in enumerate(examples)
        if math.isfinite(example.unit_price_eur) and example.unit_price_eur > 0
    ]
    name_counts = Counter(
        (examples[index].name, examples[index].unit)
        for index in valid_indices
    )
    category_prices: dict[tuple[str, str], list[float]] = {}
    for index in valid_indices:
        example = examples[index]
        if name_counts[(example.name, example.unit)] >= MIN_OUTLIER_GROUP_SIZE:
            continue
        for category in dict.fromkeys(example.categories.split(" | ")):
            if category and category.casefold() not in GENERIC_CATEGORY_NAMES:
                category_prices.setdefault((category, example.unit), []).append(
                    math.log(example.unit_price_eur)
                )

    assigned_groups: dict[int, tuple[str, str, str] | None] = {}
    grouped_prices: dict[tuple[str, str, str], list[float]] = {}
    for index, example in enumerate(examples):
        if not math.isfinite(example.unit_price_eur) or example.unit_price_eur <= 0:
            assigned_groups[index] = None
            continue
        name_key = (example.name, example.unit)
        if name_counts[name_key] >= MIN_OUTLIER_GROUP_SIZE:
            group = ("ingredient", example.name, example.unit)
        else:
            group = None
            for category in reversed(example.categories.split(" | ")):
                category_key = (category, example.unit)
                if (
                    category
                    and category.casefold() not in GENERIC_CATEGORY_NAMES
                    and len(category_prices.get(category_key, ()))
                    >= MIN_OUTLIER_GROUP_SIZE
                ):
                    group = ("category", category, example.unit)
                    break
        assigned_groups[index] = group
        if group is not None:
            grouped_prices.setdefault(group, []).append(
                math.log(example.unit_price_eur)
            )

    bounds: dict[tuple[str, str, str], tuple[float, float, int]] = {}
    for key, log_prices in grouped_prices.items():
        if len(log_prices) < MIN_OUTLIER_GROUP_SIZE:
            continue
        first_quartile, _, third_quartile = statistics.quantiles(
            log_prices,
            n=4,
            method="inclusive",
        )
        spread = third_quartile - first_quartile
        bounds[key] = (
            first_quartile - 1.5 * spread,
            third_quartile + 1.5 * spread,
            len(log_prices),
        )

    retained: list[TrainingExample] = []
    excluded_count = 0
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("w", newline="", encoding="utf-8") as audit_file:
        writer = csv.DictWriter(audit_file, fieldnames=PRICE_AUDIT_FIELDS)
        writer.writeheader()
        for index, example in enumerate(examples):
            assigned_group = assigned_groups[index]
            group_bounds = bounds.get(assigned_group) if assigned_group else None
            excluded = False
            if not math.isfinite(example.unit_price_eur) or example.unit_price_eur <= 0:
                status = "invalid_unit_price"
                excluded = True
                lower_price = upper_price = ""
                group_count = 0
                comparison_group = ""
            elif group_bounds is None:
                status = "insufficient_comparables"
                lower_price = upper_price = ""
                group_count = 0
                comparison_group = ""
            else:
                lower_log, upper_log, group_count = group_bounds
                lower_price = format(math.exp(lower_log), ".12g")
                upper_price = format(math.exp(upper_log), ".12g")
                log_price = math.log(example.unit_price_eur)
                comparison_group = f"{assigned_group[0]}:{assigned_group[1]}"
                if log_price < lower_log or log_price > upper_log:
                    status = "outlier"
                    excluded = True
                else:
                    status = "within_range"

            if excluded:
                excluded_count += 1
            else:
                retained.append(example)
            writer.writerow(
                {
                    **{
                        field: getattr(example, field)
                        for field in TRAINING_FIELDS
                        if field not in {"unit_price_eur"}
                    },
                    "unit_price_eur": format(example.unit_price_eur, ".12g"),
                    "comparison_group": comparison_group,
                    "group_count": group_count,
                    "lower_unit_price_eur": lower_price,
                    "upper_unit_price_eur": upper_price,
                    "audit_status": status,
                    "excluded_from_training": str(excluded).lower(),
                }
            )
    return retained, excluded_count


def prepare_training_data(
    input_path: Path,
    output_path: Path,
    *,
    start_date: date,
    end_date: date,
    country: str | None,
    country_cache_path: Path,
    audit_path: Path,
) -> tuple[list[TrainingExample], dict[str, int]]:
    if start_date > end_date:
        raise ValueError("Start date must not be after end date.")
    if country is not None and not country.strip():
        raise ValueError("Country must be a non-empty name or ISO code.")
    examples, clean_rows, food_excluded = _read_food_product_examples(input_path)
    selected_dates = []
    for example in examples:
        try:
            example_date = date.fromisoformat(example.date)
        except ValueError:
            continue
        if start_date <= example_date <= end_date:
            selected_dates.append(example)

    if country is None:
        country_details = {}
    else:
        locations = {
            (example.location_osm_type, example.location_osm_id)
            for example in selected_dates
            if example.location_osm_type in {"NODE", "WAY", "RELATION"}
            and example.location_osm_id
        }
        country_details = _country_details_for_locations(
            locations,
            country_cache_path,
        )
    (
        selected,
        date_excluded,
        country_excluded,
        country_unresolved,
    ) = _filter_examples_by_scope(
        examples,
        start_date=start_date,
        end_date=end_date,
        country=country,
        country_details=country_details,
    )
    retained, outlier_excluded = _audit_unit_prices(selected, audit_path)
    _write_training_examples(retained, output_path)
    return retained, {
        "clean_rows": clean_rows,
        "food_excluded": food_excluded,
        "date_excluded": date_excluded,
        "country_excluded": country_excluded,
        "country_unresolved": country_unresolved,
        "outlier_excluded": outlier_excluded,
    }


def _feature_ids(name: str, categories: str, unit: str) -> list[int]:
    name_words = _WORD_PATTERN.findall(name)
    category_words = _WORD_PATTERN.findall(categories)
    features = [f"name:{word}" for word in name_words[:32]]
    features.extend(
        f"namepair:{left}_{right}"
        for left, right in zip(name_words, name_words[1:])
    )
    features.extend(f"category:{word}" for word in category_words[:48])
    features.append(f"unit:{unit}")
    hashed = {
        int.from_bytes(
            hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest(),
            "little",
        )
        % (HASH_SIZE - 1)
        + 1
        for feature in features
    }
    return sorted(hashed)


class IngredientPriceRegressor(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.text = nn.EmbeddingBag(
            HASH_SIZE,
            EMBEDDING_SIZE,
            mode="mean",
            include_last_offset=True,
        )
        self.regressor = nn.Sequential(
            nn.Linear(EMBEDDING_SIZE, 64),
            nn.ReLU(),
            nn.Dropout(0.15),
            nn.Linear(64, 32),
            nn.ReLU(),
            nn.Linear(32, 1),
        )

    def forward(
        self,
        token_ids: torch.Tensor,
        offsets: torch.Tensor,
    ) -> torch.Tensor:
        text_embedding = self.text(token_ids, offsets)
        return self.regressor(text_embedding).reshape(-1)


def _split_indices(examples: list[TrainingExample]) -> tuple[list[int], list[int]]:
    train: list[int] = []
    validation: list[int] = []
    for index, example in enumerate(examples):
        digest = hashlib.sha1(example.split_group.encode("utf-8")).digest()
        if digest[0] % 10 == 0:
            validation.append(index)
        else:
            train.append(index)
    if not validation or len(train) < 2:
        train = list(range(len(examples)))
        validation = train[::10]
        train = [index for index in train if index not in set(validation)]
    return train, validation


def _make_batch(
    examples: list[TrainingExample],
    feature_cache: list[list[int]],
    indices: list[int],
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    tokens: list[int] = []
    offsets = [0]
    targets: list[float] = []
    for index in indices:
        tokens.extend(feature_cache[index])
        offsets.append(len(tokens))
        example = examples[index]
        targets.append(math.log(example.unit_price_eur))
    return (
        torch.tensor(tokens, dtype=torch.long, device=device),
        torch.tensor(offsets, dtype=torch.long, device=device),
        torch.tensor(targets, dtype=torch.float32, device=device),
    )


def _build_unit_price_medians(
    examples: list[TrainingExample],
    indices: Sequence[int],
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    name_prices: dict[tuple[str, str], list[float]] = defaultdict(list)
    category_prices: dict[tuple[str, str], list[float]] = defaultdict(list)
    for index in indices:
        example = examples[index]
        name_prices[(example.name, example.unit)].append(example.unit_price_eur)
        for category in dict.fromkeys(example.categories.split(" | ")):
            if category and category.casefold() not in GENERIC_CATEGORY_NAMES:
                category_prices[(category, example.unit)].append(
                    example.unit_price_eur
                )

    name_medians: dict[str, dict[str, float]] = defaultdict(dict)
    for (name, unit), prices in name_prices.items():
        if len(prices) >= MIN_NAME_MEDIAN_SUPPORT:
            name_medians[unit][name] = statistics.median(prices)

    category_medians: dict[str, dict[str, float]] = defaultdict(dict)
    for (category, unit), prices in category_prices.items():
        if len(prices) >= MIN_CATEGORY_MEDIAN_SUPPORT:
            category_medians[unit][category] = statistics.median(prices)
    return dict(name_medians), dict(category_medians)


def _lookup_unit_price_median(
    name: str,
    unit: str,
    categories: Sequence[str],
    name_medians: dict[str, dict[str, float]],
    category_medians: dict[str, dict[str, float]],
) -> float | None:
    name_median = name_medians.get(unit, {}).get(name)
    if name_median is not None:
        return name_median
    for category in reversed(categories):
        if category.casefold() in GENERIC_CATEGORY_NAMES:
            continue
        category_median = category_medians.get(unit, {}).get(category)
        if category_median is not None:
            return category_median
    return None


def train_model(
    examples: list[TrainingExample],
    model_path: Path = DEFAULT_MODEL,
    *,
    epochs: int = 12,
    batch_size: int = 1024,
    seed: int = 42,
) -> dict[str, float]:
    if epochs <= 0 or batch_size <= 0:
        raise ValueError("Epoch count and batch size must be positive.")
    if len(examples) < 10:
        raise ValueError(
            f"Need at least 10 clean training rows; only found {len(examples)}."
        )
    torch.manual_seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    train_indices, validation_indices = _split_indices(examples)
    if not validation_indices:
        raise ValueError("Could not create a non-empty validation split.")
    train_name_medians, train_category_medians = _build_unit_price_medians(
        examples,
        train_indices,
    )

    feature_cache = [
        _feature_ids(example.name, example.categories, example.unit)
        for example in examples
    ]
    model = IngredientPriceRegressor().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=1e-4)
    loss_function = nn.SmoothL1Loss(beta=0.25)
    best_validation_loss = math.inf
    best_state: dict[str, torch.Tensor] | None = None

    for epoch in range(epochs):
        model.train()
        shuffled = torch.randperm(len(train_indices)).tolist()
        for start in range(0, len(shuffled), batch_size):
            batch_indices = [
                train_indices[offset]
                for offset in shuffled[start : start + batch_size]
            ]
            tokens, offsets, targets = _make_batch(
                examples,
                feature_cache,
                batch_indices,
                device,
            )
            optimizer.zero_grad(set_to_none=True)
            predictions = model(tokens, offsets)
            loss = loss_function(predictions, targets)
            loss.backward()
            optimizer.step()

        model.eval()
        validation_loss_sum = 0.0
        validation_count = 0
        with torch.no_grad():
            for start in range(0, len(validation_indices), batch_size):
                batch_indices = validation_indices[start : start + batch_size]
                tokens, offsets, targets = _make_batch(
                    examples,
                    feature_cache,
                    batch_indices,
                    device,
                )
                predictions = model(tokens, offsets)
                validation_loss_sum += (
                    loss_function(predictions, targets).item() * len(batch_indices)
                )
                validation_count += len(batch_indices)
        validation_loss = validation_loss_sum / validation_count
        print(
            f"Epoch {epoch + 1}/{epochs}: "
            f"validation log-price loss {validation_loss:.4f}"
        )
        if validation_loss < best_validation_loss:
            best_validation_loss = validation_loss
            best_state = {
                key: value.detach().cpu().clone()
                for key, value in model.state_dict().items()
            }

    if best_state is None:
        raise RuntimeError("Training completed without a valid model checkpoint.")
    model.load_state_dict(best_state)
    model.eval()

    actual_prices: list[float] = []
    neural_prices: list[float] = []
    predicted_prices: list[float] = []
    lookup_count = 0
    with torch.no_grad():
        for start in range(0, len(validation_indices), batch_size):
            batch_indices = validation_indices[start : start + batch_size]
            tokens, offsets, _ = _make_batch(
                examples,
                feature_cache,
                batch_indices,
                device,
            )
            predicted_log_prices = model(tokens, offsets).cpu().tolist()
            for value, index in zip(
                predicted_log_prices,
                batch_indices,
                strict=True,
            ):
                example = examples[index]
                neural_unit_price = math.exp(value)
                matched_median = _lookup_unit_price_median(
                    example.name,
                    example.unit,
                    example.categories.split(" | "),
                    train_name_medians,
                    train_category_medians,
                )
                if matched_median is None:
                    unit_price = neural_unit_price
                else:
                    unit_price = matched_median
                    lookup_count += 1
                neural_prices.append(neural_unit_price * example.quantity)
                predicted_prices.append(unit_price * example.quantity)
                actual_prices.append(example.price_eur)

    absolute_errors = [
        abs(predicted - actual)
        for predicted, actual in zip(predicted_prices, actual_prices, strict=True)
    ]
    percentage_errors = sorted(
        error / actual
        for error, actual in zip(absolute_errors, actual_prices, strict=True)
        if actual > 0
    )
    median_percentage_error = percentage_errors[len(percentage_errors) // 2]
    neural_absolute_errors = [
        abs(predicted - actual)
        for predicted, actual in zip(neural_prices, actual_prices, strict=True)
    ]
    neural_percentage_errors = sorted(
        error / actual
        for error, actual in zip(neural_absolute_errors, actual_prices, strict=True)
        if actual > 0
    )
    metrics = {
        "validation_mae_eur": sum(absolute_errors) / len(absolute_errors),
        "validation_median_absolute_percentage_error": median_percentage_error,
        "validation_neural_mae_eur": (
            sum(neural_absolute_errors) / len(neural_absolute_errors)
        ),
        "validation_neural_median_absolute_percentage_error": (
            neural_percentage_errors[len(neural_percentage_errors) // 2]
        ),
        "validation_median_lookup_coverage": lookup_count / len(validation_indices),
    }
    all_name_medians, all_category_medians = _build_unit_price_medians(
        examples,
        range(len(examples)),
    )
    model_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": best_state,
            "hash_size": HASH_SIZE,
            "embedding_size": EMBEDDING_SIZE,
            "unit_price_medians_by_name": all_name_medians,
            "unit_price_medians_by_category": all_category_medians,
        },
        model_path,
    )
    return metrics


@lru_cache(maxsize=4)
def _load_estimator_checkpoint(
    model_path: Path,
    modified_ns: int,
) -> tuple[dict[str, Any], IngredientPriceRegressor]:
    checkpoint = torch.load(model_path, map_location="cpu", weights_only=True)
    if model_path.stat().st_mtime_ns != modified_ns:
        raise RuntimeError("Price-model checkpoint changed while it was loading.")
    model = IngredientPriceRegressor()
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    return checkpoint, model


def estimate_cost(
    model_path: Path,
    name: str,
    quantity: float,
    unit: str,
    categories: str = "",
) -> float:
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("Quantity must be a positive finite number.")
    normalized_quantity = _quantity_from_value(str(quantity), unit)
    if normalized_quantity is None:
        raise ValueError(f"Unsupported quantity unit: {unit!r}.")
    quantity, normalized_unit = normalized_quantity
    normalized_name = normalize_name(name)
    if not normalized_name:
        raise ValueError("Ingredient name must contain at least one usable word.")
    normalized_category = _normalized_categories(categories)

    checkpoint, model = _load_estimator_checkpoint(
        model_path,
        model_path.stat().st_mtime_ns,
    )
    median_unit_price = _lookup_unit_price_median(
        normalized_name,
        normalized_unit,
        normalized_category.split(" | ") if normalized_category else [],
        checkpoint.get("unit_price_medians_by_name", {}),
        checkpoint.get("unit_price_medians_by_category", {}),
    )
    if median_unit_price is not None:
        return median_unit_price * quantity

    tokens = _feature_ids(normalized_name, normalized_category, normalized_unit)
    with torch.no_grad():
        prediction = model(
            torch.tensor(tokens, dtype=torch.long),
            torch.tensor([0, len(tokens)], dtype=torch.long),
        )
    return math.exp(float(prediction.item())) * quantity


def _train_command(args: argparse.Namespace) -> int:
    country = None if args.all_countries else args.country
    examples, preparation_counts = prepare_training_data(
        args.input,
        args.preprocessed_output,
        start_date=args.start_date,
        end_date=args.end_date,
        country=country,
        country_cache_path=args.country_cache,
        audit_path=args.audit_output,
    )
    print(
        f"Prepared {len(examples):,} examples from {args.input}; "
        f"excluded {preparation_counts['food_excluded']:,} without recognized "
        f"food categories, {preparation_counts['date_excluded']:,} outside "
        f"the date range, {preparation_counts['country_excluded']:,} in other "
        f"countries, {preparation_counts['country_unresolved']:,} with "
        f"unresolved locations, and "
        f"{preparation_counts['outlier_excluded']:,} suspicious "
        f"unit-price outliers. Saved training data to "
        f"{args.preprocessed_output} and audit to {args.audit_output}."
    )
    metrics = train_model(
        examples,
        args.model_output,
        epochs=args.epochs,
        batch_size=args.batch_size,
        seed=args.seed,
    )
    print(
        f"Saved model to {args.model_output}. "
        f"Validation MAE: €{metrics['validation_mae_eur']:.2f} "
        f"(neural-only €{metrics['validation_neural_mae_eur']:.2f}); "
        f"median absolute percentage error: "
        f"{metrics['validation_median_absolute_percentage_error']:.1%} "
        f"(neural-only "
        f"{metrics['validation_neural_median_absolute_percentage_error']:.1%}); "
        f"median lookup coverage: "
        f"{metrics['validation_median_lookup_coverage']:.1%}."
    )
    return 0


def _estimate_command(args: argparse.Namespace) -> int:
    cost = estimate_cost(
        args.model,
        args.name,
        args.quantity,
        args.unit,
        args.categories,
    )
    print(
        f"Estimated cost: €{cost:.2f} "
        f"for {args.quantity:g} {args.unit} of {args.name}."
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Train and query a PyTorch grocery ingredient price estimator."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    train_parser = commands.add_parser(
        "train", help="preprocess grocery_products_eur.csv and train the model"
    )
    train_parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    train_parser.add_argument(
        "--preprocessed-output",
        type=Path,
        default=DEFAULT_PREPROCESSED,
    )
    train_parser.add_argument("--model-output", type=Path, default=DEFAULT_MODEL)
    train_parser.add_argument("--epochs", type=int, default=12)
    train_parser.add_argument("--batch-size", type=int, default=1024)
    train_parser.add_argument("--seed", type=int, default=42)
    train_parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=date.today() - timedelta(days=365),
        help="inclusive date filter (default: 365 days before today)",
    )
    train_parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=date.today(),
        help="inclusive date filter (default: today)",
    )
    train_parser.add_argument(
        "--country",
        default="France",
        help="country name or ISO country code to include (default: France)",
    )
    train_parser.add_argument(
        "--all-countries",
        action="store_true",
        help="disable country filtering",
    )
    train_parser.add_argument(
        "--country-cache",
        type=Path,
        default=DEFAULT_COUNTRY_CACHE,
        help="cache for OSM location-to-country lookups",
    )
    train_parser.add_argument(
        "--audit-output",
        type=Path,
        default=DEFAULT_PRICE_AUDIT,
        help="CSV report of unit-price outliers and retained rows",
    )
    train_parser.set_defaults(handler=_train_command)

    estimate_parser = commands.add_parser(
        "estimate", help="estimate the EUR cost for an ingredient quantity"
    )
    estimate_parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    estimate_parser.add_argument("--name", required=True)
    estimate_parser.add_argument("--quantity", type=float, required=True)
    estimate_parser.add_argument(
        "--unit",
        required=True,
        choices=sorted(_UNIT_ALIASES),
    )
    estimate_parser.add_argument("--categories", default="")
    estimate_parser.set_defaults(handler=_estimate_command)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
