from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Sequence

from cuisineaz_config import SCRAPPED_DIR

DEFAULT_INGREDIENTS_PATH = SCRAPPED_DIR / "ingredients.csv"
METADATA_PATTERN = re.compile(r"^cuisineaz_recipe_metadata_\d{4}\.csv$")
OUTPUT_FIELDS = (
    "ingredient_cost_tuples",
    "ingredient_price_match_pct",
    "main_ingredient_type",
    "main_ingredient_tuple",
    "total_ingredient_cost_eur",
)
_FOOD_FAMILIES = (
    (
        "meat dish",
        {
            "beef", "boeuf", "veal", "veau", "pork", "porc", "lamb", "agneau",
            "mutton", "mouton", "chicken", "poulet", "turkey", "dinde",
            "duck", "canard", "goose", "oie", "rabbit", "lapin", "meat",
            "viande", "ham", "jambon", "bacon", "lard", "sausage", "saucisse",
            "charcuterie", "steak", "bœuf",
        },
    ),
    (
        "fish/seafood dish",
        {
            "fish", "poisson", "salmon", "saumon", "tuna", "thon", "cod",
            "cabillaud", "shrimp", "crevette", "prawn", "crab", "crabe",
            "lobster", "homard", "mussel", "moule", "oyster", "huitre",
            "scallop", "coquille", "seafood",
        },
    ),
    (
        "vegetable dish",
        {
            "vegetable", "legume", "carrot", "carotte", "onion", "oignon",
            "garlic", "ail", "potato", "tomato", "tomate", "courgette",
            "zucchini", "aubergine", "eggplant", "spinach", "epinard",
            "cabbage", "chou", "broccoli", "brocoli", "cauliflower",
            "chou-fleur", "leek", "poireau", "celery", "celeri", "cucumber",
            "concombre", "lettuce", "salade", "mushroom", "champignon",
            "asparagus", "asperge", "pepper", "poivron", "beet", "betterave",
            "squash", "courge", "pumpkin", "potiron", "herb", "herbe",
        },
    ),
    (
        "fruit dish",
        {
            "fruit", "apple", "pomme", "pear", "poire", "orange", "lemon",
            "citron", "lime", "kiwi", "mango", "mangue", "banana", "banane",
            "strawberry", "fraise", "raspberry", "framboise", "grape", "raisin",
            "pineapple", "ananas", "peach", "peche", "apricot", "abricot",
            "plum", "prune", "cherry", "cerise", "melon",
        },
    ),
    (
        "dairy/egg dish",
        {
            "milk", "lait", "cheese", "fromage", "cream", "creme", "butter",
            "beurre", "yogurt", "yaourt", "egg", "oeuf", "mascarpone",
            "mozzarella", "ricotta", "yaourts",
        },
    ),
    (
        "grain/legume dish",
        {
            "rice", "riz", "pasta", "pate", "noodle", "vermicelle", "flour",
            "farine", "bread", "pain", "wheat", "ble", "oat", "avoine",
            "bean", "haricot", "lentil", "lentille", "chickpea", "pois",
            "quinoa", "couscous", "semoule", "soy", "soja",
        },
    ),
)


@dataclass(frozen=True)
class IngredientCost:
    ingredient_index: int
    tokenized_item: str
    tokenized_item_translation: str
    amount: str
    cost_eur: Decimal | None


def _read_ingredient_costs(
    ingredients_path: Path,
) -> dict[str, list[IngredientCost]]:
    if not ingredients_path.is_file():
        raise FileNotFoundError(f"Ingredient dataset not found: {ingredients_path}")

    recipes: dict[str, list[IngredientCost]] = {}
    with ingredients_path.open("r", newline="", encoding="utf-8") as file:
        for row_number, row in enumerate(csv.DictReader(file), start=2):
            recipe_url = (row.get("recipe_url") or "").strip()
            if not recipe_url:
                raise ValueError(
                    f"Missing recipe_url in {ingredients_path}, row {row_number}."
                )
            try:
                ingredient_index = int(row.get("ingredient_index", ""))
            except ValueError as error:
                raise ValueError(
                    f"Invalid ingredient_index in {ingredients_path}, "
                    f"row {row_number}."
                ) from error

            cost_eur = None
            if row.get("cost_status") == "matched":
                try:
                    cost_eur = Decimal(row.get("cost_eur", ""))
                except InvalidOperation as error:
                    raise ValueError(
                        f"Invalid matched cost in {ingredients_path}, "
                        f"row {row_number}."
                    ) from error
                if not cost_eur.is_finite() or cost_eur < 0:
                    raise ValueError(
                        f"Invalid matched cost in {ingredients_path}, "
                        f"row {row_number}."
                    )

            recipes.setdefault(recipe_url, []).append(
                IngredientCost(
                    ingredient_index=ingredient_index,
                    tokenized_item=row.get("tokenized_item", ""),
                    tokenized_item_translation=row.get(
                        "tokenized_item_translation",
                        "",
                    ),
                    amount=row.get("amount", ""),
                    cost_eur=cost_eur,
                )
            )
    return recipes


