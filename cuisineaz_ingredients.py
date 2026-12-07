from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import re
import sys
import unicodedata
import warnings
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Mapping, Sequence

from cuisineaz_config import SCRAPPED_DIR
from cuisineaz_translation import IngredientTranslator

ROOT = Path(__file__).resolve().parent
DEFAULT_GROCERY_PRICES = ROOT.parent / "grocery_prices_eur.csv"
DEFAULT_PRICE_MODEL = ROOT / "ingredient_price_model_hybrid_20epoch.pt"

INGREDIENT_FIELDS = (
    "recipe_url",
    "sitemap_lastmod",
    "ingredient_index",
    "raw_ingredient",
    "original_amount",
    "amount",
    "tokenized_item",
    "tokenized_item_translation",
    "matched_price_category",
    "matched_price_source",
    "matched_price_date",
    "cost_eur",
    "cost_status",
    "rough estimate match",
    "rough cost",
    "model_estimated_cost_eur",
    "model_estimate_status",
)
PriceModelEstimator = Callable[[Path, str, float, str], float]
INGREDIENT_PAIRS_FIELD = "ingredient_pairs"
AI_MATCH_REVIEW_FIELDS = (
    "tokenized_item",
    "tokenized_item_translation",
    "occurrences",
    "cost_statuses",
    "examples",
    "candidate_id",
    "candidate_title",
    "candidate_source",
    "candidate_units",
    "candidate_categories",
    "relation",
    "confidence",
    "classification_status",
    "model_error",
    "model_response",
    "candidate_shortlist",
    "shortlist_fingerprint",
    "model",
    "decision",
)

_NUMBER_PATTERN = re.compile(
    r"^\s*(?P<number>\d+\s*/\s*\d+|\d+(?:[.,]\d+)?)\s*(?P<rest>.*)$"
)
_METRIC_UNITS = {
    "kilogramme": ("g", Decimal("1000")),
    "kilogrammes": ("g", Decimal("1000")),
    "kg": ("g", Decimal("1000")),
    "gramme": ("g", Decimal("1")),
    "grammes": ("g", Decimal("1")),
    "gr": ("g", Decimal("1")),
    "g": ("g", Decimal("1")),
    "milligramme": ("g", Decimal("0.001")),
    "milligrammes": ("g", Decimal("0.001")),
    "mg": ("g", Decimal("0.001")),
    "millilitre": ("ml", Decimal("1")),
    "millilitres": ("ml", Decimal("1")),
    "ml": ("ml", Decimal("1")),
    "centilitre": ("ml", Decimal("10")),
    "centilitres": ("ml", Decimal("10")),
    "cl": ("ml", Decimal("10")),
    "litre": ("ml", Decimal("1000")),
    "litres": ("ml", Decimal("1000")),
    "l": ("ml", Decimal("1000")),
}
_METRIC_UNIT_PATTERN = re.compile(
    rf"^\s*(?P<unit>{'|'.join(sorted(_METRIC_UNITS, key=len, reverse=True))})"
    r"\b\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_SPOON_UNIT_PATTERN = re.compile(
    r"^\s*(?P<unit>"
    r"tablespoons?|tbsp\.?|tbs\.?"
    r"|teaspoons?|tsp\.?"
    r"|c\.?\s*à\s*(?:soupe|café)"
    r"|cuill(?:e|è)res?(?:\(s\))?\s+à\s+(?:soupe|café)"
    r")(?=\s|$|[.,;])\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_PIECE_UNIT_PATTERN = re.compile(
    r"^\s*(?P<unit>"
    r"pièces?(?:\(s\))?"
    r"|unités?(?:\(s\))?"
    r"|gousses?(?:\(s\))?"
    r"|cloves?(?:\(s\))?"
    r"|cubes?(?:\(s\))?"
    r"|bâtons?(?:\(s\))?"
    r"|[eé]toiles?(?:\(s\))?"
    r"|clous?(?:\(s\))?"
    r"|branches?(?:\(s\))?"
    r"|feuilles?(?:\(s\))?"
    r"|leaves?|leaf"
    r"|tranches?(?:\(s\))?"
    r"|galettes?(?:\(s\))?"
    r"|sachets?(?:\(s\))?"
    r"|boîtes?(?:\(s\))?"
    r"|brins?(?:\(s\))?"
    r"|bâtonnets?(?:\(s\))?"
    r")(?=\s|$|[.,;])\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_OTHER_UNIT_PATTERN = re.compile(
    r"^\s*(?P<unit>pincées?(?:\(s\))?|poignées?(?:\(s\))?|verres?(?:\(s\))?)"
    r"(?=\s|$|[.,;])\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_LEADING_ARTICLES = re.compile(
    r"^(?:de\s+|d['’]\s*|du\s+|des\s+|la\s+|le\s+|les\s+|l['’]\s*|of\s+|the\s+)",
    re.I,
)
_MODEL_STOP_WORDS = {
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
_MODEL_SIZE_PATTERN = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)?\s*"
    r"(?:kg|kgs|g|gr|ml|cl|l|pcs?|pieces?|units?|unites?|"
    r"kilograms?|kilos?|grams?|grammes?|liters?|litres?|"
    r"milliliters?|millilitres?|centiliters?|centilitres?)"
    r"(?![a-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedIngredient:
    raw_ingredient: str
    original_amount: str
    amount: str
    tokenized_item: str


