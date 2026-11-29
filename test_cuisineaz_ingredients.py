from __future__ import annotations

import csv
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from cuisineaz_config import FIELDS
from cuisineaz_translation import IngredientTranslator
from cuisineaz_ingredients import (
    _match_grocery_price,
    load_latest_grocery_prices,
    process_ingredients,
    tokenize_ingredient,
)


class CuisineAZIngredientTests(unittest.TestCase):
    def test_ingredient_translator_prefers_glossary_and_falls_back(self) -> None:
        translator = IngredientTranslator(
            lambda text: f"Argos:{text}",
        )

        self.assertEqual(translator.translate("vermicelle de riz"), "rice noodles")
        self.assertEqual(translator.translate("VERMICELLES DE RIZ"), "rice noodles")
        self.assertEqual(
            translator.translate("nid vermicelle de riz"),
            "rice vermicelli nest",
        )
        self.assertEqual(
            translator.translate("vermicelle de chocolat"),
            "chocolate sprinkles",
        )
        self.assertEqual(translator.translate("vermicelle"), "vermicelli")
        self.assertEqual(translator.translate("gingembre frais"), "Argos:gingembre frais")

    def test_normalizes_metric_amounts_and_preserves_unconverted_quantities(self) -> None:
        self.assertEqual(
            tokenize_ingredient("0,5 kg Sucre").amount,
            "500 g",
        )
        self.assertEqual(
            tokenize_ingredient("40 cl Eau").amount,
            "400 ml",
        )
        self.assertEqual(
            tokenize_ingredient("2 gousse(s) Vanille").tokenized_item,
            "vanille",
        )
        self.assertEqual(
            tokenize_ingredient("4 Etoile de Badiane").tokenized_item,
            "badiane",
        )
        self.assertEqual(
            tokenize_ingredient("24 Crevette(s)").amount,
            "24 pieces",
        )
        self.assertEqual(
            tokenize_ingredient("20 leaves of basil").amount,
            "20 pieces",
        )
        self.assertEqual(
            tokenize_ingredient("20 leaves of basil").tokenized_item,
            "basil",
        )
        count = tokenize_ingredient("1 Orange(s)")
        self.assertEqual(count.original_amount, "1")
        self.assertEqual(count.amount, "1 piece")
        self.assertEqual(count.tokenized_item, "orange")
        spoon = tokenize_ingredient("2 c. à soupe Amaretto")
        self.assertEqual(spoon.original_amount, "2 c. à soupe")
        self.assertEqual(spoon.amount, "30 ml")
        self.assertEqual(spoon.tokenized_item, "amaretto")
        self.assertEqual(
            tokenize_ingredient("1 teaspoon vanilla").amount,
            "5 ml",
        )
        self.assertEqual(
            tokenize_ingredient("2 cuillères à café de sucre").amount,
            "10 ml",
        )
        self.assertEqual(
            tokenize_ingredient("2 c. à soupe Eau").amount,
            "30 ml",
        )

    def test_builds_dataset_and_adds_pairs_to_french_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            english_path = scrapped_dir / "cuisineaz_recipe_metadata_english_2024.csv"
            recipe = {
                "url": "https://www.cuisineaz.com/recettes/test.aspx",
                "sitemap_lastmod": "2024-02-01",
                "ingredients": json.dumps(
                    [
                        "300 g Sucre",
                        "1 Orange(s)",
                        "2 c. à soupe Eau",
                        "150 g Oranges",
                    ],
                    ensure_ascii=False,
                ),
                "status": "matched",
            }
            grocery_prices_path = Path(directory) / "grocery_prices_eur.csv"
            with grocery_prices_path.open(
                "w",
                newline="",
                encoding="utf-8",
            ) as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "title",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "title": "Sugar",
                            "price": "2",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Oranges",
                            "price": "0.4",
                            "currency": "EUR",
                            "price_per": "UNIT",
                            "date": "2024-01-01",
                        },
                        {
                            "title": "Oranges",
                            "price": "0.5",
                            "currency": "EUR",
                            "price_per": "UNIT",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Oranges",
                            "price": "8",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Oranges",
                            "price": "0.7",
                            "currency": "EUR",
                            "price_per": "UNIT",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Water",
                            "price": "2",
                            "currency": "EUR",
                            "price_per": "LITER",
                            "date": "2025-01-01",
                        },
                    ]
                )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(recipe)
            english_path.write_text("unchanged", encoding="utf-8")

            ingredient_count, recipe_count = process_ingredients(
                scrapped_dir,
                translate=lambda item: {
                    "sucre": "sugar",
                    "orange": "orange",
                    "eau": "water",
                    "oranges": "orange",
                }[item],
                grocery_prices_path=grocery_prices_path,
            )

            self.assertEqual((ingredient_count, recipe_count), (4, 1))
            with (scrapped_dir / "ingredients.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                ingredients = list(csv.DictReader(file))
            self.assertEqual(
                [
                    (
                        row["amount"],
                        row["tokenized_item_translation"],
                        row["matched_price_category"],
                        row["matched_price_source"],
                        row["cost_eur"],
                        row["cost_status"],
                    )
                    for row in ingredients
                ],
                [
                    (
                        "300 g",
                        "sugar",
                        "Sugar",
                        "CATEGORY",
                        "0.600000",
                        "matched",
                    ),
                    (
                        "1 piece",
                        "orange",
                        "Oranges",
                        "CATEGORY",
                        "0.600000",
                        "matched",
                    ),
                    (
                        "30 ml",
                        "water",
                        "Water",
                        "CATEGORY",
                        "0.060000",
                        "matched",
                    ),
                    (
                        "150 g",
                        "orange",
                        "Oranges",
                        "CATEGORY",
                        "1.200000",
                        "matched",
                    ),
                ],
            )
            with metadata_path.open(newline="", encoding="utf-8") as file:
                metadata_row = next(csv.DictReader(file))
            self.assertEqual(
                json.loads(metadata_row["ingredient_pairs"]),
                [
                    ["300 g", "sucre"],
                    ["1 piece", "orange"],
                    ["30 ml", "eau"],
                    ["150 g", "oranges"],
                ],
            )
            self.assertEqual(english_path.read_text(encoding="utf-8"), "unchanged")

    def test_fuzzy_matching_accepts_preparation_words_but_avoids_partial_food_matches(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            price_path = Path(directory) / "grocery_prices_eur.csv"
            with price_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "title",
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "title": "Carrots",
                            "source_type": "CATEGORY",
                            "price": "2",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Peppers",
                            "source_type": "CATEGORY",
                            "price": "3",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Carrots Florette",
                            "source_type": "PRODUCT",
                            "price": "8",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2026-01-01",
                        },
                    ]
                )
            prices = load_latest_grocery_prices(price_path)

        matched = _match_grocery_price("", "grated carrot", prices)
        self.assertIsNotNone(matched)
        self.assertEqual(matched[0].title, "Carrots")
        self.assertEqual(matched[0].source_type, "CATEGORY")
        self.assertIsNone(_match_grocery_price("sel poivre", "salt pepper", prices))

    def test_matches_product_names_when_category_prices_are_missing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            price_path = Path(directory) / "grocery_prices_eur.csv"
            with price_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "title",
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "title": "Mascarpone Ambrosi",
                            "source_type": "PRODUCT",
                            "price": "18.44",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2024-04-22",
                        },
                        {
                            "title": "Mascarpone Paturages",
                            "source_type": "PRODUCT",
                            "price": "6.10",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-02-22",
                        },
                    ]
                )
            prices = load_latest_grocery_prices(price_path)

        matched = _match_grocery_price("mascarpone", "mascarpone", prices)
        self.assertIsNotNone(matched)
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0].source_type, "PRODUCT")
        self.assertEqual(matched[0].title, "Mascarpone Paturages")
        self.assertEqual(matched[0].unit_price, Decimal("6.10"))


if __name__ == "__main__":
    unittest.main()
