from __future__ import annotations

import csv
import io
import json
import math
import statistics
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from train_ingredient_price_model import (
    TrainingExample,
    _audit_unit_prices,
    _country_details_for_locations,
    _quantity_from_text,
    estimate_cost,
    normalize_name,
    prepare_training_data,
    preprocess_products,
    preprocess_row,
    train_model,
)


class IngredientPricePreprocessingTests(unittest.TestCase):
    def test_normalizes_french_ingredient_synonyms_and_package_noise(self) -> None:
        self.assertEqual(
            normalize_name("Blancs de poulet 2 x 250 g Bio"),
            "chicken breast organic",
        )
        self.assertEqual(
            normalize_name("Épinards hachés 395 g"),
            "spinach chopped",
        )
        self.assertEqual(normalize_name("Épinards surgelés"), "spinach frozen")
        self.assertEqual(normalize_name("Épinards frais"), "spinach fresh")
        self.assertEqual(normalize_name("Chicken breast"), "chicken breast")
        self.assertEqual(normalize_name("Œufs"), "egg")
        self.assertEqual(normalize_name("Bœuf"), "beef")

    def test_parses_weight_volume_and_piece_quantities(self) -> None:
        self.assertEqual(_quantity_from_text("3 x 195g"), (0.585, "kg"))
        self.assertEqual(_quantity_from_text("1 litre"), (1.0, "l"))
        self.assertEqual(_quantity_from_text("10 pcs"), (10.0, "piece"))
        self.assertIsNone(_quantity_from_text("570 ml / 341 g"))

    def test_preprocesses_a_product_to_recipe_units_and_skips_ambiguous_rows(self) -> None:
        example = preprocess_row(
            {
                "source_id": "egg-1",
                "product_code": "egg-code",
                "off_generic_name": "Oeufs",
                "off_quantity": "10 pcs",
                "off_categories_en": "Eggs and their products,Chicken eggs",
                "price": "1.94",
            }
        )
        self.assertIsNotNone(example)
        assert example is not None
        self.assertEqual(example.name, "egg")
        self.assertEqual(example.quantity, 10.0)
        self.assertEqual(example.unit, "piece")
        self.assertEqual(example.price_eur, 1.94)

        self.assertIsNone(
            preprocess_row(
                {
                    "canonical_title": "Ice cream",
                    "off_quantity": "570 ml / 341 g",
                    "price": "2.79",
                }
            )
        )
        self.assertIsNone(
            preprocess_row(
                {
                    "canonical_title": "Unknown item",
                    "price": "3.00",
                }
            )
        )

    def test_writes_preprocessed_training_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "products.csv"
            with input_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "source_id",
                        "product_code",
                        "canonical_title",
                        "off_quantity",
                        "price",
                        "off_categories_en",
                    ),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "source_id": "chicken-1",
                        "product_code": "chicken-code",
                        "canonical_title": "Blanc de poulet",
                        "off_quantity": "500 g",
                        "price": "5.00",
                        "off_categories_en": "Meats,Chicken",
                    }
                )
            output_path = root / "training.csv"

            examples = preprocess_products(input_path, output_path)

            self.assertEqual(len(examples), 1)
            with output_path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["name"], "chicken breast")
            self.assertEqual(rows[0]["quantity"], "0.5")
            self.assertEqual(rows[0]["unit"], "kg")
            self.assertEqual(rows[0]["price_eur"], "5")
            self.assertEqual(rows[0]["unit_price_eur"], "10")

    def test_scopes_training_and_excludes_flagged_unit_price_outliers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "products.csv"
            fieldnames = (
                "source_id",
                "product_code",
                "off_generic_name",
                "package_amount",
                "package_unit",
                "price",
                "date",
                "location_osm_id",
                "location_osm_type",
                "off_categories_tags",
            )
            rows = [
                {
                    "source_id": str(index),
                    "product_code": f"carrot-{index}",
                    "off_generic_name": "Carrot",
                    "package_amount": "1",
                    "package_unit": "kg",
                    "price": str(price),
                    "date": "2026-03-01",
                    "location_osm_id": "1",
                    "location_osm_type": "NODE",
                    "off_categories_tags": "en:plant-based-foods-and-beverages",
                }
                for index, price in enumerate((1.0, 1.0, 1.1, 1.1, 50.0))
            ]
            rows.extend(
                [
                    {
                        **rows[0],
                        "source_id": "old",
                        "product_code": "old",
                        "date": "2024-03-01",
                    },
                    {
                        **rows[0],
                        "source_id": "other-country",
                        "product_code": "other-country",
                        "location_osm_id": "2",
                    },
                    {
                        **rows[0],
                        "source_id": "non-food",
                        "product_code": "non-food",
                        "off_generic_name": "Face serum",
                        "off_categories_tags": "en:health-beauty,en:personal-care",
                    },
                ]
            )
            with input_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)

            training_path = root / "training.csv"
            audit_path = root / "audit.csv"
            country_cache_path = root / "countries.json"
            with patch(
                "train_ingredient_price_model._country_details_for_locations",
                return_value={
                    "N1": {"country": "France", "country_code": "fr"},
                    "N2": {"country": "Spain", "country_code": "es"},
                },
            ):
                examples, counts = prepare_training_data(
                    input_path,
                    training_path,
                    start_date=date(2025, 12, 5),
                    end_date=date(2026, 12, 5),
                    country="France",
                    country_cache_path=country_cache_path,
                    audit_path=audit_path,
                )

            with training_path.open(newline="", encoding="utf-8") as file:
                training_rows = list(csv.DictReader(file))
            with audit_path.open(newline="", encoding="utf-8") as file:
                audit_rows = list(csv.DictReader(file))

        self.assertEqual(len(examples), 4)
        self.assertEqual(counts["food_excluded"], 1)
        self.assertEqual(counts["date_excluded"], 1)
        self.assertEqual(counts["country_excluded"], 1)
        self.assertEqual(counts["outlier_excluded"], 1)
        self.assertEqual(len(training_rows), 4)
        self.assertEqual(len(audit_rows), 5)
        outliers = [row for row in audit_rows if row["audit_status"] == "outlier"]
        self.assertEqual(len(outliers), 1)
        self.assertEqual(outliers[0]["source_id"], "4")
        self.assertEqual(outliers[0]["excluded_from_training"], "true")

    def test_resolves_osm_location_country_and_caches_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "countries.json"
            response = io.BytesIO(
                json.dumps(
                    [
                        {
                            "osm_type": "node",
                            "osm_id": 123,
                            "address": {
                                "country": "France",
                                "country_code": "fr",
                            },
                        }
                    ]
                ).encode()
            )
            with patch(
                "train_ingredient_price_model.urlopen",
                return_value=response,
            ) as urlopen_mock:
                details = _country_details_for_locations(
                    {("NODE", "123")},
                    cache_path,
                )
                cached_details = _country_details_for_locations(
                    {("NODE", "123")},
                    cache_path,
                )

        self.assertEqual(details["N123"]["country"], "France")
        self.assertEqual(details["N123"]["country_code"], "fr")
        self.assertEqual(cached_details, details)
        urlopen_mock.assert_called_once()

    def test_uses_food_category_to_audit_rare_ingredient_names(self) -> None:
        examples = [
            TrainingExample(
                source_id=str(index),
                product_code=f"code-{index}",
                name=f"carrot variety {index}",
                categories="vegetables | carrots",
                quantity=1.0,
                unit="kg",
                price_eur=price,
                quantity_source="test",
            )
            for index, price in enumerate((1.0, 1.1, 1.0, 1.1, 1.05, 50.0))
        ]
        with tempfile.TemporaryDirectory() as directory:
            audit_path = Path(directory) / "audit.csv"
            retained, excluded_count = _audit_unit_prices(examples, audit_path)
            with audit_path.open(newline="", encoding="utf-8") as file:
                audit_rows = list(csv.DictReader(file))

        self.assertEqual(len(retained), 5)
        self.assertEqual(excluded_count, 1)
        outlier = next(row for row in audit_rows if row["audit_status"] == "outlier")
        self.assertEqual(outlier["comparison_group"], "category:carrots")

    def test_trains_saves_and_queries_a_model(self) -> None:
        examples = [
            TrainingExample(
                source_id=str(index),
                product_code=f"code-{index}",
                name="chicken breast" if index % 2 else "carrot",
                categories="meat chicken" if index % 2 else "vegetables",
                quantity=0.1 + (index % 4) * 0.1,
                unit="kg",
                price_eur=1.0 + index * 0.2,
                quantity_source="test",
            )
            for index in range(24)
        ]
        with tempfile.TemporaryDirectory() as directory:
            model_path = Path(directory) / "model.pt"
            metrics = train_model(
                examples,
                model_path,
                epochs=1,
                batch_size=8,
            )
            estimate_200g = estimate_cost(
                model_path,
                "blanc de poulet",
                200,
                "g",
            )
            estimate_500g = estimate_cost(
                model_path,
                "chicken breast",
                0.5,
                "kg",
            )
            estimate_by_category = estimate_cost(
                model_path,
                "celeriac",
                1,
                "kg",
                "vegetables",
            )
            estimate_novel = estimate_cost(
                model_path,
                "unlisted ingredient",
                0.1,
                "kg",
            )
            expected_chicken_rate = statistics.median(
                example.unit_price_eur
                for example in examples
                if example.name == "chicken breast"
            )
            expected_vegetable_rate = statistics.median(
                example.unit_price_eur
                for example in examples
                if example.name == "carrot"
            )

        self.assertGreater(metrics["validation_mae_eur"], 0)
        self.assertGreater(metrics["validation_neural_mae_eur"], 0)
        self.assertGreater(metrics["validation_median_lookup_coverage"], 0)
        self.assertGreater(estimate_200g, 0)
        self.assertTrue(math.isclose(estimate_200g, expected_chicken_rate * 0.2))
        self.assertTrue(math.isclose(estimate_by_category, expected_vegetable_rate))
        self.assertGreater(estimate_novel, 0)
        self.assertTrue(math.isclose(estimate_500g, estimate_200g * 2.5))


if __name__ == "__main__":
    unittest.main()