@dataclass(frozen=True)
class GroceryPrice:
    title: str
    date: str
    unit_price: Decimal
    unit: str
    source_type: str = "CATEGORY"
    categories: str = ""


@dataclass(frozen=True)
class GroceryPriceIndex:
    category_prices: dict[str, tuple[GroceryPrice, ...]]
    product_prices: dict[str, tuple[GroceryPrice, ...]]
    product_titles_by_word: dict[str, frozenset[str]]


@dataclass(frozen=True)
class RoughPriceEstimate:
    title: str
    source_type: str
    relation: str
    confidence: Decimal
    prices: tuple[GroceryPrice, ...]


_PRICE_UNITS = {
    "KILOGRAM": "kg",
    "LITER": "l",
    "UNIT": "piece",
}
_MATCH_MODIFIERS = {
    "chopped",
    "crushed",
    "diced",
    "dried",
    "finely",
    "fresh",
    "grated",
    "ground",
    "minced",
    "peeled",
    "raw",
    "roasted",
    "sliced",
    "whole",
}
_AMOUNT_PATTERN = re.compile(
    r"^\s*(?P<number>\d+(?:[.,]\d+)?|\d+\s*/\s*\d+)\s+(?P<unit>.+?)\s*$"
)


def _decimal_value(value: str) -> Decimal:
    if "/" in value:
        numerator, denominator = value.split("/", 1)
        divisor = Decimal(denominator.strip())
        if divisor == 0:
            raise ValueError("An ingredient quantity cannot have a zero denominator.")
        return Decimal(numerator.strip()) / divisor
    return Decimal(value.replace(",", "."))


def _format_decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _clean_item(value: str) -> str:
    item = re.sub(r"\((?:s|x)\)", "", value, flags=re.IGNORECASE)
    item = re.sub(r"\s+", " ", item).strip(" \t,;:.")
    while match := _LEADING_ARTICLES.match(item):
        item = item[match.end() :].strip()
    return item.lower()


def _has_usable_ingredient_name(value: str) -> bool:
    normalized = (
        unicodedata.normalize(
            "NFKD",
            value.replace("œ", "oe")
            .replace("Œ", "OE")
            .replace("æ", "ae")
            .replace("Æ", "AE"),
        )
        .encode("ascii", "ignore")
        .decode("ascii")
        .casefold()
    )
    normalized = _MODEL_SIZE_PATTERN.sub(" ", normalized)
    normalized = re.sub(r"\bx\b", " ", normalized)
    normalized = re.sub(r"\b\d+(?:[.,]\d+)?\s*%?", " ", normalized)
    words = re.findall(r"[a-z0-9]+", normalized)
    return any(
        not word.isdigit() and word not in _MODEL_STOP_WORDS
        for word in words
    )


def _normalized_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", text.lower())

    def singular(word: str) -> str:
        if word.endswith("ies") and len(word) > 4:
            return f"{word[:-3]}y"
        if word.endswith(("ches", "shes", "xes", "zes")):
            return word[:-2]
        if word.endswith("oes") and len(word) > 4:
            return word[:-2]
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            return word[:-1]
        return word

    return " ".join(singular(word) for word in words)


_INGREDIENT_MATCH_ALIASES = {
    "poudre d amande": ("amande", "almonds"),
    "gousse d ail": ("garlic",),
    "sucre roux": ("sucre roux de canne", "brown sugar"),
    "creme chantilly": ("creme fouettee", "whipped cream"),
}


def _ingredient_match_names(
    tokenized_item: str,
    translated_item: str,
) -> tuple[str, ...]:
    names = (
        tokenized_item,
        translated_item,
        *_INGREDIENT_MATCH_ALIASES.get(_normalized_name(tokenized_item), ()),
    )
    return tuple(
        dict.fromkeys(
            normalized
            for name in names
            if (normalized := _normalized_name(name))
        )
    )


def _price_candidate_id(normalized_title: str, source_type: str) -> str:
    value = f"{source_type}\0{normalized_title}".encode("utf-8")
    digest = hashlib.sha256(value).hexdigest()
    return f"{source_type.lower()}-{digest}"


