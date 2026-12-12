from __future__ import annotations

import argparse
import csv
import hashlib
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from extract_grocery_prices import (
    DEFAULT_OUTPUT,
    DEFAULT_PRODUCTS_OUTPUT,
    PRICE_UNITS,
    _product_price_title,
    _package_size,
)

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
DEFAULT_OPENFOODFACTS = ROOT / "en.openfoodfacts.org.products.csv"
DEFAULT_INDEX = PROJECT_ROOT / ".openfoodfacts_price_product_index.sqlite3"
PRICE_FIELDS = (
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
    "canonical_title",
    "raw_title",
    "off_generic_name",
    "off_product_name",
    "off_quantity",
    "off_categories_en",
    "off_categories_tags",
    "off_match_status",
)
PRODUCT_FIELDS = (
    "canonical_title",
    "raw_title",
    "off_generic_name",
    "off_product_name",
    "off_quantity",
    "off_categories_en",
    "off_categories_tags",
    "off_match_status",
)
INDEX_FIELDS = (
    "product_name",
    "generic_name",
    "quantity",
    "categories_en",
    "categories_tags",
    "completeness",
    "last_modified_t",
)


def _product_codes(products_path: Path) -> set[str]:
    codes: set[str] = set()
    with products_path.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            code = (row.get("product_code") or "").strip()
            if code:
                codes.add(code)
    return codes


