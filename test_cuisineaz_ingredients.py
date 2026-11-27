from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from cuisineaz_config import FIELDS
from cuisineaz_ingredients import process_ingredients, tokenize_ingredient


class CuisineAZIngredientTests(unittest.TestCase):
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
        count = tokenize_ingredient("1 Orange(s)")
        self.assertEqual(count.original_amount, "1")
        self.assertEqual(count.amount, "")
        self.assertEqual(count.tokenized_item, "orange")
        spoon = tokenize_ingredient("2 c. à soupe Amaretto")
        self.assertEqual(spoon.original_amount, "2 c. à soupe")
        self.assertEqual(spoon.amount, "")
        self.assertEqual(spoon.tokenized_item, "amaretto")

    def test_builds_dataset_and_adds_pairs_to_french_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            english_path = scrapped_dir / "cuisineaz_recipe_metadata_english_2024.csv"
            recipe = {
                "url": "https://www.cuisineaz.com/recettes/test.aspx",
                "sitemap_lastmod": "2024-02-01",
                "ingredients": json.dumps(
                    ["300 g Sucre", "1 Orange(s)"],
                    ensure_ascii=False,
                ),
                "status": "matched",
            }
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(recipe)
            english_path.write_text("unchanged", encoding="utf-8")

            ingredient_count, recipe_count = process_ingredients(scrapped_dir)

            self.assertEqual((ingredient_count, recipe_count), (2, 1))
            with (scrapped_dir / "ingredients.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                ingredients = list(csv.DictReader(file))
            self.assertEqual(
                [(row["amount"], row["tokenized_item"]) for row in ingredients],
                [("300 g", "sucre"), ("", "orange")],
            )
            with metadata_path.open(newline="", encoding="utf-8") as file:
                metadata_row = next(csv.DictReader(file))
            self.assertEqual(
                json.loads(metadata_row["ingredient_pairs"]),
                [["300 g", "sucre"], ["", "orange"]],
            )
            self.assertEqual(english_path.read_text(encoding="utf-8"), "unchanged")


if __name__ == "__main__":
    unittest.main()