def load_approved_ai_matches(
    path: Path,
    prices: GroceryPriceIndex,
) -> dict[tuple[str, str], tuple[GroceryPrice, ...]]:
    if not path.is_file():
        return {}

    approved_rows: list[tuple[int, tuple[str, str], str]] = []
    with path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames is None:
            raise ValueError(f"Missing CSV header in {path}.")
        required_fields = {
            "tokenized_item",
            "tokenized_item_translation",
            "candidate_id",
            "relation",
            "decision",
        }
        missing_fields = required_fields - set(reader.fieldnames)
        if missing_fields:
            raise ValueError(
                f"Missing required AI-match columns in {path}: "
                f"{', '.join(sorted(missing_fields))}."
            )
        for row_number, row in enumerate(reader, start=2):
            if row.get("decision", "").strip().lower() != "approved":
                continue
            relation = row.get("relation", "").strip().lower()
            if relation not in {"exact", "equivalent"}:
                raise ValueError(
                    f"Approved AI match must have an exact or equivalent "
                    f"relation in {path}, row {row_number}."
                )
            candidate_id = row.get("candidate_id", "").strip()
            key = (
                _normalized_name(row.get("tokenized_item", "")),
                _normalized_name(row.get("tokenized_item_translation", "")),
            )
            if not key[0]:
                raise ValueError(
                    f"Approved AI match has no ingredient name in {path}, "
                    f"row {row_number}."
                )
            approved_rows.append((row_number, key, candidate_id))

    if not approved_rows:
        return {}
    required_candidate_ids = {candidate_id for _, _, candidate_id in approved_rows}
    candidates = {
        _price_candidate_id(title, source_type): price_options
        for source_type, price_groups in (
            ("CATEGORY", prices.category_prices),
            ("PRODUCT", prices.product_prices),
        )
        for title, price_options in price_groups.items()
        if _price_candidate_id(title, source_type) in required_candidate_ids
    }
    approved: dict[tuple[str, str], tuple[GroceryPrice, ...]] = {}
    for row_number, key, candidate_id in approved_rows:
        if candidate_id not in candidates:
            raise ValueError(
                f"Unknown grocery-price candidate in {path}, row {row_number}: "
                f"{candidate_id!r}."
            )
        if key in approved and approved[key] != candidates[candidate_id]:
            raise ValueError(
                f"Conflicting approved AI matches in {path}, row {row_number}."
            )
        approved[key] = candidates[candidate_id]
    return approved


def load_rough_ai_matches(
    path: Path,
    prices: GroceryPriceIndex,
) -> dict[tuple[str, str], RoughPriceEstimate]:
    if not path.is_file():
        return {}

    price_candidates = {
        _price_candidate_id(title, source_type): price_options
        for source_type, price_groups in (
            ("CATEGORY", prices.category_prices),
            ("PRODUCT", prices.product_prices),
        )
        for title, price_options in price_groups.items()
    }
    rough_matches: dict[tuple[str, str], RoughPriceEstimate] = {}
    with path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames is None:
            raise ValueError(f"Missing CSV header in {path}.")
        for row_number, row in enumerate(reader, start=2):
            if row.get("classification_status") != "classified":
                continue
            if row.get("decision", "").strip().lower() == "rejected":
                continue
            relation = row.get("relation", "").strip().lower()
            if relation not in {"exact", "equivalent", "contains"}:
                continue

            candidate_id = row.get("candidate_id", "").strip()
            if not candidate_id:
                continue
            try:
                shortlist = json.loads(row.get("candidate_shortlist", ""))
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Invalid candidate_shortlist in {path}, row {row_number}."
                ) from error
            if not isinstance(shortlist, list):
                raise ValueError(
                    f"Expected candidate_shortlist to be a list in {path}, "
                    f"row {row_number}."
                )
            selected = [
                candidate
                for candidate in shortlist
                if isinstance(candidate, dict)
                and candidate.get("candidate_id") == candidate_id
            ]
            if len(selected) != 1:
                continue
            candidate = selected[0]
            source_type = candidate.get("source_type")
            title = candidate.get("title")
            candidate_prices = price_candidates.get(candidate_id)
            if (
                not isinstance(source_type, str)
                or source_type not in {"CATEGORY", "PRODUCT"}
                or not isinstance(title, str)
                or not title.strip()
                or _price_candidate_id(_normalized_name(title), source_type)
                != candidate_id
                or candidate_prices is None
            ):
                continue

            try:
                confidence = Decimal(row.get("confidence", ""))
            except InvalidOperation as error:
                raise ValueError(
                    f"Invalid confidence in {path}, row {row_number}."
                ) from error
            if not confidence.is_finite() or not Decimal("0.5") <= confidence <= 1:
                continue

            key = (
                _normalized_name(row.get("tokenized_item", "")),
                _normalized_name(row.get("tokenized_item_translation", "")),
            )
            if not key[0]:
                raise ValueError(
                    f"Missing ingredient name in {path}, row {row_number}."
                )
            estimate = RoughPriceEstimate(
                title=title.strip(),
                source_type=source_type,
                relation=relation,
                confidence=confidence,
                prices=candidate_prices,
            )
            if key in rough_matches and rough_matches[key] != estimate:
                raise ValueError(
                    f"Conflicting rough AI matches in {path}, row {row_number}."
                )
            rough_matches[key] = estimate
    return rough_matches


