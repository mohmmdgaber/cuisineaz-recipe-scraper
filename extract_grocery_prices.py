from __future__ import annotations

import argparse
import csv
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Sequence


ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
DEFAULT_INPUT = PROJECT_ROOT / "prices.jsonl"
DEFAULT_OUTPUT = PROJECT_ROOT / "grocery_prices_eur.csv"
DEFAULT_PRODUCTS_OUTPUT = PROJECT_ROOT / "grocery_products_eur.csv"
PRICE_UNITS = {
    "KILOGRAM": ("kg", Decimal("1")),
    "LITER": ("l", Decimal("1")),
    "UNIT": ("piece", Decimal("1")),
}
PACKAGE_UNITS = {
    "kg": ("g", Decimal("1000"), "EUR/kg"),
    "g": ("g", Decimal("1"), "EUR/kg"),
    "l": ("ml", Decimal("1000"), "EUR/l"),
    "cl": ("ml", Decimal("10"), "EUR/l"),
    "ml": ("ml", Decimal("1"), "EUR/l"),
}
PACKAGE_SIZE_PATTERN = re.compile(
    r"(?<![\w.])(?:(?P<count>\d+)\s*[x×]\s*)?"
    r"(?P<amount>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>kg|g|ml|cl|l)(?![a-z])",
    re.IGNORECASE,
)
OUTPUT_FIELDS = (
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
)
PRODUCT_OUTPUT_FIELDS = (
    "source_id",
    "product_id",
    "product_code",
    "product_name",
    "price",
    "currency",
    "price_is_discounted",
    "price_without_discount",
    "discount_type",
    "date",
    "location_osm_id",
    "location_osm_type",
    "receipt_quantity",
    "package_size_text",
    "package_amount",
    "package_unit",
    "unit_price",
    "unit_price_unit",
    "normalization_status",
)


def _category_title(tag: str) -> str:
    title = tag.split(":", 1)[-1].replace("-", " ").replace("_", " ").strip()
    return title[:1].upper() + title[1:]


def _package_size(product_name: str) -> tuple[str, str, str, str]:
    matches = list(PACKAGE_SIZE_PATTERN.finditer(product_name))
    if not matches:
        return "", "", "", "missing_package_size"

    quantities: dict[tuple[str, Decimal], str] = {}
    for match in matches:
        unit = match.group("unit").lower()
        package_unit, multiplier, _ = PACKAGE_UNITS[unit]
        try:
            amount = Decimal(match.group("amount").replace(",", "."))
        except InvalidOperation as error:
            raise ValueError(f"Invalid package size in {product_name!r}.") from error
        if not amount.is_finite() or amount <= 0:
            return "", "", "", "invalid_package_size"
        count = int(match.group("count") or "1")
        amount *= multiplier * count
        quantities[(package_unit, amount)] = match.group(0)

    if len(quantities) != 1:
        return "", "", "", "ambiguous_package_size"

    (package_unit, amount), matched_text = next(iter(quantities.items()))
    return format(amount.normalize(), "f"), package_unit, matched_text, "parsed_product_name"


def _product_price_title(product_name: str) -> str:
    without_size = PACKAGE_SIZE_PATTERN.sub(" ", product_name)
    without_punctuation = re.sub(r"[\(\)\[\],;:]+", " ", without_size)
    return re.sub(r"\s+", " ", without_punctuation).strip(" .-_")


