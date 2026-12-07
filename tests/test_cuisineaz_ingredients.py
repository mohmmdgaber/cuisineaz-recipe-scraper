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
    _has_usable_ingredient_name,
    _match_grocery_price,
    _price_candidate_id,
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

    def test_detects_ingredient_names_without_usable_words(self) -> None:
        for name in ("de", "avec", "250", "2,5", "x", "!!!"):
            with self.subTest(name=name):
                self.assertFalse(_has_usable_ingredient_name(name))
        self.assertTrue(_has_usable_ingredient_name("gingembre frais"))
        self.assertTrue(_has_usable_ingredient_name("œufs"))
        self.assertTrue(_has_usable_ingredient_name("2,5 kg de sucre"))

    def test_price_model_estimates_unmatched_items_without_marking_them_matched(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(
                    {
                        "url": "https://www.cuisineaz.com/recettes/test-model.aspx",
                        "sitemap_lastmod": "2024-02-01",
                        "ingredients": json.dumps(
                            [
                                "250 g Cumin",
                                "100 g !!!",
                                "2 poignées de Coriandre",
                                "1 Orange",
                            ],
                            ensure_ascii=False,
                        ),
                        "status": "matched",
                    }
                )
            grocery_prices_path = Path(directory) / "grocery_prices_eur.csv"
            with grocery_prices_path.open(
                "w",
                newline="",
                encoding="utf-8",
            ) as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("title", "price", "currency", "price_per", "date"),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "title": "Orange",
                        "price": "0.5",
                        "currency": "EUR",
                        "price_per": "UNIT",
                        "date": "2025-01-01",
                    }
                )

            model_calls: list[tuple[str, float, str]] = []

            def estimate_price(
                _model_path: Path,
                name: str,
                quantity: float,
                unit: str,
            ) -> float:
                model_calls.append((name, quantity, unit))
                if not any(character.isalnum() for character in name):
                    raise ValueError(
                        "Ingredient name must contain at least one usable word."
                    )
                return 0.42

            with self.assertWarnsRegex(UserWarning, "Skipped 1 ingredient row"):
                process_ingredients(
                    scrapped_dir,
                    translate=lambda item: item,
                    grocery_prices_path=grocery_prices_path,
                    price_model_path=Path(directory) / "price-model.pt",
                    price_model_estimator=estimate_price,
                )

            with (scrapped_dir / "ingredients.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                ingredients = list(csv.DictReader(file))

            self.assertEqual(model_calls, [("cumin", 250.0, "g")])
            self.assertEqual(len(ingredients), 3)
            self.assertEqual(ingredients[0]["cost_status"], "no_price_match")
            self.assertEqual(ingredients[0]["cost_eur"], "")
            self.assertEqual(ingredients[0]["model_estimated_cost_eur"], "0.420000")
            self.assertEqual(ingredients[0]["model_estimate_status"], "estimated")
            self.assertEqual(ingredients[1]["model_estimate_status"], "unsupported_unit")
            self.assertEqual(ingredients[1]["model_estimated_cost_eur"], "")
            self.assertEqual(ingredients[2]["cost_status"], "matched")
            self.assertEqual(ingredients[2]["model_estimate_status"], "not_needed")
            with metadata_path.open(newline="", encoding="utf-8") as file:
                metadata = next(csv.DictReader(file))
            self.assertNotIn(
                ["100 g", "!!!"],
                json.loads(metadata["ingredient_pairs"]),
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
                        "100 g Beurre",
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
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                        "off_categories_tags",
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
                        {
                            "title": "Butters",
                            "price": "0.5",
                            "currency": "EUR",
                            "price_per": "UNIT",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Butter",
                            "source_type": "PRODUCT",
                            "price": "4.2",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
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
                    "beurre": "butter",
                }[item],
                grocery_prices_path=grocery_prices_path,
            )

            self.assertEqual((ingredient_count, recipe_count), (5, 1))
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
                    (
                        "100 g",
                        "butter",
                        "Butter",
                        "PRODUCT",
                        "0.420000",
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
                    ["100 g", "beurre"],
                ],
            )
            self.assertEqual(english_path.read_text(encoding="utf-8"), "unchanged")

    def test_only_approved_ai_matches_are_used_and_units_must_be_compatible(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(
                    {
                        "url": "https://www.cuisineaz.com/recettes/test-ai.aspx",
                        "sitemap_lastmod": "2024-02-01",
                        "ingredients": json.dumps(
                            ["50 g Zaatar", "20 g Sumac"],
                            ensure_ascii=False,
                        ),
                        "status": "matched",
                    }
                )

            prices_path = scrapped_dir / "grocery_prices_eur.csv"
            with prices_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("title", "price", "currency", "price_per", "date"),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "title": "Spices",
                        "price": "5",
                        "currency": "EUR",
                        "price_per": "KILOGRAM",
                        "date": "2025-01-01",
                    }
                )

            review_path = scrapped_dir / "ai_ingredient_match_suggestions.csv"
            with review_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "tokenized_item",
                        "tokenized_item_translation",
                        "candidate_id",
                        "relation",
                        "decision",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "tokenized_item": "zaatar",
                            "tokenized_item_translation": "zaatar",
                            "candidate_id": _price_candidate_id(
                                "spice",
                                "CATEGORY",
                            ),
                            "relation": "equivalent",
                            "decision": "approved",
                        },
                        {
                            "tokenized_item": "sumac",
                            "tokenized_item_translation": "sumac",
                            "candidate_id": _price_candidate_id(
                                "spice",
                                "CATEGORY",
                            ),
                            "relation": "equivalent",
                            "decision": "review",
                        },
                    ]
                )

            count, _ = process_ingredients(
                scrapped_dir,
                translate=lambda item: item,
                grocery_prices_path=prices_path,
            )
            self.assertEqual(count, 2)
            with (scrapped_dir / "ingredients.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                ingredients = list(csv.DictReader(file))
            self.assertEqual(
                [(row["cost_status"], row["cost_eur"]) for row in ingredients],
                [("matched", "0.250000"), ("no_price_match", "")],
            )

    def test_classified_shortlist_adds_rough_estimates_without_changing_matches(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(
                    {
                        "url": "https://www.cuisineaz.com/recettes/test-rough.aspx",
                        "sitemap_lastmod": "2024-02-01",
                        "ingredients": json.dumps(
                            [
                                "50 g Unknown spice",
                                "2 pièces Unknown spice",
                                "20 g Distant spice",
                            ]
                        ),
                        "status": "matched",
                    }
                )

            prices_path = scrapped_dir / "grocery_prices_eur.csv"
            with prices_path.open("w", newline="", encoding="utf-8") as file:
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
                writer.writerow(
                    {
                        "title": "Spice",
                        "source_type": "CATEGORY",
                        "price": "10",
                        "currency": "EUR",
                        "price_per": "KILOGRAM",
                        "date": "2025-01-01",
                    }
                )
            candidate_id = _price_candidate_id("spice", "CATEGORY")
            shortlist = json.dumps(
                [
                    {
                        "candidate_id": candidate_id,
                        "title": "Spice",
                        "source_type": "CATEGORY",
                        "units": ["kg"],
                        "categories": ["seasonings"],
                    }
                ]
            )
            suggestions_path = scrapped_dir / "ai_ingredient_match_suggestions.csv"
            with suggestions_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "tokenized_item",
                        "tokenized_item_translation",
                        "candidate_id",
                        "candidate_shortlist",
                        "relation",
                        "confidence",
                        "classification_status",
                        "decision",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "tokenized_item": "unknown spice",
                            "tokenized_item_translation": "unknown spice",
                            "candidate_id": candidate_id,
                            "candidate_shortlist": shortlist,
                            "relation": "contains",
                            "confidence": "0.90",
                            "classification_status": "classified",
                            "decision": "review",
                        },
                        {
                            "tokenized_item": "distant spice",
                            "tokenized_item_translation": "distant spice",
                            "candidate_id": candidate_id,
                            "candidate_shortlist": shortlist,
                            "relation": "unrelated",
                            "confidence": "0.90",
                            "classification_status": "classified",
                            "decision": "review",
                        },
                    ]
                )

            count, _ = process_ingredients(
                scrapped_dir,
                translate=lambda item: item,
                grocery_prices_path=prices_path,
            )

            self.assertEqual(count, 3)
            with (scrapped_dir / "ingredients.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                ingredients = list(csv.DictReader(file))
            self.assertEqual(
                [row["rough estimate match"] for row in ingredients],
                [
                    "Spice [CATEGORY; contains; confidence=0.90]",
                    "Spice [CATEGORY; contains; confidence=0.90]",
                    "",
                ],
            )
            self.assertEqual(
                [row["rough cost"] for row in ingredients],
                ["0.500000", "", ""],
            )
            self.assertEqual(
                [row["cost_status"] for row in ingredients],
                ["no_price_match", "no_price_match", "no_price_match"],
            )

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
                        "canonical_title",
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                        "off_categories_tags",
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
                        "canonical_title",
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                        "off_categories_tags",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "title": "Mascarpone Ambrosi",
                            "canonical_title": "Mascarpone",
                            "source_type": "PRODUCT",
                            "price": "18.44",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2024-04-22",
                            "off_categories_tags": "en:cheeses,en:mascarpone",
                        },
                        {
                            "title": "Mascarpone Paturages",
                            "canonical_title": "Mascarpone",
                            "source_type": "PRODUCT",
                            "price": "6.10",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-02-22",
                            "off_categories_tags": "en:cheeses,en:mascarpone",
                        },
                        {
                            "title": "Ravioli Bœuf Mascarpone 400g",
                            "canonical_title": "Ravioli Bœuf Mascarpone",
                            "source_type": "PRODUCT",
                            "price": "15",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2026-02-22",
                            "off_categories_tags": "en:prepared-meals,en:ravioli",
                        },
                        {
                            "title": "Gorgonzola e Mascarpone",
                            "canonical_title": "Gorgonzola e Mascarpone",
                            "source_type": "PRODUCT",
                            "price": "20.15",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2026-02-22",
                            "off_categories_tags": (
                                "en:cheeses,en:gorgonzolas,en:mascarpone"
                            ),
                        },
                        {
                            "title": "Sugar free soda",
                            "canonical_title": "Sugar free soda",
                            "source_type": "PRODUCT",
                            "price": "3",
                            "currency": "EUR",
                            "price_per": "LITER",
                            "date": "2026-02-22",
                            "off_categories_tags": "en:beverages,en:sodas",
                        },
                        {
                            "title": "White chocolate",
                            "canonical_title": "White chocolate",
                            "source_type": "PRODUCT",
                            "price": "12",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2026-02-22",
                            "off_categories_tags": "en:chocolates",
                        },
                    ]
                )
            prices = load_latest_grocery_prices(price_path)

        matched = _match_grocery_price("mascarpone", "mascarpone", prices)
        self.assertIsNotNone(matched)
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0].source_type, "PRODUCT")
        self.assertEqual(matched[0].title, "Mascarpone")
        self.assertEqual(matched[0].unit_price, Decimal("6.10"))
        self.assertIsNone(_match_grocery_price("sucre", "sugar", prices))
        self.assertIsNone(_match_grocery_price("gorgonzola", "gorgonzola", prices))
        white_chocolate = _match_grocery_price("chocolat blanc", "white chocolate", prices)
        self.assertIsNotNone(white_chocolate)
        self.assertEqual(white_chocolate[0].title, "White chocolate")

    def test_explicit_aliases_match_equivalent_ingredient_names(self) -> None:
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
                            "title": "Almonds",
                            "source_type": "CATEGORY",
                            "price": "8",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Garlics",
                            "source_type": "CATEGORY",
                            "price": "4",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Sucre roux de canne",
                            "source_type": "PRODUCT",
                            "price": "3",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                        {
                            "title": "Crème fouettée",
                            "source_type": "PRODUCT",
                            "price": "6",
                            "currency": "EUR",
                            "price_per": "KILOGRAM",
                            "date": "2025-01-01",
                        },
                    ]
                )
            prices = load_latest_grocery_prices(price_path)

        alias_cases = (
            ("poudre d'amandes", "Almond powder", "Almonds"),
            ("gousse d'ail", "Garlic clove", "Garlics"),
            ("sucre roux", "red sugar", "Sucre roux de canne"),
            ("crème chantilly", "cream chantilly", "Crème fouettée"),
        )
        for item, translation, expected_title in alias_cases:
            with self.subTest(item=item):
                matched = _match_grocery_price(item, translation, prices)
                self.assertIsNotNone(matched)
                self.assertEqual(matched[0].title, expected_title)

    def test_prefers_openfoodfacts_canonical_title_over_noisy_source_title(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            price_path = Path(directory) / "grocery_prices_eur.csv"
            with price_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "title",
                        "canonical_title",
                        "source_type",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                        "off_categories_tags",
                    ),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "title": "BOUDIN OIGN 2X125 SECABLE BAHIER RILLETTES-STE",
                        "canonical_title": "Boudin blanc pasteurise",
                        "source_type": "PRODUCT",
                        "price": "10",
                        "currency": "EUR",
                        "price_per": "KILOGRAM",
                        "date": "2026-02-07",
                        "off_categories_tags": (
                            "en:meats,en:black-pudding,fr:boudins-blancs"
                        ),
                    }
                )
            prices = load_latest_grocery_prices(price_path)

        matched = _match_grocery_price("boudin", "boudin", prices)
        self.assertIsNotNone(matched)
        self.assertEqual(matched[0].title, "Boudin blanc pasteurise")
        self.assertEqual(matched[0].source_type, "PRODUCT")


if __name__ == "__main__":
    unittest.main()