def load_latest_grocery_prices(
    path: Path = DEFAULT_GROCERY_PRICES,
) -> GroceryPriceIndex:
    if not path.is_file():
        raise FileNotFoundError(f"EUR grocery price CSV not found: {path}")
    observations: dict[tuple[str, str, str], list[GroceryPrice]] = {}
    with path.open("r", newline="", encoding="utf-8") as price_file:
        for row_number, row in enumerate(csv.DictReader(price_file), start=2):
            if row.get("currency") != "EUR":
                continue
            title = (
                row.get("canonical_title", "").strip()
                or row.get("title", "").strip()
            )
            normalized_title = _normalized_name(title)
            if not normalized_title:
                continue
            price_per = row.get("price_per", "")
            if price_per not in _PRICE_UNITS:
                raise ValueError(f"Unsupported price_per in {path}, row {row_number}.")
            try:
                unit_price = Decimal(row.get("price", ""))
            except InvalidOperation as error:
                raise ValueError(f"Invalid EUR price in {path}, row {row_number}.") from error
            if not unit_price.is_finite() or unit_price < 0:
                raise ValueError(f"Invalid EUR price in {path}, row {row_number}.")
            unit = _PRICE_UNITS[price_per]
            source_type = row.get("source_type") or "CATEGORY"
            observations.setdefault((normalized_title, unit, source_type), []).append(
                GroceryPrice(
                    title=title,
                    date=row.get("date", ""),
                    unit_price=unit_price,
                    unit=unit,
                    source_type=source_type,
                    categories=" ".join(
                        value
                        for value in (
                            row.get("off_categories_tags", ""),
                            row.get("off_categories_en", ""),
                        )
                        if value
                    ),
                )
            )

    latest_prices: dict[tuple[str, str], list[GroceryPrice]] = {}
    for (normalized_title, _, source_type), prices in observations.items():
        latest_date = max(price.date for price in prices)
        latest_observations = [
            price for price in prices if price.date == latest_date
        ]
        ordered_prices = sorted(price.unit_price for price in latest_observations)
        middle = len(ordered_prices) // 2
        median_price = (
            ordered_prices[middle]
            if len(ordered_prices) % 2
            else (ordered_prices[middle - 1] + ordered_prices[middle]) / 2
        )
        sample = latest_observations[0]
        categories = " ".join(
            dict.fromkeys(
                category
                for price in latest_observations
                for category in price.categories.split()
            )
        )
        latest_prices.setdefault((normalized_title, source_type), []).append(
            GroceryPrice(
                title=sample.title,
                date=latest_date,
                unit_price=median_price,
                unit=sample.unit,
                source_type=source_type,
                categories=categories,
            )
        )
    category_prices: dict[str, tuple[GroceryPrice, ...]] = {}
    product_prices: dict[str, tuple[GroceryPrice, ...]] = {}
    product_titles_by_word: dict[str, set[str]] = {}
    for (normalized_title, source_type), prices in latest_prices.items():
        price_options = tuple(prices)
        if source_type == "PRODUCT":
            product_prices[normalized_title] = price_options
            for word in set(normalized_title.split()):
                product_titles_by_word.setdefault(word, set()).add(normalized_title)
        else:
            category_prices[normalized_title] = price_options
    return GroceryPriceIndex(
        category_prices=category_prices,
        product_prices=product_prices,
        product_titles_by_word={
            word: frozenset(titles)
            for word, titles in product_titles_by_word.items()
        },
    )


def _contains_product_term(query: str, product_title: str) -> bool:
    return f" {query} " in f" {product_title} "


def _latest_product_prices(
    prices: Sequence[GroceryPrice],
) -> tuple[GroceryPrice, ...]:
    latest_by_unit: dict[str, list[GroceryPrice]] = {}
    for price in prices:
        latest_by_unit.setdefault(price.unit, []).append(price)

    result: list[GroceryPrice] = []
    for unit, unit_prices in latest_by_unit.items():
        latest_date = max(price.date for price in unit_prices)
        latest_observations = [
            price for price in unit_prices if price.date == latest_date
        ]
        ordered_prices = sorted(price.unit_price for price in latest_observations)
        middle = len(ordered_prices) // 2
        median_price = (
            ordered_prices[middle]
            if len(ordered_prices) % 2
            else (ordered_prices[middle - 1] + ordered_prices[middle]) / 2
        )
        sample = latest_observations[0]
        result.append(
            GroceryPrice(
                title=sample.title,
                date=latest_date,
                unit_price=median_price,
                unit=unit,
                source_type="PRODUCT",
                categories=sample.categories,
            )
        )
    return tuple(result)


_COMPOSITE_PRODUCT_TERMS = {
    "prepared",
    "meal",
    "ready",
    "ravioli",
    "lasagna",
    "pizza",
    "pasta",
    "sandwich",
    "dessert",
    "cake",
    "biscuit",
    "cookie",
    "drink",
    "beverage",
    "soda",
    "soft-drink",
    "energy-drink",
    "chocolate",
    "cereal-bar",
    "gorgonzola",
    "mascarpone",
}


