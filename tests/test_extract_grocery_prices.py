from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from extract_grocery_prices import (
    extract_grocery_prices,
    extract_grocery_products,
)


class GroceryPriceExtractionTests(unittest.TestCase):
    def test_extracts_eur_categories_and_normalized_products(self) -> None:
        records = [
            {
                "id": 10,
                "type": "CATEGORY",
                "category_tag": "en:green-apples",
                "price_per": "KILOGRAM",
                "price": "4.000",
                "currency": "EUR",
                "date": "2024-01-01",
                "location_osm_id": "123",
                "location_osm_type": "NODE",
            },
            {
                "id": 11,
                "type": "CATEGORY",
                "category_tag": "en:milk",
                "price_per": "LITER",
                "price": "2.000",
                "currency": "USD",
            },
            {
                "id": 12,
                "type": "CATEGORY",
                "category_tag": "en:bread",
                "price_per": "UNIT",
                "price": "0.500",
                "currency": "USD",
            },
            {
                "id": 13,
                "type": "CATEGORY",
                "category_tag": "en:cheese",
                "price_per": "KILOGRAM",
                "price": "3.000",
                "currency": "EUR",
            },
            {
                "id": 14,
                "type": "PRODUCT",
                "product_name": "Apple 1 kg",
                "price": "3.000",
                "currency": "USD",
            },
            {
                "id": 15,
                "type": "PRODUCT",
                "product_code": "8002503402628",
                "product_name": "Mascarpone Ambrosi 250g",
                "price": "4.610",
                "currency": "EUR",
                "date": "2024-04-22",
            },
            {
                "id": 16,
                "type": "PRODUCT",
                "product_code": "0000000000000",
                "product_name": "Other product 500g",
                "price": "2.000",
                "currency": "EUR",
                "date": "2024-01-01",
            },
        ]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "prices.jsonl"
            output_path = root / "output.csv"
            input_path.write_text(
                "\n".join(json.dumps(record) for record in records) + "\n",
                encoding="utf-8",
            )

            count = extract_grocery_prices(input_path, output_path)

            with output_path.open(newline="", encoding="utf-8") as output_file:
                rows = list(csv.DictReader(output_file))

        self.assertEqual(count, 4)
        self.assertEqual(rows[0]["title"], "Green apples")
        self.assertEqual(rows[0]["amount"], "1")
        self.assertEqual(rows[0]["amount_unit"], "kg")
        self.assertEqual(rows[0]["price"], "4.000")
        self.assertEqual(rows[0]["currency"], "EUR")
        self.assertEqual(rows[1]["title"], "Cheese")
        self.assertEqual(rows[2]["source_type"], "PRODUCT")
        self.assertEqual(rows[2]["product_code"], "8002503402628")
        self.assertEqual(rows[2]["title"], "Mascarpone Ambrosi")
        self.assertEqual(rows[2]["amount"], "1")
        self.assertEqual(rows[2]["amount_unit"], "kg")
        self.assertEqual(rows[2]["price"], "18.440000")
        self.assertEqual(rows[2]["price_per"], "KILOGRAM")
        self.assertEqual(rows[3]["source_type"], "PRODUCT")
        self.assertEqual(rows[3]["title"], "Other product")
        self.assertEqual(rows[3]["price"], "4.000000")
        self.assertEqual(rows[3]["price_per"], "KILOGRAM")
        self.assertTrue(all(row["currency"] == "EUR" for row in rows))
        self.assertNotIn("price_usd", rows[0])
        self.assertNotIn("amount_per_dollar", rows[0])

    def test_exports_all_eur_product_rows_and_normalizes_clear_package_sizes(
        self,
    ) -> None:
        records = [
            {
                "id": 21,
                "product_id": 1001,
                "product_code": "8002503402628",
                "type": "PRODUCT",
                "product_name": "Mascarpone Ambrosi 250g",
                "price": "4.610",
                "currency": "EUR",
                "date": "2024-04-22",
                "location_osm_id": "123",
                "location_osm_type": "NODE",
            },
            {
                "id": 22,
                "type": "PRODUCT",
                "product_name": "MASCARPONE FROMAGE",
                "price": "3.050",
                "currency": "EUR",
                "date": "2025-02-02",
            },
            {
                "id": 23,
                "type": "PRODUCT",
                "product_name": "Jackfruit 400g - PNE 220g",
                "price": "2.000",
                "currency": "EUR",
            },
            {
                "id": 24,
                "type": "PRODUCT",
                "product_name": "Haricots 3x125g 375g",
                "price": "1.500",
                "currency": "EUR",
            },
            {
                "id": 25,
                "type": "PRODUCT",
                "product_name": "Cream,25cl",
                "price": "1.250",
                "currency": "EUR",
            },
            {
                "id": 26,
                "type": "PRODUCT",
                "product_name": "Cheese 250g",
                "price": "3.000",
                "currency": "USD",
            },
            {
                "id": 27,
                "type": "CATEGORY",
                "category_tag": "en:cheese",
                "price_per": "KILOGRAM",
                "price": "3.000",
                "currency": "EUR",
            },
        ]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "prices.jsonl"
            output_path = root / "products.csv"
            input_path.write_text(
                "\n".join(json.dumps(record) for record in records) + "\n",
                encoding="utf-8",
            )

            count = extract_grocery_products(input_path, output_path)

            with output_path.open(newline="", encoding="utf-8") as output_file:
                rows = list(csv.DictReader(output_file))

        self.assertEqual(count, 5)
        self.assertEqual(rows[0]["product_name"], "Mascarpone Ambrosi 250g")
        self.assertEqual(rows[0]["product_code"], "8002503402628")
        self.assertEqual(rows[0]["package_amount"], "250")
        self.assertEqual(rows[0]["package_unit"], "g")
        self.assertEqual(rows[0]["unit_price"], "18.440000")
        self.assertEqual(rows[0]["unit_price_unit"], "EUR/kg")
        self.assertEqual(rows[0]["normalization_status"], "parsed_product_name")
        self.assertEqual(rows[1]["normalization_status"], "missing_package_size")
        self.assertEqual(rows[1]["unit_price"], "")
        self.assertEqual(rows[2]["normalization_status"], "ambiguous_package_size")
        self.assertEqual(rows[2]["package_amount"], "")
        self.assertEqual(rows[3]["package_amount"], "375")
        self.assertEqual(rows[3]["unit_price"], "4.000000")
        self.assertEqual(rows[4]["package_amount"], "250")
        self.assertEqual(rows[4]["package_unit"], "ml")
        self.assertEqual(rows[4]["unit_price"], "5.000000")
        self.assertEqual(rows[4]["unit_price_unit"], "EUR/l")


if __name__ == "__main__":
    unittest.main()
