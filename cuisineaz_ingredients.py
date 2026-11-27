from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from cuisineaz_config import SCRAPPED_DIR


INGREDIENT_FIELDS = (
    "recipe_url",
    "sitemap_lastmod",
    "ingredient_index",
    "raw_ingredient",
    "original_amount",
    "amount",
    "tokenized_item",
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
_NONMETRIC_UNIT_PATTERN = re.compile(
    r"^\s*(?P<unit>"
    r"c\.?\s*à\s*(?:soupe|café)"
    r"|cuill(?:e|è)res?\s+à\s+(?:soupe|café)"
    r"|gousses?(?:\(s\))?"
    r"|cubes?(?:\(s\))?"
    r"|bâtons?(?:\(s\))?"
    r"|[eé]toiles?(?:\(s\))?"
    r"|clous?(?:\(s\))?"
    r"|pincées?(?:\(s\))?"
    r"|branches?(?:\(s\))?"
    r"|feuilles?(?:\(s\))?"
    r"|tranches?(?:\(s\))?"
    r"|sachets?(?:\(s\))?"
    r"|boîtes?(?:\(s\))?"
    r"|brins?(?:\(s\))?"
    r"|poignées?(?:\(s\))?"
    r"|verres?(?:\(s\))?"
    r"|bâtonnets?(?:\(s\))?"
    r")(?=\s|$|[.,;])\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_LEADING_ARTICLES = re.compile(r"^(?:de\s+|d['’]\s*|du\s+|des\s+|la\s+|le\s+|les\s+|l['’]\s*)", re.I)


@dataclass(frozen=True)
class ParsedIngredient:
    raw_ingredient: str
    original_amount: str
    amount: str
    tokenized_item: str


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
            nonmetric_match = _NONMETRIC_UNIT_PATTERN.match(rest)
            if nonmetric_match:
                original_amount = f"{number} {nonmetric_match.group('unit').strip()}"
                item_text = nonmetric_match.group("rest")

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
) -> int:
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = dataset_path.with_name(f".{dataset_path.name}.tmp")
    row_count = 0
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
                            writer.writerow(
                                {
                                    "recipe_url": recipe.get("url", ""),
                                    "sitemap_lastmod": recipe.get("sitemap_lastmod", ""),
                                    "ingredient_index": index,
                                    "raw_ingredient": ingredient.raw_ingredient,
                                    "original_amount": ingredient.original_amount,
                                    "amount": ingredient.amount,
                                    "tokenized_item": ingredient.tokenized_item,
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


def process_ingredients(scrapped_dir: Path = SCRAPPED_DIR) -> tuple[int, int]:
    metadata_files = discover_metadata_files(scrapped_dir)
    dataset_path = scrapped_dir / "ingredients.csv"
    ingredient_count = build_ingredients_dataset(metadata_files, dataset_path)
    recipe_count = add_ingredient_pairs_to_metadata(metadata_files)
    return ingredient_count, recipe_count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build ingredients.csv from yearly French recipe metadata and add "
            "normalized ingredient pairs to those metadata files."
        )
    )
    parser.add_argument("--scrapped-dir", type=Path, default=SCRAPPED_DIR)
    args = parser.parse_args(argv)
    ingredient_count, recipe_count = process_ingredients(args.scrapped_dir)
    print(
        f"Wrote {ingredient_count:,} ingredient rows and updated "
        f"{recipe_count:,} recipe metadata rows in {args.scrapped_dir.resolve()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