def _product_matches_ingredient(
    query: str,
    normalized_title: str,
    price_options: tuple[GroceryPrice, ...],
) -> bool:
    query_words = set(query.split())
    core_words = query_words - _MATCH_MODIFIERS
    title_words = set(normalized_title.split())
    categories = " ".join(price.categories for price in price_options)
    category_words = set(_normalized_name(categories).split())
    category_match = bool(core_words.intersection(category_words))
    exact_title_match = bool(core_words) and core_words == title_words
    composite_terms = _COMPOSITE_PRODUCT_TERMS - core_words
    has_composite_term = bool(
        (category_words | title_words).intersection(composite_terms)
    )
    if has_composite_term:
        return False
    if category_match:
        return True
    if not exact_title_match:
        return False
    return True


def _match_grocery_price(
    tokenized_item: str,
    translated_item: str,
    prices: GroceryPriceIndex,
    *,
    product_only: bool = False,
    exact_product_title: bool = False,
) -> tuple[GroceryPrice, ...] | None:
    query_names = set(
        _ingredient_match_names(tokenized_item, translated_item)
    )
    if not query_names:
        return None

    if not product_only:
        candidates: list[tuple[float, tuple[GroceryPrice, ...]]] = []
        for normalized_title, price_options in prices.category_prices.items():
            title_words = set(normalized_title.split())
            best_score = 0.0
            for query in query_names:
                query_words = set(query.split())
                score = difflib.SequenceMatcher(None, query, normalized_title).ratio()
                extra_query_words = query_words - title_words
                if (
                    title_words
                    and title_words.issubset(query_words)
                    and extra_query_words.issubset(_MATCH_MODIFIERS)
                ):
                    score = max(score, 0.88)
                best_score = max(best_score, score)
            candidates.append((best_score, price_options))

        if candidates:
            candidates.sort(key=lambda candidate: candidate[0], reverse=True)
            if candidates[0][0] >= 0.88:
                if (
                    len(candidates) > 1
                    and candidates[0][0] - candidates[1][0] < 0.05
                ):
                    return None
                return candidates[0][1]

    product_matches: set[GroceryPrice] = set()
    for query in query_names:
        query_words = set(query.split())
        if exact_product_title:
            query_words -= _MATCH_MODIFIERS
        word_titles = [
            prices.product_titles_by_word.get(word, frozenset())
            for word in query_words
        ]
        if not word_titles or any(not titles for titles in word_titles):
            continue
        candidate_titles = set.intersection(*(set(titles) for titles in word_titles))
        for title in candidate_titles:
            price_options = prices.product_prices[title]
            if exact_product_title and query_words != set(title.split()):
                continue
            if exact_product_title:
                if _product_matches_ingredient(query, title, price_options):
                    product_matches.update(price_options)
                continue
            if _contains_product_term(query, title) and _product_matches_ingredient(
                query,
                title,
                price_options,
            ):
                product_matches.update(price_options)
    if product_matches:
        return _latest_product_prices(
            sorted(
                product_matches,
                key=lambda price: (price.date, price.title, price.unit),
            )
        )
    return None


def _ingredient_cost(
    amount: str,
    prices: tuple[GroceryPrice, ...],
) -> tuple[GroceryPrice, str, str]:
    latest_price = max(prices, key=lambda price: price.date)
    match = _AMOUNT_PATTERN.match(amount)
    if not match:
        return latest_price, "", "missing_quantity"
    quantity = _decimal_value(match.group("number"))
    unit = match.group("unit").strip().lower()

    compatible_units = {
        "kg": {"kg", "kilogram", "kilograms"},
        "l": {"l", "litre", "litres"},
        "piece": {"piece", "pieces", "unit", "units"},
    }
    compatible = [
        price
        for price in prices
        if unit in compatible_units[price.unit]
        or (unit == "g" and price.unit == "kg")
        or (unit == "ml" and price.unit == "l")
    ]
    if not compatible:
        return latest_price, "", "incompatible_units"

    price = max(compatible, key=lambda option: option.date)
    if unit == "g":
        quantity /= Decimal("1000")
    elif unit == "ml":
        quantity /= Decimal("1000")
    cost = (quantity * price.unit_price).quantize(Decimal("0.000001"))
    return price, format(cost, "f"), "matched"


def _load_price_model_estimator() -> PriceModelEstimator:
    project_root = str(ROOT)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from train_ingredient_price_model import estimate_cost

    return estimate_cost


def _estimate_model_cost(
    amount: str,
    item: str,
    translated_item: str,
    model_path: Path | None,
    estimate_price: PriceModelEstimator | None,
) -> tuple[str, str]:
    if model_path is None:
        return "", "disabled"
    match = _AMOUNT_PATTERN.match(amount)
    if not match:
        return "", "unsupported_amount"

    quantity = _decimal_value(match.group("number"))
    unit = match.group("unit").strip().casefold()
    if quantity <= 0:
        return "", "invalid_quantity"
    if unit not in {"g", "kg", "ml", "l", "piece", "pieces"}:
        return "", "unsupported_unit"
    name = translated_item.strip()
    if not _has_usable_ingredient_name(name):
        name = item.strip()
    if not _has_usable_ingredient_name(name):
        return "", "missing_name"
    if estimate_price is None:
        raise RuntimeError("The price-model estimator was not initialized.")

    try:
        estimated_cost = Decimal(
            str(estimate_price(model_path, name, float(quantity), unit))
        )
    except ValueError as error:
        if str(error) == "Ingredient name must contain at least one usable word.":
            return "", "invalid_name"
        raise
    if not estimated_cost.is_finite() or estimated_cost <= 0:
        raise ValueError(
            f"Price model returned an invalid estimate for {name!r}: "
            f"{estimated_cost}."
        )
    return format(estimated_cost.quantize(Decimal("0.000001")), "f"), "estimated"


