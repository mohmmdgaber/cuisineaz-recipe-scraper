from __future__ import annotations

import csv
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from cuisineaz_recipe_costs import (
    IngredientCost,
    _dish_type,
    add_recipe_costs_to_metadata,
)


class CuisineAZRecipeCostTests(unittest.TestCase):
    @staticmethod
    def _model_estimator(
        _model_path: Path,
        name: str,
        _quantity: float,
        _unit: str,
    ) -> float:
        return {
            "potato": 1.0,
            "salt": 2.0,
            "cream": 3.0,
            "beef": 4.0,
        }[name]

    def test_classifies_ingredient_food_families(self) -> None:
        cases = (
            ("viande de boeuf", "beef", "meat dish"),
            ("saumon", "salmon", "fish/seafood dish"),
            ("pomme de terre", "potato", "vegetable dish"),
            ("pomme", "apple", "fruit dish"),
            ("beurre", "butter", "dairy/egg dish"),
            ("riz", "rice", "grain/legume dish"),
        )
        for tokenized_item, translation, expected in cases:
            with self.subTest(tokenized_item=tokenized_item):
                ingredient = IngredientCost(
                    ingredient_index=1,
                    tokenized_item=tokenized_item,
                    tokenized_item_translation=translation,
                    amount="100 g",
                    cost_eur=Decimal("1"),
                )
                self.assertEqual(_dish_type(ingredient), expected)

    def test_adds_ordered_ingredient_costs_and_partial_recipe_totals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=("url", "title"))
                writer.writeheader()
                writer.writerows(
                    [
                        {"url": "https://example.test/recipe-a", "title": "Recipe A"},
                        {"url": "https://example.test/recipe-b", "title": "Recipe B"},
                    ]
                )

            ingredients_path = scrapped_dir / "ingredients.csv"
            with ingredients_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "recipe_url",
                        "ingredient_index",
                        "tokenized_item",
                        "tokenized_item_translation",
                        "amount",
                        "cost_eur",
                        "cost_status",
                        "model_estimated_cost_eur",
                        "model_estimate_status",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "recipe_url": "https://example.test/recipe-a",
                            "ingredient_index": "2",
                            "tokenized_item": "salt",
                            "tokenized_item_translation": "salt",
                            "amount": "2 g",
                            "cost_eur": "0.010000",
                            "cost_status": "matched",
                        },
                        {
                            "recipe_url": "https://example.test/recipe-a",
                            "ingredient_index": "1",
                            "tokenized_item": "potato",
                            "tokenized_item_translation": "potato",
                            "amount": "100 g",
                            "cost_eur": "0.300000",
                            "cost_status": "matched",
                        },
                        {
                            "recipe_url": "https://example.test/recipe-a",
                            "ingredient_index": "3",
                            "tokenized_item": "cream",
                            "tokenized_item_translation": "cream",
                            "amount": "50 ml",
                            "cost_eur": "",
                            "cost_status": "no_price_match",
                            "model_estimated_cost_eur": "0.150000",
                            "model_estimate_status": "estimated",
                        },
                        {
                            "recipe_url": "https://example.test/recipe-a",
                            "ingredient_index": "4",
                            "tokenized_item": "viande de boeuf",
                            "tokenized_item_translation": "beef",
                            "amount": "300 g",
                            "cost_eur": "2.000000",
                            "cost_status": "matched",
                        },
                        {
                            "recipe_url": "https://example.test/recipe-a",
                            "ingredient_index": "5",
                            "tokenized_item": "pepper",
                            "tokenized_item_translation": "pepper",
                            "amount": "1 tsp",
                            "cost_eur": "",
                            "cost_status": "no_price_match",
                            "model_estimated_cost_eur": "",
                            "model_estimate_status": "unsupported_unit",
                        },
                    ]
                )

            self.assertEqual(
                add_recipe_costs_to_metadata(
                    scrapped_dir,
                    ingredients_path,
                    price_model_estimator=self._model_estimator,
                ),
                (1, 2),
            )
            self.assertEqual(
                add_recipe_costs_to_metadata(
                    scrapped_dir,
                    ingredients_path,
                    price_model_estimator=self._model_estimator,
                ),
                (1, 2),
            )

            with metadata_path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))

        recipe_a = rows[0]
        self.assertEqual(
            json.loads(recipe_a["ingredient_cost_tuples"]),
            [
                ["potato", "100 g", "0.300000"],
                ["salt", "2 g", "0.010000"],
                ["cream", "50 ml", None],
                ["viande de boeuf", "300 g", "2.000000"],
                ["pepper", "1 tsp", None],
            ],
        )
        self.assertEqual(
            json.loads(recipe_a["ingredient_cost_tuples_with_estimates"]),
            [
                ["potato", "100 g", "0.300000", "matched"],
                ["salt", "2 g", "0.010000", "matched"],
                ["cream", "50 ml", "0.150000", "model_estimated"],
                ["viande de boeuf", "300 g", "2.000000", "matched"],
                ["pepper", "1 tsp", None, "unpriced"],
            ],
        )
        self.assertEqual(
            json.loads(recipe_a["ingredient_cost_tuples_model_only"]),
            [
                ["potato", "100 g", "1.000000", "estimated"],
                ["salt", "2 g", "2.000000", "estimated"],
                ["cream", "50 ml", "3.000000", "estimated"],
                ["viande de boeuf", "300 g", "4.000000", "estimated"],
                ["pepper", "1 tsp", None, "unsupported_unit"],
            ],
        )
        self.assertEqual(recipe_a["ingredient_price_match_pct"], "60.00")
        self.assertEqual(recipe_a["main_ingredient_type"], "meat dish")
        self.assertEqual(
            json.loads(recipe_a["main_ingredient_tuple"]),
            ["viande de boeuf", "300 g", "2.000000"],
        )
        self.assertEqual(recipe_a["total_ingredient_cost_eur"], "2.310000")
        self.assertEqual(
            recipe_a["total_ingredient_cost_eur_with_estimates"],
            "2.460000",
        )
        self.assertEqual(
            recipe_a["total_ingredient_cost_eur_model_only"],
            "10.000000",
        )
        self.assertEqual(json.loads(rows[1]["ingredient_cost_tuples"]), [])
        self.assertEqual(
            json.loads(rows[1]["ingredient_cost_tuples_with_estimates"]),
            [],
        )
        self.assertEqual(rows[1]["ingredient_price_match_pct"], "")
        self.assertEqual(rows[1]["main_ingredient_type"], "unknown dish")
        self.assertEqual(json.loads(rows[1]["main_ingredient_tuple"]), [])
        self.assertEqual(rows[1]["total_ingredient_cost_eur"], "")
        self.assertEqual(rows[1]["total_ingredient_cost_eur_with_estimates"], "")
        self.assertEqual(
            json.loads(rows[1]["ingredient_cost_tuples_model_only"]),
            [],
        )
        self.assertEqual(rows[1]["total_ingredient_cost_eur_model_only"], "")
        self.assertEqual(
            len(
                [
                    field
                    for field in rows[0]
                    if field == "ingredient_cost_tuples"
                ]
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main()