def _recipe_cost_columns(
    ingredients: list[IngredientCost] | None,
) -> dict[str, str]:
    if not ingredients:
        return {
            "ingredient_cost_tuples": "[]",
            "ingredient_price_match_pct": "",
            "main_ingredient_type": "unknown dish",
            "main_ingredient_tuple": "[]",
            "total_ingredient_cost_eur": "",
        }

    ordered_ingredients = sorted(
        ingredients,
        key=lambda ingredient: ingredient.ingredient_index,
    )
    matched_ingredients = [
        ingredient
        for ingredient in ordered_ingredients
        if ingredient.cost_eur is not None
    ]
    ingredient_tuples = [
        [
            ingredient.tokenized_item,
            ingredient.amount,
            (
                format(ingredient.cost_eur, "f")
                if ingredient.cost_eur is not None
                else None
            ),
        ]
        for ingredient in ordered_ingredients
    ]
    matched_percentage = (
        Decimal(len(matched_ingredients))
        * Decimal("100")
        / Decimal(len(ordered_ingredients))
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_cost = sum(
        (ingredient.cost_eur for ingredient in matched_ingredients),
        start=Decimal("0"),
    ).quantize(Decimal("0.000001"))
    main_ingredient = max(
        matched_ingredients,
        key=lambda ingredient: ingredient.cost_eur or Decimal("0"),
        default=None,
    )
    main_ingredient_type = (
        _dish_type(main_ingredient)
        if main_ingredient is not None
        else "unknown dish"
    )
    main_ingredient_tuple = (
        [
            main_ingredient.tokenized_item,
            main_ingredient.amount,
            format(main_ingredient.cost_eur, "f"),
        ]
        if main_ingredient is not None and main_ingredient.cost_eur is not None
        else []
    )
    return {
        "ingredient_cost_tuples": json.dumps(
            ingredient_tuples,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "ingredient_price_match_pct": format(matched_percentage, "f"),
        "main_ingredient_type": main_ingredient_type,
        "main_ingredient_tuple": json.dumps(
            main_ingredient_tuple,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "total_ingredient_cost_eur": format(total_cost, "f"),
    }


def _dish_type(ingredient: IngredientCost) -> str:
    normalized_text = " ".join(
        unicodedata.normalize("NFKD", text)
        .encode("ascii", "ignore")
        .decode("ascii")
        .casefold()
        for text in (
            ingredient.tokenized_item,
            ingredient.tokenized_item_translation,
        )
    )
    if re.search(r"\bfruits? de mer\b|\bseafood\b", normalized_text):
        return "fish/seafood dish"
    if re.search(r"\bpommes? de terre\b|\bpotatoes?\b", normalized_text):
        return "vegetable dish"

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

    words = {
        singular(word)
        for word in re.findall(r"[a-z0-9]+", normalized_text)
    }
    for dish_type, family_words in _FOOD_FAMILIES:
        if words.intersection(family_words):
            return dish_type
    return "other dish"


def add_recipe_costs_to_metadata(
    scrapped_dir: Path = SCRAPPED_DIR,
    ingredients_path: Path | None = None,
) -> tuple[int, int]:
    """Add ingredient costs and price coverage to each yearly French metadata CSV."""
    ingredients_path = ingredients_path or scrapped_dir / "ingredients.csv"
    recipe_ingredients = _read_ingredient_costs(ingredients_path)
    metadata_files = sorted(
        path
        for path in scrapped_dir.iterdir()
        if path.is_file() and METADATA_PATTERN.fullmatch(path.name)
    )
    if not metadata_files:
        raise FileNotFoundError(
            f"No yearly French recipe metadata CSVs found in {scrapped_dir}."
        )

    updated_rows = 0
    for metadata_path in metadata_files:
        temporary_path = metadata_path.with_name(f".{metadata_path.name}.tmp")
        try:
            with (
                metadata_path.open("r", newline="", encoding="utf-8") as input_file,
                temporary_path.open(
                    "w",
                    newline="",
                    encoding="utf-8",
                ) as output_file,
            ):
                reader = csv.DictReader(input_file)
                if not reader.fieldnames or "url" not in reader.fieldnames:
                    raise ValueError(
                        f"Missing url column in recipe metadata file {metadata_path}."
                    )
                fieldnames = list(reader.fieldnames)
                fieldnames.extend(
                    field for field in OUTPUT_FIELDS if field not in fieldnames
                )
                writer = csv.DictWriter(output_file, fieldnames=fieldnames)
                writer.writeheader()
                for row in reader:
                    recipe_url = (row.get("url") or "").strip()
                    row.update(
                        _recipe_cost_columns(recipe_ingredients.get(recipe_url))
                    )
                    writer.writerow(row)
                    updated_rows += 1
            temporary_path.replace(metadata_path)
        finally:
            temporary_path.unlink(missing_ok=True)

    return len(metadata_files), updated_rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Add ingredient prices, match percentages, and known cost subtotals "
            "to yearly recipe metadata CSVs."
        )
    )
    parser.add_argument("--scrapped-dir", type=Path, default=SCRAPPED_DIR)
    parser.add_argument("--ingredients", type=Path)
    args = parser.parse_args(argv)
    files_updated, rows_updated = add_recipe_costs_to_metadata(
        args.scrapped_dir,
        args.ingredients,
    )
    print(
        f"Updated {rows_updated:,} recipe rows across "
        f"{files_updated} yearly metadata files."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