def extract_grocery_prices(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
) -> int:
    """Export EUR categories and selected products with normalized package sizes."""
    temporary_path = output_path.with_name(f".{output_path.name}.tmp")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    row_count = 0
    try:
        with (
            input_path.open("r", encoding="utf-8") as input_file,
            temporary_path.open("w", newline="", encoding="utf-8") as output_file,
        ):
            writer = csv.DictWriter(output_file, fieldnames=OUTPUT_FIELDS)
            writer.writeheader()
            for line_number, line in enumerate(input_file, start=1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid JSON in {input_path}, line {line_number}."
                    ) from error
                if record.get("currency") != "EUR":
                    continue

                record_type = record.get("type")
                if record_type == "CATEGORY":
                    category_tag = record.get("category_tag")
                    if not category_tag:
                        raise ValueError(
                            f"Missing category_tag in {input_path}, "
                            f"line {line_number}."
                        )
                    title = _category_title(category_tag)
                    price_per = record.get("price_per")
                    if price_per not in PRICE_UNITS:
                        raise ValueError(
                            f"Unsupported price_per value {price_per!r} in "
                            f"{input_path}, line {line_number}."
                        )
                    unit, amount = PRICE_UNITS[price_per]
                elif record_type == "PRODUCT":
                    product_name = str(record.get("product_name") or "").strip()
                    package_amount, package_unit, _, normalization_status = (
                        _package_size(product_name)
                    )
                    title = _product_price_title(product_name)
                    if normalization_status != "parsed_product_name" or not title:
                        continue
                    price_per = "KILOGRAM" if package_unit == "g" else "LITER"
                    unit, amount = PRICE_UNITS[price_per]
                else:
                    continue

                try:
                    price = Decimal(str(record.get("price", "")))
                except InvalidOperation as error:
                    raise ValueError(
                        f"Invalid price in {input_path}, line {line_number}."
                    ) from error
                if not price.is_finite() or price < 0:
                    raise ValueError(
                        f"Expected a non-negative price in {input_path}, "
                        f"line {line_number}."
                    )
                if record_type == "PRODUCT":
                    price = (
                        price
                        * Decimal("1000")
                        / Decimal(package_amount)
                    ).quantize(Decimal("0.000001"))
                writer.writerow(
                    {
                        "source_id": record.get("id", ""),
                        "source_type": record_type,
                        "product_code": record.get("product_code", ""),
                        "title": title,
                        "amount": format(amount, "f"),
                        "amount_unit": unit,
                        "price": format(price, "f"),
                        "currency": "EUR",
                        "price_per": price_per,
                        "date": record.get("date", ""),
                        "location_osm_id": record.get("location_osm_id", ""),
                        "location_osm_type": record.get("location_osm_type", ""),
                    }
                )
                row_count += 1
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return row_count


def extract_grocery_products(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_PRODUCTS_OUTPUT,
) -> int:
    """Export all EUR PRODUCT observations, normalizing clear package sizes."""
    temporary_path = output_path.with_name(f".{output_path.name}.tmp")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    row_count = 0
    try:
        with (
            input_path.open("r", encoding="utf-8") as input_file,
            temporary_path.open("w", newline="", encoding="utf-8") as output_file,
        ):
            writer = csv.DictWriter(
                output_file,
                fieldnames=PRODUCT_OUTPUT_FIELDS,
            )
            writer.writeheader()
            for line_number, line in enumerate(input_file, start=1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid JSON in {input_path}, line {line_number}."
                    ) from error
                if record.get("type") != "PRODUCT" or record.get("currency") != "EUR":
                    continue

                try:
                    price = Decimal(str(record.get("price", "")))
                except InvalidOperation as error:
                    raise ValueError(
                        f"Invalid EUR product price in {input_path}, "
                        f"line {line_number}."
                    ) from error
                if not price.is_finite() or price < 0:
                    raise ValueError(
                        f"Expected a non-negative EUR product price in "
                        f"{input_path}, line {line_number}."
                    )

                product_name = str(record.get("product_name") or "").strip()
                package_amount, package_unit, size_text, normalization_status = (
                    _package_size(product_name)
                )
                unit_price = ""
                unit_price_unit = ""
                if package_amount:
                    amount_value = Decimal(package_amount)
                    unit_price = format(
                        (price * Decimal("1000") / amount_value).quantize(
                            Decimal("0.000001")
                        ),
                        "f",
                    )
                    unit_price_unit = (
                        "EUR/kg" if package_unit == "g" else "EUR/l"
                    )

                writer.writerow(
                    {
                        "source_id": record.get("id", ""),
                        "product_id": record.get("product_id", ""),
                        "product_code": record.get("product_code", ""),
                        "product_name": product_name,
                        "price": format(price, "f"),
                        "currency": "EUR",
                        "price_is_discounted": record.get(
                            "price_is_discounted", ""
                        ),
                        "price_without_discount": record.get(
                            "price_without_discount", ""
                        ),
                        "discount_type": record.get("discount_type", ""),
                        "date": record.get("date", ""),
                        "location_osm_id": record.get("location_osm_id", ""),
                        "location_osm_type": record.get(
                            "location_osm_type", ""
                        ),
                        "receipt_quantity": record.get("receipt_quantity", ""),
                        "package_size_text": size_text,
                        "package_amount": package_amount,
                        "package_unit": package_unit,
                        "unit_price": unit_price,
                        "unit_price_unit": unit_price_unit,
                        "normalization_status": normalization_status,
                    }
                )
                row_count += 1
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return row_count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Extract EUR category and product prices without converting currencies."
        )
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--products-output",
        type=Path,
        default=DEFAULT_PRODUCTS_OUTPUT,
    )
    args = parser.parse_args(argv)
    if args.output.resolve() == args.products_output.resolve():
        parser.error("--output and --products-output must be different files")
    row_count = extract_grocery_prices(args.input, args.output)
    product_count = extract_grocery_products(args.input, args.products_output)
    print(f"Wrote {row_count:,} category price rows to {args.output.resolve()}.")
    print(
        f"Wrote {product_count:,} EUR product rows to "
        f"{args.products_output.resolve()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
