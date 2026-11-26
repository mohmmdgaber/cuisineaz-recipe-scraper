from __future__ import annotations

from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SCRAPPED_DIR = ROOT / "scrapped"
ROBOTS_URL = "https://www.cuisineaz.com/robots.txt"
SITEMAP_INDEX_URL = "https://www.cuisineaz.com/xml/sitemap.xml"
DEFAULT_URLS_INPUT = ROOT / "cuisineaz_recipe_urls.csv"
DEFAULT_START_DATE = date.min
DEFAULT_END_DATE = date.max
DEFAULT_METADATA_OUTPUT = SCRAPPED_DIR / "cuisineaz_recipe_metadata.csv"
DEFAULT_TRANSLATION_OUTPUT = SCRAPPED_DIR / "cuisineaz_recipe_metadata_english.csv"
DEFAULT_DELAY_SECONDS = 1.0
USER_AGENT = "AcademicRecipeMetadataResearch/1.0"

URL_INVENTORY_FIELDS = (
    "url",
    "sitemap_lastmod",
    "sitemap_url",
    "scraped",
    "scrape_status",
)
NUTRITION_FIELDS = {
    "calories": "calories",
    "fat_content": "fatContent",
    "saturated_fat_content": "saturatedFatContent",
    "trans_fat_content": "transFatContent",
    "cholesterol_content": "cholesterolContent",
    "sodium_content": "sodiumContent",
    "carbohydrate_content": "carbohydrateContent",
    "fiber_content": "fiberContent",
    "sugar_content": "sugarContent",
    "protein_content": "proteinContent",
    "serving_size": "servingSize",
}
FIELDS = (
    "url",
    "sitemap_lastmod",
    "title",
    "author",
    "date_published",
    "date_modified",
    "categories",
    "tags",
    "ingredients",
    "description",
    "prep_time",
    "cook_time",
    "total_time",
    "recipe_yield",
    "recipe_cuisine",
    "instructions",
    *NUTRITION_FIELDS,
    "nutrition_facts",
    "status",
    "details",
)
TRANSLATION_FIELDS = (*FIELDS, "translation_language")
TRANSLATABLE_TEXT_FIELDS = (
    "title",
    "categories",
    "tags",
    "ingredients",
    "description",
    "recipe_yield",
    "recipe_cuisine",
    "instructions",
)
JSON_TEXT_FIELDS = {"categories", "tags", "ingredients", "instructions"}
COMPLETED_STATUSES = {
    "matched",
    "outside_date_range",
    "missing_date",
    "no_recipe_jsonld",
    "malformed_jsonld",
}
