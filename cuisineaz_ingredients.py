from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Sequence

from cuisineaz_config import SCRAPPED_DIR
from cuisineaz_translation import IngredientTranslator

ROOT = Path(__file__).resolve().parent
DEFAULT_GROCERY_PRICES = ROOT.parent / "grocery_prices_eur.csv"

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
)
INGREDIENT_PAIRS_FIELD = "ingredient_pairs"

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


@dataclass(frozen=True)
class GroceryPriceIndex:
    category_prices: dict[str, tuple[GroceryPrice, ...]]
    product_prices: dict[str, tuple[GroceryPrice, ...]]
    product_titles_by_word: dict[str, frozenset[str]]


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
            title = row.get("title", "").strip()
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
        latest_prices.setdefault((normalized_title, source_type), []).append(
            GroceryPrice(
                title=sample.title,
                date=latest_date,
                unit_price=median_price,
                unit=sample.unit,
                source_type=source_type,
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
            )
        )
    return tuple(result)


def _match_grocery_price(
    tokenized_item: str,
    translated_item: str,
    prices: GroceryPriceIndex,
) -> tuple[GroceryPrice, ...] | None:
    query_names = {
        normalized
        for normalized in (
            _normalized_name(tokenized_item),
            _normalized_name(translated_item),
        )
        if normalized
    }
    if not query_names:
        return None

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
        query_words = query.split()
        word_titles = [
            prices.product_titles_by_word.get(word, frozenset())
            for word in query_words
        ]
        if not word_titles or any(not titles for titles in word_titles):
            continue
        candidate_titles = set.intersection(*(set(titles) for titles in word_titles))
        for title in candidate_titles:
            if _contains_product_term(query, title):
                product_matches.update(prices.product_prices[title])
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
) -> int:
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = dataset_path.with_name(f".{dataset_path.name}.tmp")
    row_count = 0
    translations: dict[str, str] = {}
    price_matches: dict[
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
                                }
                            )
                            row_count += 1
        temporary_path.replace(dataset_path)
    finally:
        temporary_path.unlink(missing_ok=True)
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
) -> tuple[int, int]:
    metadata_files = discover_metadata_files(scrapped_dir)
    dataset_path = scrapped_dir / "ingredients.csv"
    translate_item = (
        translate if translate is not None else IngredientTranslator().translate
    )
    grocery_prices = load_latest_grocery_prices(grocery_prices_path)
    ingredient_count = build_ingredients_dataset(
        metadata_files,
        dataset_path,
        translate_item,
        grocery_prices,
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
    args = parser.parse_args(argv)
    ingredient_count, recipe_count = process_ingredients(
        args.scrapped_dir,
        grocery_prices_path=args.grocery_prices,
    )
    print(
        f"Wrote {ingredient_count:,} ingredient rows and updated "
        f"{recipe_count:,} recipe metadata rows in {args.scrapped_dir.resolve()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