def _codes_signature(product_codes: set[str]) -> str:
    digest = hashlib.sha256()
    for code in sorted(product_codes):
        digest.update(code.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _index_is_current(
    index_path: Path,
    source_path: Path,
    product_codes: set[str],
) -> bool:
    if not index_path.is_file():
        return False
    with sqlite3.connect(index_path) as connection:
        try:
            metadata = dict(
                connection.execute(
                    "SELECT key, value FROM metadata "
                    "WHERE key IN ('source_signature', 'codes_signature')"
                )
            )
        except sqlite3.OperationalError:
            return False
    source_stat = source_path.stat()
    return metadata == {
        "source_signature": f"{source_stat.st_size}:{source_stat.st_mtime_ns}",
        "codes_signature": _codes_signature(product_codes),
    }


def _build_product_index(
    openfoodfacts_path: Path,
    index_path: Path,
    product_codes: set[str],
) -> None:
    if not openfoodfacts_path.is_file():
        raise FileNotFoundError(
            f"Open Food Facts product export not found: {openfoodfacts_path}"
        )
    temporary_path = index_path.with_name(f".{index_path.name}.tmp")
    temporary_path.unlink(missing_ok=True)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    source_stat = openfoodfacts_path.stat()
    signature = f"{source_stat.st_size}:{source_stat.st_mtime_ns}"
    code_signature = _codes_signature(product_codes)
    try:
        with closing(sqlite3.connect(temporary_path)) as connection:
            connection.execute("PRAGMA journal_mode = DELETE")
            connection.execute(
                "CREATE TABLE products ("
                "code TEXT PRIMARY KEY, product_name TEXT, generic_name TEXT, "
                "quantity TEXT, categories_en TEXT, categories_tags TEXT, "
                "completeness REAL, last_modified_t INTEGER)"
            )
            connection.execute(
                "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
            )
            pending: list[tuple[str, ...]] = []
            with openfoodfacts_path.open(
                "r",
                newline="",
                encoding="utf-8-sig",
                errors="replace",
            ) as source_file:
                reader = csv.DictReader(source_file, delimiter="\t")
                required = {"code", *INDEX_FIELDS}
                if not reader.fieldnames or not required.issubset(reader.fieldnames):
                    raise ValueError(
                        f"Open Food Facts export is missing required columns: "
                        f"{', '.join(sorted(required))}."
                    )
                for row in reader:
                    code = (row.get("code") or "").strip()
                    if code not in product_codes:
                        continue
                    try:
                        completeness = float(row.get("completeness") or 0)
                    except ValueError:
                        completeness = 0.0
                    try:
                        last_modified = int(row.get("last_modified_t") or 0)
                    except ValueError:
                        last_modified = 0
                    pending.append(
                        (
                            code,
                            row.get("product_name") or "",
                            row.get("generic_name") or "",
                            row.get("quantity") or "",
                            row.get("categories_en") or "",
                            row.get("categories_tags") or "",
                            completeness,
                            last_modified,
                        )
                    )
                    if len(pending) >= 5000:
                        _store_best_product_rows(connection, pending)
                        pending.clear()
                if pending:
                    _store_best_product_rows(connection, pending)
            connection.execute(
                "INSERT INTO metadata (key, value) VALUES "
                "('source_signature', ?), ('codes_signature', ?)",
                (signature, code_signature),
            )
            connection.commit()
        temporary_path.replace(index_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _store_best_product_rows(
    connection: sqlite3.Connection,
    rows: list[tuple[str, ...]],
) -> None:
    connection.executemany(
        "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(code) DO UPDATE SET "
        "product_name = excluded.product_name, "
        "generic_name = excluded.generic_name, "
        "quantity = excluded.quantity, "
        "categories_en = excluded.categories_en, "
        "categories_tags = excluded.categories_tags, "
        "completeness = excluded.completeness, "
        "last_modified_t = excluded.last_modified_t "
        "WHERE (excluded.completeness, excluded.last_modified_t) > "
        "(products.completeness, products.last_modified_t)",
        rows,
    )


def _get_product(
    connection: sqlite3.Connection,
    code: str,
) -> dict[str, str] | None:
    row = connection.execute(
        "SELECT product_name, generic_name, quantity, categories_en, "
        "categories_tags FROM products WHERE code = ?",
        (code,),
    ).fetchone()
    if row is None:
        return None
    return dict(zip(INDEX_FIELDS[:5], row, strict=True))


def _off_package_size(
    product: dict[str, str] | None,
) -> tuple[str, str, str]:
    if product is None:
        return "", "", ""
    quantity = product.get("quantity", "").strip()
    amount, unit, matched_text, status = _package_size(quantity)
    if status != "parsed_product_name":
        return "", "", ""
    return amount, unit, matched_text


def _package_for_product(
    row: dict[str, str],
    product: dict[str, str] | None,
) -> tuple[str, str, str]:
    title_package = _package_size(row.get("product_name", ""))
    if title_package[3] != "parsed_product_name":
        title_package = (
            (row.get("package_amount") or "").strip(),
            (row.get("package_unit") or "").strip(),
            row.get("package_size_text", ""),
            "",
        )
    off_package = _off_package_size(product)
    if (
        title_package[0]
        and title_package[1] in {"g", "ml"}
        and off_package[0]
        and off_package[1] == title_package[1]
    ):
        title_amount = Decimal(title_package[0])
        off_amount = Decimal(off_package[0])
        if title_amount > 0 and off_amount > 0:
            ratio = max(title_amount, off_amount) / min(title_amount, off_amount)
            if Decimal("900") <= ratio <= Decimal("1100"):
                return (
                    title_package[:3]
                    if title_amount > off_amount
                    else off_package
                )
    if off_package[0]:
        return off_package
    if title_package[0] and title_package[1] in {"g", "ml"}:
        return title_package[:3]
    return "", "", ""


def _normalized_product_price_row(
    row: dict[str, str],
    product: dict[str, str] | None,
) -> dict[str, str] | None:
    amount, package_unit, _ = _package_for_product(row, product)
    if not amount or package_unit not in {"g", "ml"}:
        return None

    price = Decimal(row["price"])
    price_per = "KILOGRAM" if package_unit == "g" else "LITER"
    unit, base_amount = PRICE_UNITS[price_per]
    normalized_price = (
        price * Decimal("1000") / Decimal(amount)
    ).quantize(Decimal("0.000001"))
    product_row = _enriched_product_row(row, product)
    title = (
        product_row["canonical_title"]
        or _product_price_title(row.get("product_name", ""))
    )
    if not title:
        return None
    return {
        "source_id": row.get("source_id", ""),
        "source_type": "PRODUCT",
        "product_code": row.get("product_code", ""),
        "title": title,
        "amount": format(base_amount, "f"),
        "amount_unit": unit,
        "price": format(normalized_price, "f"),
        "currency": "EUR",
        "price_per": price_per,
        "date": row.get("date", ""),
        "location_osm_id": row.get("location_osm_id", ""),
        "location_osm_type": row.get("location_osm_type", ""),
        **{
            field: product_row.get(field, "")
            for field in PRICE_FIELDS[12:]
        },
    }


def _enriched_product_row(
    row: dict[str, str],
    product: dict[str, str] | None,
) -> dict[str, str]:
    product = product or {}
    openfood_name = product.get("generic_name", "").strip()
    off_product_name = product.get("product_name", "").strip()
    canonical_title = (
        openfood_name
        or off_product_name
        or row.get("title", "").strip()
        or _product_price_title(row.get("product_name", ""))
    )
    package_amount, package_unit, package_text = _package_for_product(row, product)
    title_package = _package_size(row.get("product_name", ""))
    off_package = _off_package_size(product)
    row.update(
        {
            "canonical_title": canonical_title,
            "raw_title": row.get("title", "") or row.get("product_name", ""),
            "off_generic_name": openfood_name,
            "off_product_name": off_product_name,
            "off_quantity": product.get("quantity", ""),
            "off_categories_en": product.get("categories_en", ""),
            "off_categories_tags": product.get("categories_tags", ""),
            "off_match_status": "barcode_match" if product else "barcode_not_found",
        }
    )
    if package_amount and package_unit in {"g", "ml"}:
        normalized_price = (
            Decimal(row["price"])
            * Decimal("1000")
            / Decimal(package_amount)
        ).quantize(Decimal("0.000001"))
        row["package_amount"] = package_amount
        row["package_unit"] = package_unit
        row["package_size_text"] = package_text
        row["unit_price"] = format(normalized_price, "f")
        row["unit_price_unit"] = "EUR/kg" if package_unit == "g" else "EUR/l"
        if (
            title_package[3] == "parsed_product_name"
            and package_amount == title_package[0]
            and package_unit == title_package[1]
        ):
            row["normalization_status"] = "parsed_product_name"
        elif package_amount == off_package[0] and package_unit == off_package[1]:
            row["normalization_status"] = "parsed_openfoodfacts_quantity"
    return row


def enrich_grocery_prices(
    openfoodfacts_path: Path = DEFAULT_OPENFOODFACTS,
    prices_path: Path = DEFAULT_OUTPUT,
    products_path: Path = DEFAULT_PRODUCTS_OUTPUT,
    index_path: Path = DEFAULT_INDEX,
) -> tuple[int, int]:
    """Canonicalize price products via barcode and Open Food Facts metadata."""
    product_codes = _product_codes(products_path)
    if not _index_is_current(index_path, openfoodfacts_path, product_codes):
        _build_product_index(openfoodfacts_path, index_path, product_codes)

    price_temp = prices_path.with_name(f".{prices_path.name}.tmp")
    products_temp = products_path.with_name(f".{products_path.name}.tmp")
    price_rows_written = 0
    products_enriched = 0
    try:
        with closing(sqlite3.connect(index_path)) as connection:
            with (
                prices_path.open("r", newline="", encoding="utf-8") as prices_file,
                products_path.open(
                    "r",
                    newline="",
                    encoding="utf-8",
                ) as products_file,
                price_temp.open("w", newline="", encoding="utf-8") as price_output,
                products_temp.open(
                    "w",
                    newline="",
                    encoding="utf-8",
                ) as products_output,
            ):
                price_reader = csv.DictReader(prices_file)
                price_writer = csv.DictWriter(price_output, fieldnames=PRICE_FIELDS)
                price_writer.writeheader()
                for row in price_reader:
                    if row.get("source_type") != "CATEGORY":
                        continue
                    row.update(
                        {
                            "canonical_title": row.get("title", ""),
                            "raw_title": row.get("title", ""),
                            "off_generic_name": "",
                            "off_product_name": "",
                            "off_quantity": "",
                            "off_categories_en": "",
                            "off_categories_tags": "",
                            "off_match_status": "not_applicable",
                        }
                    )
                    price_writer.writerow(
                        {field: row.get(field, "") for field in PRICE_FIELDS}
                    )
                    price_rows_written += 1

                product_reader = csv.DictReader(products_file)
                product_fields = list(product_reader.fieldnames or ())
                product_fields.extend(
                    field for field in PRODUCT_FIELDS if field not in product_fields
                )
                products_writer = csv.DictWriter(
                    products_output,
                    fieldnames=product_fields,
                )
                products_writer.writeheader()
                for row in product_reader:
                    product = _get_product(
                        connection,
                        (row.get("product_code") or "").strip(),
                    )
                    if product is not None:
                        products_enriched += 1
                        row.update(
                            {
                                "off_generic_name": product.get("generic_name", ""),
                                "off_product_name": product.get("product_name", ""),
                                "off_quantity": product.get("quantity", ""),
                                "off_categories_en": product.get(
                                    "categories_en",
                                    "",
                                ),
                                "off_categories_tags": product.get(
                                    "categories_tags",
                                    "",
                                ),
                                "off_match_status": "barcode_match",
                            }
                        )
                    else:
                        row.update(
                            {
                                "off_generic_name": "",
                                "off_product_name": "",
                                "off_quantity": "",
                                "off_categories_en": "",
                                "off_categories_tags": "",
                                "off_match_status": "barcode_not_found",
                            }
                        )
                    _enriched_product_row(row, product)
                    products_writer.writerow(row)
                    normalized_row = _normalized_product_price_row(row, product)
                    if normalized_row is not None:
                        price_writer.writerow(normalized_row)
                        price_rows_written += 1

        price_temp.replace(prices_path)
        products_temp.replace(products_path)
    finally:
        price_temp.unlink(missing_ok=True)
        products_temp.unlink(missing_ok=True)
    return price_rows_written, products_enriched


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Enrich EUR grocery price rows with Open Food Facts product metadata "
            "matched by barcode."
        )
    )
    parser.add_argument("--openfoodfacts", type=Path, default=DEFAULT_OPENFOODFACTS)
    parser.add_argument("--prices", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--products", type=Path, default=DEFAULT_PRODUCTS_OUTPUT)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    args = parser.parse_args(argv)
    rows, products_enriched = enrich_grocery_prices(
        args.openfoodfacts,
        args.prices,
        args.products,
        args.index,
    )
    print(
        f"Enriched {products_enriched:,} product prices across "
        f"{rows:,} grocery price rows."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