def _piece_amount(number: str) -> str:
    value = _decimal_value(number)
    unit = "piece" if value == 1 else "pieces"
    return f"{_format_decimal(value)} {unit}"


def _spoken_unit_amount(number: str, unit: str) -> str:
    normalized_unit = unit.lower().replace("’", "'")
    if "soupe" in normalized_unit or normalized_unit.startswith(("table", "tbsp", "tbs")):
        millilitres = _decimal_value(number) * Decimal("15")
        return f"{_format_decimal(millilitres)} ml"
    if "café" in normalized_unit or normalized_unit.startswith(("tea", "tsp")):
        millilitres = _decimal_value(number) * Decimal("5")
        return f"{_format_decimal(millilitres)} ml"
    return f"{number} {unit.strip().lower()}"


def tokenize_ingredient(raw_ingredient: str) -> ParsedIngredient:
    raw = raw_ingredient.strip()
    amount = ""
    original_amount = ""
    item_text = raw

    number_match = _NUMBER_PATTERN.match(raw)
    if number_match:
        number = number_match.group("number").strip()
        rest = number_match.group("rest")
        original_amount = number
        item_text = rest

        metric_match = _METRIC_UNIT_PATTERN.match(rest)
        if metric_match:
            unit = metric_match.group("unit").lower().rstrip(".")
            base_unit, multiplier = _METRIC_UNITS[unit]
            amount = f"{_format_decimal(_decimal_value(number) * multiplier)} {base_unit}"
            original_amount = f"{number} {unit}"
            item_text = metric_match.group("rest")
        else:
            spoon_match = _SPOON_UNIT_PATTERN.match(rest)
            if spoon_match:
                unit = spoon_match.group("unit").strip()
                original_amount = f"{number} {unit}"
                amount = _spoken_unit_amount(number, unit)
                item_text = spoon_match.group("rest")
            else:
                piece_match = _PIECE_UNIT_PATTERN.match(rest)
                other_unit_match = _OTHER_UNIT_PATTERN.match(rest)
                if piece_match and piece_match.group("rest").strip():
                    unit = piece_match.group("unit").strip()
                    original_amount = f"{number} {unit}"
                    amount = _piece_amount(number)
                    item_text = piece_match.group("rest")
                elif other_unit_match:
                    unit = other_unit_match.group("unit").strip()
                    original_amount = f"{number} {unit}"
                    amount = f"{number} {unit.lower()}"
                    item_text = other_unit_match.group("rest")
                else:
                    amount = _piece_amount(number)

    return ParsedIngredient(
        raw_ingredient=raw,
        original_amount=original_amount,
        amount=amount,
        tokenized_item=_clean_item(item_text),
    )


def _ingredient_strings(
    recipe: dict[str, str],
    metadata_path: Path,
    row_number: int,
) -> list[str]:
    try:
        ingredients = json.loads(recipe.get("ingredients") or "[]")
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid ingredients JSON in {metadata_path}, row {row_number}."
        ) from error
    if not isinstance(ingredients, list) or not all(
        isinstance(value, str) for value in ingredients
    ):
        raise ValueError(
            f"Expected a list of ingredient strings in {metadata_path}, "
            f"row {row_number}."
        )
    return ingredients


def discover_metadata_files(scrapped_dir: Path = SCRAPPED_DIR) -> list[Path]:
    if not scrapped_dir.is_dir():
        raise FileNotFoundError(f"Scrapped-data folder does not exist: {scrapped_dir}")
    pattern = re.compile(r"cuisineaz_recipe_metadata_\d{4}\.csv")
    files = sorted(
        path
        for path in scrapped_dir.iterdir()
        if path.is_file() and pattern.fullmatch(path.name)
    )
    if not files:
        raise FileNotFoundError(
            f"No yearly French metadata CSV files found in {scrapped_dir}."
        )
    return files


