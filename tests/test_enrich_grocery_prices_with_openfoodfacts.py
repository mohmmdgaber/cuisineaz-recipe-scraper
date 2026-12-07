from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from enrich_grocery_prices_with_openfoodfacts import enrich_grocery_prices


class OpenFoodFactsPriceEnrichmentTests(unittest.TestCase):
    def test_uses_barcode_metadata_for_canonical_names_and_package_sizes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            openfoodfacts_path = root / "products.tsv"
            openfoodfacts_path.write_text(
                "\t".join(
                    (
                        "code",
                        "product_name",
                        "generic_name",
                        "quantity",
                        "categories_en",
                        "categories_tags",
                        "completeness",
                        "last_modified_t",
                    )
                )
                + "\n"
                + "\t".join(
                    (
                        "3180054543054",
                        "Boudin blanc nature pasteurise",
                        "Boudin blanc pasteurise",
                        "250 g",
                        "Meats and their products, Prepared meats",
                        "en:meats,en:prepared-meats",
                        "0.8",
                        "1775422689",
                    )
                )
                + "\n"
                + "\t".join(
                    (
                        "8002503402628",
                        "Mascarpone Ambrosi",
                        "Mascarpone",
                        "250 g",
                        "Milk and dairy products, Cheese",
                        "en:milk-and-dairy-products,en:cheese",
                        "0.9",
                        "1772217003",
                    )
                )
                + "\n"
                + "\t".join(
                    (
                        "1234567890000",
                        "Steak hache",
                        "Steak hache",
                        "800 g",
                        "Meats and their products",
                        "en:meats-and-their-products",
                        "0.9",
                        "1772217003",
                    )
                )
                + "\n"
                + "\t".join(
                    (
                        "1234567890001",
                        "Diots fumes",
                        "Diots fumes",
                        "0.250 g",
                        "Meats and their products",
                        "en:meats-and-their-products",
                        "0.9",
                        "1772217003",
                    )
                )
                + "\n",
                encoding="utf-8",
            )

            prices_path = root / "grocery_prices_eur.csv"
            with prices_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "source_id",
                        "source_type",
                        "product_code",
                        "title",
                        "amount",
                        "amount_unit",
                        "price",
                        "currency",
                        "price_per",
                        "date",
                        "location_osm_id",
                        "location_osm_type",
                    ),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "source_id": "category-1",
                        "source_type": "CATEGORY",
                        "title": "Cheese",
                        "amount": "1",
                        "amount_unit": "kg",
                        "price": "8",
                        "currency": "EUR",
                        "price_per": "KILOGRAM",
                        "date": "2025-01-01",
                    }
                )
                writer.writerow(
                    {
                        "source_id": "stale-product-row",
                        "source_type": "PRODUCT",
                        "title": "old noisy title",
                        "currency": "EUR",
                    }
                )

            products_path = root / "grocery_products_eur.csv"
            with products_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "source_id",
                        "product_code",
                        "product_name",
                        "price",
                        "currency",
                        "date",
                        "location_osm_id",
                        "location_osm_type",
                        "package_amount",
                        "package_unit",
                        "package_size_text",
                        "unit_price",
                        "unit_price_unit",
                        "normalization_status",
                    ),
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "source_id": "207571",
                            "product_code": "3180054543054",
                            "product_name": "BOUDIN OIGN 2X125 SECABLE 250G BAHIER",
                            "price": "2.500",
                            "currency": "EUR",
                            "date": "2026-02-07",
                            "package_amount": "250",
                            "package_unit": "g",
                            "package_size_text": "250G",
                            "normalization_status": "parsed_product_name",
                        },
                        {
                            "source_id": "51226",
                            "product_code": "8002503402628",
                            "product_name": "Mascarpone Ambrosi",
                            "price": "4.610",
                            "currency": "EUR",
                            "date": "2024-04-22",
                        },
                        {
                            "source_id": "bad-decimal-size",
                            "product_code": "1234567890000",
                            "product_name": "STEAK HACHE 0.800G",
                            "price": "9.060",
                            "currency": "EUR",
                            "date": "2026-02-07",
                            "package_amount": "0.8",
                            "package_unit": "g",
                            "package_size_text": "0.800G",
                            "normalization_status": "parsed_product_name",
                        },
                        {
                            "source_id": "off-decimal-size",
                            "product_code": "1234567890001",
                            "product_name": "DIOTS FUMES 250G",
                            "price": "4.640",
                            "currency": "EUR",
                            "date": "2026-02-07",
                            "package_amount": "250",
                            "package_unit": "g",
                            "package_size_text": "250G",
                            "normalization_status": "parsed_product_name",
                        },
                        {
                            "source_id": "other",
                            "product_code": "0000000000000",
                            "product_name": "Other product",
                            "price": "1.000",
                            "currency": "EUR",
                            "date": "2024-04-22",
                        },
                    ]
                )

            index_path = root / "off-index.sqlite3"
            price_count, enriched_count = enrich_grocery_prices(
                openfoodfacts_path,
                prices_path,
                products_path,
                index_path,
            )

            with prices_path.open(newline="", encoding="utf-8") as file:
                prices = list(csv.DictReader(file))
            with products_path.open(newline="", encoding="utf-8") as file:
                products = list(csv.DictReader(file))

        self.assertEqual(price_count, 5)
        self.assertEqual(enriched_count, 4)
        self.assertEqual(len(prices), 5)
        self.assertEqual(prices[0]["source_type"], "CATEGORY")
        boudin = next(row for row in prices if row["source_id"] == "207571")
        self.assertEqual(boudin["title"], "Boudin blanc pasteurise")
        self.assertEqual(boudin["canonical_title"], "Boudin blanc pasteurise")
        self.assertEqual(boudin["raw_title"], "BOUDIN OIGN 2X125 SECABLE 250G BAHIER")
        self.assertEqual(boudin["off_categories_en"], "Meats and their products, Prepared meats")
        self.assertEqual(boudin["price"], "10.000000")
        self.assertEqual(boudin["price_per"], "KILOGRAM")
        mascarpone = next(row for row in prices if row["source_id"] == "51226")
        self.assertEqual(mascarpone["title"], "Mascarpone")
        self.assertEqual(mascarpone["price"], "18.440000")
        product = next(row for row in products if row["source_id"] == "51226")
        self.assertEqual(product["package_amount"], "250")
        self.assertEqual(product["package_unit"], "g")
        self.assertEqual(product["normalization_status"], "parsed_openfoodfacts_quantity")
        self.assertEqual(product["off_match_status"], "barcode_match")
        incorrect_size = next(
            row for row in prices if row["source_id"] == "bad-decimal-size"
        )
        self.assertEqual(incorrect_size["price"], "11.325000")
        incorrect_product = next(
            row for row in products if row["source_id"] == "bad-decimal-size"
        )
        self.assertEqual(incorrect_product["package_amount"], "800")
        self.assertEqual(
            incorrect_product["normalization_status"],
            "parsed_openfoodfacts_quantity",
        )
        off_decimal = next(
            row for row in prices if row["source_id"] == "off-decimal-size"
        )
        self.assertEqual(off_decimal["price"], "18.560000")
        off_decimal_product = next(
            row for row in products if row["source_id"] == "off-decimal-size"
        )
        self.assertEqual(off_decimal_product["package_amount"], "250")


if __name__ == "__main__":
    unittest.main()
