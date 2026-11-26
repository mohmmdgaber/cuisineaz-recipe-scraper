from __future__ import annotations

import json
import re
from datetime import date
from html.parser import HTMLParser
from typing import Any, Iterator

from cuisineaz_config import NUTRITION_FIELDS


class _JsonLdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self._inside_jsonld = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        attributes = dict(attrs)
        script_type = (attributes.get("type") or "").split(";", 1)[0].strip().lower()
        if script_type == "application/ld+json":
            self._inside_jsonld = True
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._inside_jsonld:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._inside_jsonld:
            self.blocks.append("".join(self._parts))
            self._parts = []
            self._inside_jsonld = False


def _walk_json_objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from _walk_json_objects(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_json_objects(nested)


def _is_recipe(value: dict[str, Any]) -> bool:
    recipe_types = value.get("@type", [])
    if isinstance(recipe_types, str):
        recipe_types = [recipe_types]
    return any(
        str(recipe_type).rstrip("/").rsplit("/", 1)[-1] == "Recipe"
        for recipe_type in recipe_types
    )


def _author_names(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text and text.lower() != "not set" else []
    if isinstance(value, list):
        names = [name for item in value for name in _author_names(item)]
        return list(dict.fromkeys(names))
    if isinstance(value, dict):
        if value.get("name"):
            return _author_names(value["name"])
        return _author_names(value.get("author"))
    return []


def _string_values(value: Any) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = [name for item in value for name in _string_values(item)]
    elif isinstance(value, dict):
        values = _string_values(value.get("@list", value.get("name", [])))
    else:
        return []
    return list(
        dict.fromkeys(
            item.strip()
            for item in values
            if item.strip() and item.strip().lower() != "not set"
        )
    )


def _keyword_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return _string_values(re.split(r"[,;]", value))
    return _string_values(value)


def _metadata_text(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        return "" if text.lower() == "not set" else text
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(text for item in value if (text := _metadata_text(item)))
    if isinstance(value, dict):
        return _metadata_text(
            value.get("@value", value.get("value", value.get("name", "")))
        )
    return ""


def _instruction_texts(value: Any) -> list[str]:
    if isinstance(value, str):
        text = _metadata_text(value)
        return [text] if text else []
    if isinstance(value, list):
        return [text for item in value for text in _instruction_texts(item)]
    if isinstance(value, dict):
        if value.get("text"):
            return _instruction_texts(value["text"])
        steps = value.get("itemListElement", value.get("steps"))
        if steps is not None:
            return _instruction_texts(steps)
        return _instruction_texts(value.get("name", ""))
    return []


def parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10].replace("/", "-"))
    except ValueError:
        return None


def extract_recipe_metadata(
    html: str,
) -> tuple[list[dict[str, str]], int, int]:
    parser = _JsonLdParser()
    parser.feed(html)

    records: list[dict[str, str]] = []
    malformed_blocks = 0
    missing_date_count = 0
    seen: set[tuple[str, ...]] = set()
    for block in parser.blocks:
        if not block.strip():
            continue
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            malformed_blocks += 1
            continue

        for item in _walk_json_objects(data):
            if not _is_recipe(item):
                continue
            published = parse_iso_date(item.get("datePublished"))
            if published is None:
                missing_date_count += 1
                continue
            modified = parse_iso_date(item.get("dateModified"))
            ingredients = item.get("recipeIngredient", [])
            if isinstance(ingredients, str):
                ingredients = [ingredients]
            elif isinstance(ingredients, dict):
                ingredients = ingredients.get("@list", [])
                if isinstance(ingredients, str):
                    ingredients = [ingredients]
            if not isinstance(ingredients, list):
                ingredients = []

            nutrition = item.get("nutrition")
            if not isinstance(nutrition, dict):
                nutrition = {}
            record = {
                "title": _metadata_text(item.get("name")),
                "author": "; ".join(_author_names(item.get("author"))),
                "date_published": published.isoformat(),
                "date_modified": modified.isoformat() if modified else "",
                "categories": json.dumps(
                    _string_values(item.get("recipeCategory")),
                    ensure_ascii=False,
                ),
                "tags": json.dumps(
                    _keyword_values(item.get("keywords")),
                    ensure_ascii=False,
                ),
                "ingredients": json.dumps(ingredients, ensure_ascii=False),
                "description": _metadata_text(item.get("description")),
                "prep_time": _metadata_text(item.get("prepTime")),
                "cook_time": _metadata_text(item.get("cookTime")),
                "total_time": _metadata_text(item.get("totalTime")),
                "recipe_yield": "; ".join(_string_values(item.get("recipeYield"))),
                "recipe_cuisine": "; ".join(_string_values(item.get("recipeCuisine"))),
                "instructions": json.dumps(
                    _instruction_texts(item.get("recipeInstructions")),
                    ensure_ascii=False,
                ),
                **{
                    field: _metadata_text(nutrition.get(schema_field))
                    for field, schema_field in NUTRITION_FIELDS.items()
                },
                "nutrition_facts": json.dumps(nutrition, ensure_ascii=False),
            }
            key = tuple(record.values())
            if key not in seen:
                seen.add(key)
                records.append(record)
    return records, malformed_blocks, missing_date_count
