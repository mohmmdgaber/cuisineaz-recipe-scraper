from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.robotparser import RobotFileParser
from unittest.mock import patch

from cuisineaz_recipe_parser import extract_recipe_metadata
from cuisineaz_translation import TranslationWriter, translate_record
import scrape_cuisineaz_metadata as scraper
from scrape_cuisineaz_metadata import (
    _parse_args,
    _pending_records_for_date_range,
    discover_recipe_urls,
)
from cuisineaz_config import FIELDS, TRANSLATION_FIELDS, URL_INVENTORY_FIELDS


class _StubFetcher:
    def __init__(self, documents: dict[str, bytes]) -> None:
        self.documents = documents

    def get(self, url: str) -> bytes:
        return self.documents[url]


class _StubTranslator:
    def translate(self, text: str) -> str:
        return f"EN:{text}"


class _StubScrapeFetcher:
    def __init__(self, _delay_seconds: float) -> None:
        pass

    def get(self, _url: str) -> bytes:
        return b"""<script type="application/ld+json">
        {"@type":"Recipe","name":"Soupe","datePublished":"2026-01-01"}
        </script>"""


class CuisineAZMetadataTests(unittest.TestCase):
    def test_defaults_to_all_sitemap_dates_and_one_second_pacing(self) -> None:
        args = _parse_args([])

        self.assertEqual(args.start_date, date.min)
        self.assertEqual(args.end_date, date.max)
        self.assertEqual(args.delay_seconds, 1.0)
        self.assertEqual(args.output.parent.name, "scrapped")
        self.assertEqual(args.output.name, "cuisineaz_recipe_metadata.csv")

    def test_scrapes_each_sitemap_year_to_its_own_metadata_and_translation_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            urls_path = root / "urls.csv"
            records = [
                {
                    "url": "https://www.cuisineaz.com/recettes/2018.aspx",
                    "sitemap_lastmod": "2018-04-01",
                    "sitemap_url": "sitemap.xml",
                    "scraped": "yes",
                    "scrape_status": "matched",
                },
                {
                    "url": "https://www.cuisineaz.com/recettes/2022.aspx",
                    "sitemap_lastmod": "2022-05-01",
                    "sitemap_url": "sitemap.xml",
                    "scraped": "no",
                    "scrape_status": "",
                },
                {
                    "url": "https://www.cuisineaz.com/recettes/2023.aspx",
                    "sitemap_lastmod": "2023-06-01",
                    "sitemap_url": "sitemap.xml",
                    "scraped": "no",
                    "scrape_status": "",
                },
            ]
            with urls_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=URL_INVENTORY_FIELDS)
                writer.writeheader()
                writer.writerows(records)

            robots = RobotFileParser()
            robots.parse(["User-agent: *", "Allow: /"])
            metadata_base = root / "scrapped" / "metadata.csv"
            translation_base = root / "scrapped" / "english.csv"
            options = [
                "--start-date",
                "2022-01-01",
                "--end-date",
                "2023-12-31",
                "--urls-input",
                str(urls_path),
                "--output",
                str(metadata_base),
                "--translation-output",
                str(translation_base),
                "--confirm-large-scan",
            ]
            with (
                patch.object(scraper, "_Fetcher", _StubScrapeFetcher),
                patch.object(scraper, "_load_robots", return_value=robots),
                patch.object(scraper, "LocalTranslator", _StubTranslator),
            ):
                result = scraper.main(options)
                resume_result = scraper.main([*options, "--resume"])

            self.assertEqual(result, 0)
            self.assertEqual(resume_result, 0)
            for year in (2022, 2023):
                metadata_path = root / "scrapped" / f"metadata_{year}.csv"
                translation_path = root / "scrapped" / f"english_{year}.csv"
                with metadata_path.open(newline="", encoding="utf-8") as file:
                    metadata_rows = list(csv.DictReader(file))
                with translation_path.open(newline="", encoding="utf-8") as file:
                    translated_rows = list(csv.DictReader(file))
                self.assertEqual(len(metadata_rows), 1)
                self.assertEqual(len(translated_rows), 1)
                metadata_row = metadata_rows[0]
                translated_row = translated_rows[0]
                self.assertEqual(metadata_row["sitemap_lastmod"][:4], str(year))
                self.assertEqual(translated_row["title"], "EN:Soupe")

    def test_existing_other_year_outputs_do_not_block_selected_year(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output_dir = root / "scrapped"
            output_dir.mkdir()
            metadata_2019 = output_dir / "metadata_2019.csv"
            translation_2019 = output_dir / "english_2019.csv"
            for path, fields in (
                (metadata_2019, FIELDS),
                (translation_2019, TRANSLATION_FIELDS),
            ):
                with path.open("w", newline="", encoding="utf-8") as file:
                    csv.writer(file).writerow(fields)

            urls_path = root / "urls.csv"
            with urls_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=URL_INVENTORY_FIELDS)
                writer.writeheader()
                writer.writerow(
                    {
                        "url": "https://www.cuisineaz.com/recettes/2018.aspx",
                        "sitemap_lastmod": "2018-04-01",
                        "sitemap_url": "sitemap.xml",
                        "scraped": "no",
                        "scrape_status": "",
                    }
                )

            robots = RobotFileParser()
            robots.parse(["User-agent: *", "Allow: /"])
            options = [
                "--start-date",
                "2018-01-01",
                "--end-date",
                "2018-12-31",
                "--urls-input",
                str(urls_path),
                "--output",
                str(output_dir / "metadata.csv"),
                "--translation-output",
                str(output_dir / "english.csv"),
                "--confirm-large-scan",
            ]
            with (
                patch.object(scraper, "_Fetcher", _StubScrapeFetcher),
                patch.object(scraper, "_load_robots", return_value=robots),
                patch.object(scraper, "LocalTranslator", _StubTranslator),
            ):
                result = scraper.main(options)

            self.assertEqual(result, 0)
            self.assertTrue((output_dir / "metadata_2018.csv").exists())
            self.assertTrue((output_dir / "english_2018.csv").exists())
            self.assertEqual(metadata_2019.read_text(encoding="utf-8").count("\n"), 1)
            self.assertEqual(translation_2019.read_text(encoding="utf-8").count("\n"), 1)

    def test_date_range_selects_urls_by_inclusive_sitemap_lastmod(self) -> None:
        records = [
            {
                "url": "outside",
                "sitemap_lastmod": "2023-12-31",
                "scraped": "no",
                "scrape_status": "",
            },
            {
                "url": "start",
                "sitemap_lastmod": "2024-01-01",
                "date_published": "1990-01-01",
                "scraped": "no",
                "scrape_status": "",
            },
            {
                "url": "done",
                "sitemap_lastmod": "2024-01-02",
                "scraped": "yes",
                "scrape_status": "matched",
            },
            {
                "url": "blocked",
                "sitemap_lastmod": "2024-01-02",
                "scraped": "no",
                "scrape_status": "robots_disallowed",
            },
            {
                "url": "end",
                "sitemap_lastmod": "2024-01-03T12:00:00+01:00",
                "scraped": "no",
                "scrape_status": "",
            },
            {
                "url": "undated",
                "sitemap_lastmod": "",
                "scraped": "no",
                "scrape_status": "",
            },
        ]

        pending, missing_dates = _pending_records_for_date_range(
            records,
            date(2024, 1, 1),
            date(2024, 1, 3),
        )

        self.assertEqual([record["url"] for record in pending], ["start", "end"])
        self.assertEqual(missing_dates, 1)

    def test_translates_french_fields_without_changing_author_or_dates(self) -> None:
        translated = translate_record(
            {
                "title": "Tarte aux pommes",
                "author": "Élodie",
                "date_published": "2024-05-01",
                "ingredients": json.dumps(["pommes", "sucre"], ensure_ascii=False),
                "instructions": json.dumps(["Mélanger."], ensure_ascii=False),
            },
            _StubTranslator().translate,
        )

        self.assertEqual(translated["title"], "EN:Tarte aux pommes")
        self.assertEqual(translated["author"], "Élodie")
        self.assertEqual(translated["date_published"], "2024-05-01")
        self.assertEqual(
            json.loads(translated["ingredients"]),
            ["EN:pommes", "EN:sucre"],
        )
        self.assertEqual(
            json.loads(translated["instructions"]),
            ["EN:Mélanger."],
        )

    def test_translation_writer_outputs_separate_english_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "translated.csv"
            writer = TranslationWriter(
                output_path,
                _StubTranslator().translate,
                resume=False,
            )
            writer.submit({"url": "https://example.test/recipe", "title": "Bonjour"})
            writer.close()

            with output_path.open(newline="", encoding="utf-8") as output_file:
                row = next(csv.DictReader(output_file))

        self.assertEqual(row["title"], "EN:Bonjour")
        self.assertEqual(row["translation_language"], "en")

    def test_extracts_recipe_jsonld_fields_and_nested_instructions(self) -> None:
        html = """
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@graph": [{
            "@type": "Recipe",
            "name": "Escargot Butter",
            "author": {"@type": "Person", "name": "Laurène"},
            "datePublished": "2026-11-26T16:30:08+01:00",
            "dateModified": "2026-11-26T17:00:00+01:00",
            "recipeCategory": "Butter",
            "keywords": "Butter, Parsley; Holiday",
            "recipeIngredient": ["125 g butter", "2 cloves garlic"],
            "prepTime": "PT10M",
            "recipeYield": "4",
            "recipeInstructions": [{
              "@type": "HowToSection",
              "name": "Mix",
              "itemListElement": [{
                "@type": "HowToStep",
                "text": "Mix the ingredients."
              }]
            }],
            "nutrition": {
              "@type": "NutritionInformation",
              "calories": "633",
              "proteinContent": "1.4"
            }
          }]
        }
        </script>
        """

        recipes, malformed, missing_dates = extract_recipe_metadata(html)

        self.assertEqual((malformed, missing_dates), (0, 0))
        self.assertEqual(len(recipes), 1)
        recipe = recipes[0]
        self.assertEqual(recipe["title"], "Escargot Butter")
        self.assertEqual(recipe["author"], "Laurène")
        self.assertEqual(recipe["date_published"], "2026-11-26")
        self.assertEqual(recipe["date_modified"], "2026-11-26")
        self.assertEqual(recipe["prep_time"], "PT10M")
        self.assertEqual(recipe["calories"], "633")
        self.assertEqual(recipe["protein_content"], "1.4")
        self.assertIn("Mix the ingredients.", recipe["instructions"])

    def test_counts_malformed_and_missing_publication_dates(self) -> None:
        html = """
        <script type="application/ld+json">{bad json}</script>
        <script type="application/ld+json">
        {"@type":"Recipe","name":"Undated recipe"}
        </script>
        """

        recipes, malformed, missing_dates = extract_recipe_metadata(html)

        self.assertEqual(recipes, [])
        self.assertEqual(malformed, 1)
        self.assertEqual(missing_dates, 1)

    def test_discovery_only_reads_recipe_sitemaps_and_marks_blocked_pages(self) -> None:
        index_url = "https://www.cuisineaz.com/xml/sitemap.xml"
        recipe_sitemap = (
            "https://www.cuisineaz.com/xml/sitemap-cuisineaz-recette-1.xml"
        )
        other_sitemap = "https://www.cuisineaz.com/xml/sitemap-cuisineaz-article-1.xml"
        documents = {
            index_url: f"""<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <sitemap><loc>{recipe_sitemap}</loc></sitemap>
              <sitemap><loc>{other_sitemap}</loc></sitemap>
            </sitemapindex>""".encode(),
            recipe_sitemap: b"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <url><loc>https://www.cuisineaz.com/recettes/allowed-1.aspx</loc>
                <lastmod>2026-11-26</lastmod></url>
              <url><loc>https://www.cuisineaz.com/recettes/recette-123.aspx</loc>
                <lastmod>2020-01-01</lastmod></url>
            </urlset>""",
        }
        robots = RobotFileParser("https://www.cuisineaz.com/robots.txt")
        robots.parse(
            [
                "User-agent: *",
                "Disallow: /recettes/recette-*",
            ]
        )

        records = discover_recipe_urls(_StubFetcher(documents), robots)

        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["scrape_status"], "")
        self.assertEqual(records[1]["scrape_status"], "robots_disallowed")


if __name__ == "__main__":
    unittest.main()