def build_ingredients_dataset(
    metadata_files: Sequence[Path],
    dataset_path: Path,
    translate: Callable[[str], str],
    grocery_prices: GroceryPriceIndex,
    approved_ai_matches: Mapping[
        tuple[str, str],
        tuple[GroceryPrice, ...],
    ] | None = None,
    rough_ai_matches: Mapping[
        tuple[str, str],
        RoughPriceEstimate,
    ] | None = None,
    price_model_path: Path | None = None,
    price_model_estimator: PriceModelEstimator | None = None,
) -> int:
    if price_model_path is not None:
        if price_model_estimator is None and not price_model_path.is_file():
            raise FileNotFoundError(
                f"Ingredient price model not found: {price_model_path}"
            )
        if price_model_estimator is None:
            price_model_estimator = _load_price_model_estimator()
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = dataset_path.with_name(f".{dataset_path.name}.tmp")
    row_count = 0
    skipped_unusable_names = 0
    translations: dict[str, str] = {}
    price_matches: dict[
        tuple[str, str],
        tuple[GroceryPrice, ...] | None,
    ] = {}
    exact_product_price_matches: dict[
        tuple[str, str],
        tuple[GroceryPrice, ...] | None,
    ] = {}
    try:
        with temporary_path.open("w", newline="", encoding="utf-8") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=INGREDIENT_FIELDS)
            writer.writeheader()
            for metadata_path in metadata_files:
                with metadata_path.open(
                    "r",
                    newline="",
                    encoding="utf-8",
                ) as metadata_file:
                    reader = csv.DictReader(metadata_file)
                    for row_number, recipe in enumerate(reader, start=2):
                        if recipe.get("status") != "matched":
                            continue
                        ingredients = _ingredient_strings(
                            recipe,
                            metadata_path,
                            row_number,
                        )
                        for index, raw_ingredient in enumerate(ingredients, start=1):
                            ingredient = tokenize_ingredient(raw_ingredient)
                            item = ingredient.tokenized_item
                            if not _has_usable_ingredient_name(item):
                                skipped_unusable_names += 1
                                continue
                            if item and item not in translations:
                                translations[item] = translate(item)
                            translated_item = translations.get(item, "")
                            match_key = (item, translated_item)
                            if match_key not in price_matches:
                                price_matches[match_key] = _match_grocery_price(
                                    item,
                                    translated_item,
                                    grocery_prices,
                                )
                            price_options = price_matches[match_key]
                            if price_options is None:
                                matched_price = None
                                cost, cost_status = "", "no_price_match"
                            else:
                                matched_price, cost, cost_status = _ingredient_cost(
                                    ingredient.amount,
                                    price_options,
                                )
                                if cost_status == "incompatible_units":
                                    if match_key not in exact_product_price_matches:
                                        exact_product_price_matches[match_key] = (
                                            _match_grocery_price(
                                                item,
                                                translated_item,
                                                grocery_prices,
                                                product_only=True,
                                                exact_product_title=True,
                                            )
                                        )
                                    exact_product_prices = (
                                        exact_product_price_matches[match_key]
                                    )
                                    if exact_product_prices is not None:
                                        (
                                            product_price,
                                            product_cost,
                                            product_status,
                                        ) = _ingredient_cost(
                                            ingredient.amount,
                                            exact_product_prices,
                                        )
                                        if product_status == "matched":
                                            matched_price = product_price
                                            cost = product_cost
                                            cost_status = product_status
                            if (
                                approved_ai_matches
                                and cost_status
                                in {"no_price_match", "incompatible_units"}
                            ):
                                approved_options = approved_ai_matches.get(
                                    (
                                        _normalized_name(item),
                                        _normalized_name(translated_item),
                                    )
                                )
                                if approved_options is not None:
                                    (
                                        approved_price,
                                        approved_cost,
                                        approved_status,
                                    ) = _ingredient_cost(
                                        ingredient.amount,
                                        approved_options,
                                    )
                                    if approved_status == "matched":
                                        matched_price = approved_price
                                        cost = approved_cost
                                        cost_status = approved_status
                            rough_match = ""
                            rough_cost = ""
                            if (
                                cost_status != "matched"
                                and rough_ai_matches is not None
                            ):
                                rough_estimate = rough_ai_matches.get(
                                    (
                                        _normalized_name(item),
                                        _normalized_name(translated_item),
                                    )
                                )
                                if rough_estimate is not None:
                                    _, estimate_cost, rough_status = _ingredient_cost(
                                        ingredient.amount,
                                        rough_estimate.prices,
                                    )
                                    rough_match = (
                                        f"{rough_estimate.title} "
                                        f"[{rough_estimate.source_type}; "
                                        f"{rough_estimate.relation}; "
                                        f"confidence={rough_estimate.confidence:.2f}]"
                                    )
                                    if rough_status == "matched":
                                        rough_cost = estimate_cost
                            model_estimated_cost = ""
                            model_estimate_status = "not_needed"
                            if cost_status != "matched":
                                (
                                    model_estimated_cost,
                                    model_estimate_status,
                                ) = _estimate_model_cost(
                                    ingredient.amount,
                                    item,
                                    translated_item,
                                    price_model_path,
                                    price_model_estimator,
                                )
                            writer.writerow(
                                {
                                    "recipe_url": recipe.get("url", ""),
                                    "sitemap_lastmod": recipe.get("sitemap_lastmod", ""),
                                    "ingredient_index": index,
                                    "raw_ingredient": ingredient.raw_ingredient,
                                    "original_amount": ingredient.original_amount,
                                    "amount": ingredient.amount,
                                    "tokenized_item": item,
                                    "tokenized_item_translation": translated_item,
                                    "matched_price_category": (
                                        matched_price.title if matched_price else ""
                                    ),
                                    "matched_price_source": (
                                        matched_price.source_type
                                        if matched_price
                                        else ""
                                    ),
                                    "matched_price_date": (
                                        matched_price.date if matched_price else ""
                                    ),
                                    "cost_eur": cost,
                                    "cost_status": cost_status,
                                    "rough estimate match": rough_match,
                                    "rough cost": rough_cost,
                                    "model_estimated_cost_eur": model_estimated_cost,
                                    "model_estimate_status": model_estimate_status,
                                }
                            )
                            row_count += 1
        temporary_path.replace(dataset_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    if skipped_unusable_names:
        warnings.warn(
            f"Skipped {skipped_unusable_names:,} ingredient row(s) with no usable "
            "ingredient name.",
            stacklevel=2,
        )
    return row_count


def add_ingredient_pairs_to_metadata(
    metadata_files: Sequence[Path],
) -> int:
    updated_count = 0
    for metadata_path in metadata_files:
        temporary_path = metadata_path.with_name(f".{metadata_path.name}.tmp")
        try:
            with metadata_path.open(
                "r",
                newline="",
                encoding="utf-8",
            ) as source_file:
                reader = csv.DictReader(source_file)
                if reader.fieldnames is None:
                    raise ValueError(f"Missing CSV header in {metadata_path}.")
                fieldnames = list(reader.fieldnames)
                if INGREDIENT_PAIRS_FIELD not in fieldnames:
                    fieldnames.append(INGREDIENT_PAIRS_FIELD)
                with temporary_path.open(
                    "w",
                    newline="",
                    encoding="utf-8",
                ) as output_file:
                    writer = csv.DictWriter(output_file, fieldnames=fieldnames)
                    writer.writeheader()
                    for row_number, recipe in enumerate(reader, start=2):
                        if recipe.get("status") == "matched":
                            ingredients = _ingredient_strings(
                                recipe,
                                metadata_path,
                                row_number,
                            )
                            pairs = [
                                [ingredient.amount, ingredient.tokenized_item]
                                for ingredient in map(tokenize_ingredient, ingredients)
                                if _has_usable_ingredient_name(
                                    ingredient.tokenized_item
                                )
                            ]
                        else:
                            pairs = []
                        recipe[INGREDIENT_PAIRS_FIELD] = json.dumps(
                            pairs,
                            ensure_ascii=False,
                        )
                        writer.writerow(
                            {field: recipe.get(field, "") or "" for field in fieldnames}
                        )
                        updated_count += 1
            temporary_path.replace(metadata_path)
        finally:
            temporary_path.unlink(missing_ok=True)
    return updated_count


def process_ingredients(
    scrapped_dir: Path = SCRAPPED_DIR,
    translate: Callable[[str], str] | None = None,
    grocery_prices_path: Path = DEFAULT_GROCERY_PRICES,
    *,
    price_model_path: Path | None = None,
    price_model_estimator: PriceModelEstimator | None = None,
) -> tuple[int, int]:
    metadata_files = discover_metadata_files(scrapped_dir)
    dataset_path = scrapped_dir / "ingredients.csv"
    translate_item = (
        translate if translate is not None else IngredientTranslator().translate
    )
    grocery_prices = load_latest_grocery_prices(grocery_prices_path)
    approved_ai_matches = load_approved_ai_matches(
        scrapped_dir / "ai_ingredient_match_suggestions.csv",
        grocery_prices,
    )
    rough_ai_matches = load_rough_ai_matches(
        scrapped_dir / "ai_ingredient_match_suggestions.csv",
        grocery_prices,
    )
    ingredient_count = build_ingredients_dataset(
        metadata_files,
        dataset_path,
        translate_item,
        grocery_prices,
        approved_ai_matches,
        rough_ai_matches,
        price_model_path,
        price_model_estimator,
    )
    recipe_count = add_ingredient_pairs_to_metadata(metadata_files)
    return ingredient_count, recipe_count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build ingredients.csv, translate items, estimate EUR costs from "
            "grocery_prices_eur.csv, and update yearly metadata."
        )
    )
    parser.add_argument("--scrapped-dir", type=Path, default=SCRAPPED_DIR)
    parser.add_argument("--grocery-prices", type=Path, default=DEFAULT_GROCERY_PRICES)
    parser.add_argument(
        "--price-model",
        type=Path,
        default=DEFAULT_PRICE_MODEL,
        help="PyTorch price model used for separate estimates on unmatched items.",
    )
    parser.add_argument(
        "--no-price-model",
        action="store_true",
        help="Do not estimate costs for unmatched items.",
    )
    args = parser.parse_args(argv)
    ingredient_count, recipe_count = process_ingredients(
        args.scrapped_dir,
        grocery_prices_path=args.grocery_prices,
        price_model_path=None if args.no_price_model else args.price_model,
    )
    print(
        f"Wrote {ingredient_count:,} ingredient rows and updated "
        f"{recipe_count:,} recipe metadata rows in {args.scrapped_dir.resolve()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
