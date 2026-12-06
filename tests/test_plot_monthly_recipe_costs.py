from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from plot_monthly_recipe_costs import (
    DessertMealSummary,
    IngredientAmountSummary,
    average_costs_by_month,
    average_dessert_shares_by_month,
    average_ingredient_counts_by_month,
    average_ingredient_amounts_by_month,
    average_recipe_times_by_month,
    dietary_recipe_shares_by_month,
    inferred_cuisine_distribution_by_quarter,
    plot_monthly_ingredient_amount_index,
    plot_monthly_dietary_recipe_shares,
    plot_monthly_picnic_recipe_share,
    pizza_recipe_counts_by_month,
    picnic_recipe_shares_by_month,
    recipe_type_mix_vs_baseline_by_month,
    sushi_recipe_counts_by_month,
    _trailing_12_month_picnic_percentages,
    _trailing_12_month_weighted_costs,
    _trailing_12_month_dessert_shares,
    _trailing_12_month_ingredient_indices,
    _weighted_dessert_share_for_period,
    _weighted_ingredient_average_for_period,
    _weighted_linear_trend,
    _highlight_covid_period,
    _matching_ingredients,
    _parse_iso_duration_minutes,
)


class MonthlyRecipeCostPlotTests(unittest.TestCase):
    def test_averages_priced_recipes_by_publication_month(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2024.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "date_published",
                        "recipe_yield",
                        "ingredient_cost_tuples_with_estimates",
                        "total_ingredient_cost_eur_with_estimates",
                        "total_ingredient_cost_eur_model_only",
                        "ingredient_price_match_pct",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "recipe_yield": "2",
                            "ingredient_cost_tuples_with_estimates": json.dumps(
                                [["potato", "1 kg", "10.000000", "matched"]]
                            ),
                            "total_ingredient_cost_eur_with_estimates": "10.000000",
                            "total_ingredient_cost_eur_model_only": "1.000000",
                            "ingredient_price_match_pct": "50.00",
                        },
                        {
                            "date_published": "2017-01-22",
                            "recipe_yield": "4",
                            "ingredient_cost_tuples_with_estimates": json.dumps(
                                [
                                    [
                                        "cream",
                                        "100 ml",
                                        "20.000000",
                                        "model_estimated",
                                    ]
                                ]
                            ),
                            "total_ingredient_cost_eur_with_estimates": "20.000000",
                            "total_ingredient_cost_eur_model_only": "2.000000",
                            "ingredient_price_match_pct": "25.00",
                        },
                        {
                            "date_published": "2017-01-25",
                            "recipe_yield": "3",
                            "ingredient_cost_tuples_with_estimates": json.dumps(
                                [["salt", "", None, "unpriced"]]
                            ),
                            "total_ingredient_cost_eur_with_estimates": "0.000000",
                            "total_ingredient_cost_eur_model_only": "",
                            "ingredient_price_match_pct": "0.00",
                        },
                        {
                            "date_published": "2017-02-10",
                            "recipe_yield": "5",
                            "ingredient_cost_tuples_with_estimates": json.dumps(
                                [["onion", "1", "5.000000", "matched"]]
                            ),
                            "total_ingredient_cost_eur_with_estimates": "5.000000",
                            "total_ingredient_cost_eur_model_only": "",
                            "ingredient_price_match_pct": "",
                        },
                        {
                            "date_published": "2023-12-10",
                            "recipe_yield": "3",
                            "ingredient_cost_tuples_with_estimates": json.dumps(
                                [
                                    [
                                        "rice",
                                        "500 g",
                                        "6.000000",
                                        "model_estimated",
                                    ]
                                ]
                            ),
                            "total_ingredient_cost_eur_with_estimates": "6.000000",
                            "total_ingredient_cost_eur_model_only": "3.000000",
                            "ingredient_price_match_pct": "100.00",
                        },
                        {
                            "date_published": "not-a-date",
                            "recipe_yield": "",
                            "ingredient_cost_tuples_with_estimates": "[]",
                            "total_ingredient_cost_eur_with_estimates": "",
                            "total_ingredient_cost_eur_model_only": "",
                            "ingredient_price_match_pct": "",
                        },
                        {
                            "date_published": "2024-01-01",
                            "recipe_yield": "1",
                            "ingredient_cost_tuples_with_estimates": "[]",
                            "total_ingredient_cost_eur_with_estimates": "",
                            "total_ingredient_cost_eur_model_only": "",
                            "ingredient_price_match_pct": "100.00",
                        },
                    ]
                )
                writer.writerow(
                    {
                        "date_published": "2017-01-30",
                        "recipe_yield": "0",
                        "ingredient_cost_tuples_with_estimates": json.dumps(
                            [["oil", "1 l", "100.000000", "matched"]]
                        ),
                        "total_ingredient_cost_eur_with_estimates": "100.000000",
                        "total_ingredient_cost_eur_model_only": "50.000000",
                        "ingredient_price_match_pct": "100.00",
                    }
                )

            summary = average_costs_by_month(scrapped_dir)

        self.assertEqual(
            summary.average_costs_eur[date(2017, 1, 1)],
            Decimal("5.000000"),
        )
        self.assertEqual(
            summary.average_costs_eur[date(2023, 12, 1)],
            Decimal("2.000000"),
        )
        self.assertEqual(
            summary.average_match_percentages[date(2017, 1, 1)],
            Decimal("43.75"),
        )
        self.assertEqual(
            summary.average_match_percentages[date(2023, 12, 1)],
            Decimal("100.00"),
        )
        self.assertEqual(
            summary.average_model_only_costs_eur[date(2017, 1, 1)],
            Decimal("0.500000"),
        )
        self.assertEqual(
            summary.average_model_only_costs_eur[date(2023, 12, 1)],
            Decimal("1.000000"),
        )
        self.assertEqual(summary.recipe_counts[date(2017, 1, 1)], 2)
        self.assertEqual(summary.match_pct_recipe_counts[date(2017, 1, 1)], 4)
        self.assertEqual(summary.included_recipe_count, 4)
        self.assertEqual(summary.excluded_unpriced_count, 1)
        self.assertEqual(summary.match_pct_included_recipe_count, 5)
        self.assertEqual(summary.missing_match_pct_count, 1)
        self.assertEqual(summary.model_only_recipe_counts[date(2017, 1, 1)], 2)
        self.assertEqual(summary.model_only_included_recipe_count, 3)
        self.assertEqual(summary.missing_model_only_total_count, 2)
        self.assertEqual(summary.recipes_without_positive_yield_count, 1)
        self.assertEqual(summary.skipped_invalid_date_count, 1)

    def test_trailing_cost_average_weights_by_recipe_count(self) -> None:
        months = [date(2017, 1, 1), date(2017, 2, 1)]
        averages = {
            months[0]: Decimal("10"),
            months[1]: Decimal("20"),
        }
        counts = {months[0]: 10, months[1]: 90}

        values = _trailing_12_month_weighted_costs(
            averages,
            counts,
            months,
        )

        self.assertEqual(values, [10.0, 19.0])

    def test_indexes_monthly_ingredient_amounts_to_pre_covid_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "url",
                        "date_published",
                        "recipe_yield",
                        "categories",
                        "tags",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "url": "recipe-1",
                            "date_published": "2017-01-03",
                            "recipe_yield": "2",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "url": "recipe-2",
                            "date_published": "2017-01-22",
                            "recipe_yield": "4",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "url": "recipe-3",
                            "date_published": "2018-01-05",
                            "recipe_yield": "2",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "url": "recipe-4",
                            "date_published": "2018-01-28",
                            "recipe_yield": "0",
                            "categories": "[]",
                            "tags": "[]",
                        },
                    ]
                )

            ingredients_path = scrapped_dir / "ingredients.csv"
            with ingredients_path.open(
                "w",
                newline="",
                encoding="utf-8",
            ) as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "recipe_url",
                        "amount",
                        "tokenized_item",
                        "tokenized_item_translation",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "recipe_url": "recipe-1",
                            "amount": "1 kg",
                            "tokenized_item": "beurre",
                            "tokenized_item_translation": "butter",
                        },
                        {
                            "recipe_url": "recipe-3",
                            "amount": "500 g",
                            "tokenized_item": "beurre",
                            "tokenized_item_translation": "butter",
                        },
                        {
                            "recipe_url": "recipe-4",
                            "amount": "500 g",
                            "tokenized_item": "beurre",
                            "tokenized_item_translation": "butter",
                        },
                    ]
                )

            summary = average_ingredient_amounts_by_month(
                scrapped_dir,
                ingredients_path,
            )

        self.assertEqual(summary.units["butter"], "g")
        self.assertEqual(
            summary.average_amounts_by_month[date(2017, 1, 1)]["butter"],
            250,
        )
        self.assertEqual(
            summary.average_amounts_by_month[date(2018, 1, 1)]["butter"],
            250,
        )
        self.assertAlmostEqual(
            summary.indices_by_month[date(2018, 1, 1)]["butter"],
            100,
            places=4,
        )
        self.assertEqual(
            summary.monthly_valid_recipe_counts[date(2018, 1, 1)]["butter"],
            1,
        )

    def test_compares_desserts_with_non_desserts_by_month(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("date_published", "categories", "tags"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "categories": '["Desserts"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-04",
                            "categories": '["Gâteaux"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-05",
                            "categories": '["Plats"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-06",
                            "categories": '["Tartes salées"]',
                            "tags": "[]",
                        },
                    ]
                )

            summary = average_dessert_shares_by_month(scrapped_dir)

        month = date(2017, 1, 1)
        self.assertEqual(summary.dessert_shares_by_month[month], 50)
        self.assertEqual(summary.non_dessert_shares_by_month[month], 50)
        self.assertEqual(summary.recipe_counts[month], 4)

    def test_dessert_rolling_shares_weight_months_by_recipe_counts(self) -> None:
        months = [date(2017, 1, 1), date(2017, 2, 1)]
        summary = DessertMealSummary(
            dessert_shares_by_month={months[0]: 10.0, months[1]: 50.0},
            non_dessert_shares_by_month={months[0]: 90.0, months[1]: 50.0},
            recipe_counts={months[0]: 10, months[1]: 90},
        )

        dessert, non_dessert = _trailing_12_month_dessert_shares(
            summary,
            months,
        )
        pre_covid_share, recipe_count = _weighted_dessert_share_for_period(
            summary,
            date(2017, 1, 1),
            date(2020, 3, 1),
        )

        self.assertEqual(dessert, [10.0, 46.0])
        self.assertEqual(non_dessert, [90.0, 54.0])
        self.assertEqual(pre_covid_share, 46.0)
        self.assertEqual(recipe_count, 100)

    def test_weighted_linear_trend_uses_recipe_counts(self) -> None:
        intercept, slope = _weighted_linear_trend(
            [(0, 0.0, 1), (1, 100.0, 1), (2, 0.0, 8)]
        )

        self.assertAlmostEqual(slope, -70 / 4.1)
        self.assertAlmostEqual(intercept, 10 - slope * 1.7)

    def test_counts_pizza_recipes_by_month_from_titles_and_labels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "date_published",
                        "title",
                        "categories",
                        "tags",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "title": "Pizza Margherita",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-04",
                            "title": "Pâte à pizza maison",
                            "categories": '["Pizzas"]',
                            "tags": '["Pâte à pizza"]',
                        },
                        {
                            "date_published": "2017-01-05",
                            "title": "Tarte au poulet",
                            "categories": "[]",
                            "tags": '["Pizza au poulet"]',
                        },
                        {
                            "date_published": "2017-01-06",
                            "title": "Muffins",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-02-10",
                            "title": "Pizza KFC sur pâte croustillante",
                            "categories": "[]",
                            "tags": "[]",
                        },
                    ]
                )

            summary = pizza_recipe_counts_by_month(scrapped_dir)

        january = date(2017, 1, 1)
        february = date(2017, 2, 1)
        self.assertEqual(summary.recipe_counts_by_month[january], 2)
        self.assertEqual(summary.all_recipe_counts_by_month[january], 4)
        self.assertEqual(summary.recipe_counts_by_month[february], 1)

    def test_counts_sushi_recipes_without_counting_maki_only_matches(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "date_published",
                        "title",
                        "categories",
                        "tags",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "title": "Sushi saumon",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-04",
                            "title": "Makis de cabillaud",
                            "categories": "[]",
                            "tags": '["Makis"]',
                        },
                        {
                            "date_published": "2017-01-05",
                            "title": "Salade de riz",
                            "categories": '["Sushis"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-06",
                            "title": "Sushis de banane au chocolat",
                            "categories": "[]",
                            "tags": "[]",
                        },
                    ]
                )

            summary = sushi_recipe_counts_by_month(scrapped_dir)

        january = date(2017, 1, 1)
        self.assertEqual(summary.recipe_counts_by_month[january], 3)
        self.assertEqual(summary.all_recipe_counts_by_month[january], 4)

    def test_classifies_recipe_cuisine_distribution_by_quarter(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("date_published", "categories", "tags"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "categories": '["Pizzas"]',
                            "tags": '["Sushi"]',
                        },
                        {
                            "date_published": "2017-03-20",
                            "categories": '["Pâtes"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-04-04",
                            "categories": '["Couscous"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-06-30",
                            "categories": '["Plats"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-07-01",
                            "categories": "[]",
                            "tags": '["Tacos"]',
                        },
                    ]
                )

            summary = inferred_cuisine_distribution_by_quarter(scrapped_dir)

        first_quarter = date(2017, 1, 1)
        second_quarter = date(2017, 4, 1)
        third_quarter = date(2017, 7, 1)
        self.assertEqual(
            summary.recipe_counts_by_cuisine_and_quarter[first_quarter],
            {"Multiple cuisines": 1, "Italian": 1},
        )
        self.assertEqual(
            summary.recipe_counts_by_cuisine_and_quarter[second_quarter],
            {"North African / Middle Eastern": 1, "Unclassified": 1},
        )
        self.assertEqual(
            summary.recipe_counts_by_cuisine_and_quarter[third_quarter],
            {"Mexican": 1},
        )
        self.assertEqual(
            summary.classified_recipe_counts_by_quarter,
            {
                first_quarter: 2,
                second_quarter: 1,
                third_quarter: 1,
            },
        )
        self.assertEqual(
            summary.total_recipe_counts_by_quarter,
            {first_quarter: 2, second_quarter: 2, third_quarter: 1},
        )

    def test_plots_monthly_dietary_recipe_percentages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory) / "metadata"
            scrapped_dir.mkdir()
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("date_published", "title", "categories", "tags"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "title": "Burger vegan",
                            "categories": '["Viandes"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-04",
                            "title": "Tartines végétariennes",
                            "categories": '["Viandes"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-05",
                            "title": "Poulet rôti",
                            "categories": '["Poulet"]',
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-06",
                            "title": "Tarte aux pommes",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-01-07",
                            "title": "Harira sans viande",
                            "categories": "[]",
                            "tags": "[]",
                        },
                        {
                            "date_published": "2017-02-01",
                            "title": "Poisson grillé",
                            "categories": '["Poissons"]',
                            "tags": "[]",
                        },
                    ]
                )

            summary = dietary_recipe_shares_by_month(scrapped_dir)
            output_path = Path(directory) / "dietary-shares.png"
            plot_monthly_dietary_recipe_shares(summary, output_path)
            self.assertTrue(output_path.is_file())

        january = date(2017, 1, 1)
        february = date(2017, 2, 1)
        self.assertEqual(
            summary.recipe_counts_by_type_and_month[january],
            {"Vegan": 1, "Vegetarian": 1, "Meat": 1},
        )
        self.assertEqual(summary.total_recipe_counts_by_month[january], 5)
        self.assertNotIn(
            february,
            summary.recipe_counts_by_type_and_month,
        )

    def test_counts_picnic_recipes_from_labels_and_translated_descriptions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory) / "metadata"
            scrapped_dir.mkdir()
            metadata_path = scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "date_published",
                        "title",
                        "categories",
                        "tags",
                        "description",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "title": "Sandwich au poulet",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "",
                        },
                        {
                            "date_published": "2017-01-04",
                            "title": "Hot dog maison",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "",
                        },
                        {
                            "date_published": "2017-01-05",
                            "title": "Wrap aux légumes",
                            "categories": '["Plats"]',
                            "tags": "[]",
                            "description": "",
                        },
                        {
                            "date_published": "2017-01-06",
                            "title": "Gâteau aux pommes",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "À déguster lors d'un pique-nique en plein air.",
                        },
                        {
                            "date_published": "2017-01-07",
                            "title": "Cake for a party",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "A tasty outdoor picnic treat.",
                        },
                        {
                            "date_published": "2017-01-08",
                            "title": "Eton mess",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "A dessert served in sandwiches.",
                        },
                        {
                            "date_published": "2017-01-09",
                            "title": "Salade verte",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "Une salade simple.",
                        },
                        {
                            "date_published": "2017-02-01",
                            "title": "Salade composée",
                            "categories": "[]",
                            "tags": '["Lunchbox"]',
                            "description": "",
                        },
                        {
                            "date_published": "2017-02-02",
                            "title": "Tarte salée",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "À emporter et à déguster en extérieur.",
                        },
                        {
                            "date_published": "2017-02-03",
                            "title": "Soupe de légumes",
                            "categories": "[]",
                            "tags": "[]",
                            "description": "",
                        },
                    ]
                )

            summary = picnic_recipe_shares_by_month(scrapped_dir)
            output_path = Path(directory) / "picnic-share.png"
            plot_monthly_picnic_recipe_share(summary, output_path)
            self.assertTrue(output_path.is_file())

        january = date(2017, 1, 1)
        february = date(2017, 2, 1)
        self.assertEqual(summary.picnic_recipe_counts_by_month[january], 5)
        self.assertEqual(summary.total_recipe_counts_by_month[january], 7)
        self.assertEqual(summary.picnic_recipe_counts_by_month[february], 2)
        self.assertEqual(summary.total_recipe_counts_by_month[february], 3)
        rolling_percentages = _trailing_12_month_picnic_percentages(
            summary,
            [january, february],
        )
        self.assertAlmostEqual(rolling_percentages[0], 5 / 7 * 100)
        self.assertAlmostEqual(rolling_percentages[1], 70)

    def test_compares_recipe_type_shares_with_same_month_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            for year in (2017, 2018, 2019, 2020):
                metadata_path = (
                    scrapped_dir / f"cuisineaz_recipe_metadata_{year}.csv"
                )
                if year == 2017:
                    january_rows = [
                        {
                            "categories": '["Plats traditionnels", "Gâteaux"]',
                            "tags": (
                                '["rapide)", "Petit déjeuner & goûter"]'
                            ),
                        },
                        {"categories": "[]", "tags": "[]"},
                    ]
                elif year == 2020:
                    january_rows = [
                        {"categories": "[]", "tags": '["recette rapide)"]'}
                    ]
                else:
                    january_rows = [
                        {"categories": "[]", "tags": "[]"},
                        {"categories": "[]", "tags": "[]"},
                    ]

                with metadata_path.open(
                    "w",
                    newline="",
                    encoding="utf-8",
                ) as file:
                    writer = csv.DictWriter(
                        file,
                        fieldnames=("date_published", "categories", "tags"),
                    )
                    writer.writeheader()
                    for index, row in enumerate(january_rows, start=1):
                        writer.writerow(
                            {
                                **row,
                                "date_published": f"{year}-01-{index:02}",
                            }
                        )

            summary = recipe_type_mix_vs_baseline_by_month(scrapped_dir)

        january_2020 = date(2020, 1, 1)
        self.assertAlmostEqual(
            summary.share_changes_by_month[january_2020]["Quick recipes"],
            100 - 100 / 6,
        )
        for recipe_type in (
            "Breakfast and snacks",
            "Traditional dishes",
            "Cakes",
        ):
            self.assertAlmostEqual(
                summary.share_changes_by_month[january_2020][recipe_type],
                -100 / 6,
            )
        self.assertEqual(summary.recipe_counts_by_month[january_2020], 1)

    def test_averages_reported_prep_and_cook_times_by_month(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("date_published", "prep_time", "cook_time"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "date_published": "2017-01-03",
                            "prep_time": "PT15M",
                            "cook_time": "PT30M",
                        },
                        {
                            "date_published": "2017-01-22",
                            "prep_time": "PT1H",
                            "cook_time": "",
                        },
                        {
                            "date_published": "2017-02-10",
                            "prep_time": "P1DT6H",
                            "cook_time": "PT20M",
                        },
                    ]
                )

            summary = average_recipe_times_by_month(scrapped_dir)

        january = date(2017, 1, 1)
        february = date(2017, 2, 1)
        self.assertEqual(summary.average_prep_times_minutes[january], 37.5)
        self.assertEqual(summary.average_cook_times_minutes[january], 30)
        self.assertEqual(summary.prep_time_recipe_counts[january], 2)
        self.assertEqual(summary.cook_time_recipe_counts[january], 1)
        self.assertEqual(summary.average_prep_times_minutes[february], 1800)
        self.assertEqual(summary.average_cook_times_minutes[february], 20)

    def test_rejects_invalid_reported_recipe_time(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("date_published", "prep_time", "cook_time"),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "date_published": "2017-01-03",
                        "prep_time": "unknown",
                        "cook_time": "PT30M",
                    }
                )

            with self.assertRaisesRegex(
                ValueError,
                "Invalid prep_time.*row 2",
            ):
                average_recipe_times_by_month(scrapped_dir)

    def test_rejects_iso_duration_with_empty_time_component(self) -> None:
        with self.assertRaisesRegex(ValueError, "Invalid ISO 8601 duration"):
            _parse_iso_duration_minutes("P1DT")

    def test_averages_usable_ingredient_entries_per_recipe(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            scrapped_dir = Path(directory)
            metadata_path = (
                scrapped_dir / "cuisineaz_recipe_metadata_2017.csv"
            )
            with metadata_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("url", "date_published"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {"url": "recipe-1", "date_published": "2017-01-03"},
                        {"url": "recipe-2", "date_published": "2017-01-04"},
                        {"url": "recipe-3", "date_published": "2017-01-05"},
                    ]
                )

            ingredients_path = scrapped_dir / "ingredients.csv"
            with ingredients_path.open(
                "w",
                newline="",
                encoding="utf-8",
            ) as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=("recipe_url", "ingredient_index"),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {"recipe_url": "recipe-1", "ingredient_index": "0"},
                        {"recipe_url": "recipe-1", "ingredient_index": "1"},
                        {"recipe_url": "recipe-1", "ingredient_index": "1"},
                        {"recipe_url": "recipe-3", "ingredient_index": "0"},
                    ]
                )

            summary = average_ingredient_counts_by_month(
                scrapped_dir,
                ingredients_path,
            )

        month = date(2017, 1, 1)
        self.assertEqual(
            summary.average_ingredient_counts_by_month[month],
            1,
        )
        self.assertEqual(summary.recipe_counts[month], 3)

    def test_covid_highlight_uses_march_2020_through_december_2021(self) -> None:
        axis = Mock()

        _highlight_covid_period(axis)

        axis.axvspan.assert_called_once_with(
            date(2020, 3, 1),
            date(2022, 1, 1),
            color="gray",
            alpha=0.15,
            zorder=0,
        )

    def test_matches_cheese_varieties_but_not_cocoa_butter(self) -> None:
        self.assertIn(
            "cheese",
            _matching_ingredients(
                {
                    "tokenized_item": "emmental",
                    "tokenized_item_translation": "emmental",
                }
            ),
        )
        self.assertNotIn(
            "butter",
            _matching_ingredients(
                {
                    "tokenized_item": "beurre de cacao",
                    "tokenized_item_translation": "cocoa butter",
                }
            ),
        )

    def test_ingredient_chart_only_plots_requested_four_ingredients(self) -> None:
        figure = Mock()
        axis = Mock()
        summary = IngredientAmountSummary({}, {}, {}, {}, {})
        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "plot_monthly_recipe_costs.plt.subplots",
                return_value=(figure, axis),
            ),
            patch("plot_monthly_recipe_costs.plt.close"),
        ):
            plot_monthly_ingredient_amount_index(
                summary,
                Path(directory) / "ingredients.png",
            )

        labels = [
            call.kwargs["label"] for call in axis.plot.call_args_list
        ]
        self.assertEqual(
            labels,
            [
                "butter (unit unavailable)",
                "cheese (unit unavailable)",
                "eggs (unit unavailable)",
                "chocolate (unit unavailable)",
            ],
        )

    def test_ingredient_rolling_average_weights_by_valid_recipe_counts(
        self,
    ) -> None:
        months = [date(2017, 1, 1), date(2017, 2, 1)]
        summary = IngredientAmountSummary(
            average_amounts_by_month={
                months[0]: {"butter": 10.0},
                months[1]: {"butter": 20.0},
            },
            indices_by_month={},
            monthly_valid_recipe_counts={
                months[0]: {"butter": 10},
                months[1]: {"butter": 90},
            },
            units={"butter": "g"},
            baseline_average_amounts={},
        )

        rolling_indices = _trailing_12_month_ingredient_indices(
            summary,
            "butter",
            months,
            baseline_average=10.0,
        )
        pre_covid_average, recipe_count = _weighted_ingredient_average_for_period(
            summary,
            "butter",
            date(2017, 1, 1),
            date(2020, 3, 1),
        )

        self.assertEqual(rolling_indices, [100.0, 190.0])
        self.assertEqual(pre_covid_average, 19.0)
        self.assertEqual(recipe_count, 100)


if __name__ == "__main__":
    unittest.main()
