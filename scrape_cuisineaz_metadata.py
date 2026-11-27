from __future__ import annotations

import argparse
import atexit
import csv
import re
import time
import warnings
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator, Sequence, TextIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from cuisineaz_config import (
    COMPLETED_STATUSES,
    DEFAULT_DELAY_SECONDS,
    DEFAULT_END_DATE,
    DEFAULT_METADATA_OUTPUT,
    DEFAULT_START_DATE,
    DEFAULT_TRANSLATION_OUTPUT,
    DEFAULT_URLS_INPUT,
    FIELDS,
    ROBOTS_URL,
    SITEMAP_INDEX_URL,
    TRANSLATION_FIELDS,
    URL_INVENTORY_FIELDS,
    USER_AGENT,
)
from cuisineaz_recipe_parser import extract_recipe_metadata, parse_iso_date
from cuisineaz_translation import (
    LocalTranslator,
    TranslationWriter,
    install_translation_model,
    untranslated_metadata_rows,
)


def _validate_cuisineaz_url(url: str, *, recipe: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {
        "cuisineaz.com",
        "www.cuisineaz.com",
    }:
        raise ValueError(f"Refusing a URL outside cuisineaz.com: {url}")
    if recipe and not parsed.path.startswith("/recettes/"):
        raise ValueError(f"Not a CuisineAZ recipe URL: {url}")


class _Fetcher:
    def __init__(self, delay_seconds: float) -> None:
        if delay_seconds <= 0:
            raise ValueError("delay_seconds must be greater than zero")
        self.delay_seconds = delay_seconds
        self.last_request_at: float | None = None

    @staticmethod
    def _is_access_challenge(body: bytes) -> bool:
        preview = body[:5000].decode("utf-8", errors="replace").lower()
        return any(
            marker in preview
            for marker in ("just a moment", "cf-chl-", "challenge-platform")
        )

    def get(self, url: str) -> bytes:
        _validate_cuisineaz_url(url)
        if self.last_request_at is not None:
            elapsed = time.monotonic() - self.last_request_at
            if elapsed < self.delay_seconds:
                time.sleep(self.delay_seconds - elapsed)

        request = Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/xml,text/html,*/*",
            },
        )
        self.last_request_at = time.monotonic()
        try:
            with urlopen(request, timeout=30) as response:
                body = response.read()
                if self._is_access_challenge(body):
                    raise RuntimeError(
                        f"CuisineAZ returned an access challenge for {url}. "
                        "The run stopped without attempting to bypass it."
                    )
                return body
        except HTTPError as error:
            body = error.read(5000)
            if error.code == 403 and self._is_access_challenge(body):
                raise RuntimeError(
                    f"CuisineAZ returned an access challenge for {url}. "
                    "The run stopped without attempting to bypass it."
                ) from error
            raise RuntimeError(
                f"Request to {url} failed with HTTP {error.code}; "
                "the run stopped without attempting to bypass the response."
            ) from error
        except URLError as error:
            raise RuntimeError(f"Could not retrieve {url}: {error.reason}") from error


class _SeleniumFetcher:
    def __init__(self, delay_seconds: float) -> None:
        if delay_seconds <= 0:
            raise ValueError("delay_seconds must be greater than zero")
        try:
            from selenium import webdriver
            from selenium.common.exceptions import WebDriverException
            from selenium.webdriver.common.by import By
        except ImportError as error:
            raise RuntimeError(
                "Selenium mode requires the selenium package. Install the project "
                "requirements before using --selenium."
            ) from error

        self._by = By
        self._webdriver_exception = WebDriverException
        self.delay_seconds = delay_seconds
        self.last_request_at: float | None = None
        self._closed = False
        options = webdriver.ChromeOptions()
        options.add_argument(f"--user-agent={USER_AGENT}")
        self.driver = webdriver.Chrome(options=options)
        self.driver.set_page_load_timeout(30)
        atexit.register(self.close)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self.driver.quit()

    def get(self, url: str) -> bytes:
        _validate_cuisineaz_url(url)
        if self.last_request_at is not None:
            elapsed = time.monotonic() - self.last_request_at
            if elapsed < self.delay_seconds:
                time.sleep(self.delay_seconds - elapsed)

        self.last_request_at = time.monotonic()
        try:
            self.driver.get(url)
        except self._webdriver_exception as error:
            raise RuntimeError(f"Browser navigation failed for {url}: {error}") from error

        if url == ROBOTS_URL:
            body = self.driver.find_element(self._by.TAG_NAME, "body").text
            return body.encode("utf-8")

        page_source = self.driver.page_source
        if (
            "just a moment" in self.driver.title.lower()
            or _Fetcher._is_access_challenge(page_source.encode("utf-8"))
        ):
            raise RuntimeError(
                f"CuisineAZ returned an access challenge for {url}. "
                "The run stopped without attempting to bypass it."
            )
        return page_source.encode("utf-8")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _load_robots(fetcher: _Fetcher | _SeleniumFetcher) -> RobotFileParser:
    robots_text = fetcher.get(ROBOTS_URL).decode("utf-8", errors="replace")
    parser = RobotFileParser(ROBOTS_URL)
    parser.parse(robots_text.splitlines())
    return parser


def _allowed_by_robots(robot_parser: RobotFileParser, url: str) -> bool:
    return robot_parser.can_fetch(USER_AGENT, url)


def discover_recipe_urls(
    fetcher: _Fetcher | _SeleniumFetcher,
    robot_parser: RobotFileParser,
) -> list[dict[str, str]]:
    if not _allowed_by_robots(robot_parser, SITEMAP_INDEX_URL):
        raise PermissionError(f"robots.txt disallows the sitemap index: {SITEMAP_INDEX_URL}")

    sitemap_index = ElementTree.fromstring(fetcher.get(SITEMAP_INDEX_URL))
    if _local_name(sitemap_index.tag) != "sitemapindex":
        raise ValueError(f"Expected a sitemap index at {SITEMAP_INDEX_URL}")

    recipe_sitemaps: list[str] = []
    for sitemap in sitemap_index:
        if _local_name(sitemap.tag) != "sitemap":
            continue
        location = next(
            (
                child.text.strip()
                for child in sitemap
                if _local_name(child.tag) == "loc" and child.text
            ),
            None,
        )
        if not location:
            continue
        _validate_cuisineaz_url(location)
        filename = urlparse(location).path.rsplit("/", 1)[-1]
        if not re.fullmatch(
            r"sitemap-cuisineaz-recette-\d+\.xml",
            filename,
            flags=re.IGNORECASE,
        ):
            continue
        if not _allowed_by_robots(robot_parser, location):
            raise PermissionError(f"robots.txt disallows recipe sitemap: {location}")
        recipe_sitemaps.append(location)

    if not recipe_sitemaps:
        raise ValueError("The sitemap index did not contain recipe sitemaps")

    recipes: dict[str, dict[str, str]] = {}
    for sitemap_url in recipe_sitemaps:
        sitemap_root = ElementTree.fromstring(fetcher.get(sitemap_url))
        if _local_name(sitemap_root.tag) != "urlset":
            raise ValueError(f"Expected a URL set in {sitemap_url}")

        for entry in sitemap_root:
            if _local_name(entry.tag) != "url":
                continue
            location = ""
            lastmod = ""
            for child in entry:
                if _local_name(child.tag) == "loc" and child.text:
                    location = child.text.strip()
                elif _local_name(child.tag) == "lastmod" and child.text:
                    lastmod = child.text.strip()
            if not location:
                continue

            _validate_cuisineaz_url(location, recipe=True)
            recipes.setdefault(
                location,
                {
                    "url": location,
                    "sitemap_lastmod": lastmod,
                    "sitemap_url": sitemap_url,
                    "scraped": "no",
                    "scrape_status": (
                        "" if _allowed_by_robots(robot_parser, location) else "robots_disallowed"
                    ),
                },
            )

    return list(recipes.values())


def _load_url_inventory(input_path: Path) -> list[dict[str, str]]:
    if not input_path.exists():
        return []
    records: list[dict[str, str]] = []
    seen: set[str] = set()
    with input_path.open("r", newline="", encoding="utf-8") as input_file:
        reader = csv.DictReader(input_file)
        if reader.fieldnames != list(URL_INVENTORY_FIELDS):
            raise ValueError(
                f"{input_path} must have these columns in order: "
                f"{', '.join(URL_INVENTORY_FIELDS)}"
            )
        for line_number, row in enumerate(reader, start=2):
            url = (row.get("url") or "").strip()
            if not url:
                continue
            _validate_cuisineaz_url(url, recipe=True)
            if url in seen:
                continue
            seen.add(url)
            scraped = (row.get("scraped") or "no").strip().lower()
            if scraped not in {"yes", "no"}:
                raise ValueError(
                    f"Invalid scraped value on inventory row {line_number}: {scraped!r}"
                )
            records.append(
                {
                    "url": url,
                    "sitemap_lastmod": (row.get("sitemap_lastmod") or "").strip(),
                    "sitemap_url": (row.get("sitemap_url") or "").strip(),
                    "scraped": scraped,
                    "scrape_status": (row.get("scrape_status") or "").strip(),
                }
            )
    return records


def _write_url_inventory(
    records: Sequence[dict[str, str]],
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(output_path.name + ".tmp")
    with temporary_path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=URL_INVENTORY_FIELDS)
        writer.writeheader()
        writer.writerows(records)
    temporary_path.replace(output_path)


def _refresh_inventory(
    fresh_records: Sequence[dict[str, str]],
    existing_records: Sequence[dict[str, str]],
    robot_parser: RobotFileParser,
) -> list[dict[str, str]]:
    existing_by_url = {record["url"]: record for record in existing_records}
    refreshed: list[dict[str, str]] = []
    for fresh in fresh_records:
        record = dict(fresh)
        previous = existing_by_url.get(record["url"])
        if previous:
            record["scraped"] = previous["scraped"]
            record["scrape_status"] = previous["scrape_status"]
        allowed = _allowed_by_robots(robot_parser, record["url"])
        if not allowed and record["scraped"] != "yes":
            record["scrape_status"] = "robots_disallowed"
        elif allowed and record["scrape_status"] == "robots_disallowed":
            record["scrape_status"] = ""
        refreshed.append(record)
    return refreshed


def _iter_dates(start: date, end: date) -> Iterator[date]:
    current = start
    while current <= end:
        yield current
        if current == end:
            break
        current += timedelta(days=1)


def _pending_records_for_date_range(
    records: Sequence[dict[str, str]],
    start_date: date,
    end_date: date,
) -> tuple[list[dict[str, str]], int]:
    records_by_date: dict[date, list[dict[str, str]]] = {}
    missing_date_count = 0
    for record in records:
        sitemap_date = parse_iso_date(record.get("sitemap_lastmod"))
        if sitemap_date is None:
            missing_date_count += 1
            continue
        if not start_date <= sitemap_date <= end_date:
            continue
        if (
            record["scraped"] == "yes"
            or record["scrape_status"] == "robots_disallowed"
        ):
            continue
        records_by_date.setdefault(sitemap_date, []).append(record)

    if not records_by_date:
        return [], missing_date_count

    first_date = max(start_date, min(records_by_date))
    last_date = min(end_date, max(records_by_date))
    pending = [
        record
        for day in _iter_dates(first_date, last_date)
        for record in records_by_date.get(day, ())
    ]
    return pending, missing_date_count


def _yearly_output_path(base_path: Path, year: int) -> Path:
    return base_path.with_name(f"{base_path.stem}_{year:04d}{base_path.suffix}")


def _existing_yearly_outputs(base_path: Path) -> dict[int, Path]:
    if not base_path.parent.exists():
        return {}
    pattern = re.compile(
        rf"{re.escape(base_path.stem)}_(\d{{4}}){re.escape(base_path.suffix)}"
    )
    outputs = {}
    for path in base_path.parent.iterdir():
        match = pattern.fullmatch(path.name)
        if match:
            outputs[int(match.group(1))] = path
    return outputs


def _completed_urls(output_paths: Path | Sequence[Path]) -> dict[str, str]:
    completed: dict[str, str] = {}
    if isinstance(output_paths, Path):
        output_paths = (output_paths,)
    for output_path in output_paths:
        if not output_path.exists():
            continue
        with output_path.open("r", newline="", encoding="utf-8") as output_file:
            for row in csv.DictReader(output_file):
                url = row.get("url")
                status = row.get("status")
                if url and status in COMPLETED_STATUSES:
                    completed[url] = status
    return completed


def _validate_resume_schema(
    output_path: Path,
    expected_fields: Sequence[str] = FIELDS,
    output_option: str = "--output",
) -> None:
    if not output_path.exists() or output_path.stat().st_size == 0:
        return
    with output_path.open("r", newline="", encoding="utf-8") as output_file:
        header = next(csv.reader(output_file), [])
    if header != list(expected_fields):
        raise ValueError(
            f"{output_path} has a different CSV schema. Choose a new "
            f"{output_option} path."
        )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Use CuisineAZ recipe sitemaps to collect recipe JSON-LD metadata, "
            "nutrition, and instructions while respecting robots.txt. Date ranges "
            "select URLs by sitemap lastmod; French text is translated locally."
        )
    )
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=DEFAULT_START_DATE,
        help="Inclusive first sitemap lastmod date.",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=DEFAULT_END_DATE,
        help="Inclusive last sitemap lastmod date.",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=DEFAULT_DELAY_SECONDS,
    )
    parser.add_argument("--urls-input", type=Path, default=DEFAULT_URLS_INPUT)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_METADATA_OUTPUT,
        help="Base CSV path; one file per sitemap lastmod year is generated.",
    )
    parser.add_argument(
        "--translation-output",
        type=Path,
        default=DEFAULT_TRANSLATION_OUTPUT,
        help="Base path for the per-year English translation CSV files.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--status-checkpoint-every", type=int, default=1000)
    parser.add_argument("--urls-only", action="store_true")
    parser.add_argument(
        "--selenium",
        action="store_true",
        help="Use a normal Chrome browser; access challenges still stop the run.",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--confirm-large-scan",
        action="store_true",
        help="Required before recipe pages are fetched.",
    )
    parser.add_argument(
        "--install-translation-model",
        action="store_true",
        help="Download and install the local Argos French-to-English model, then exit.",
    )
    args = parser.parse_args(argv)
    if args.start_date > args.end_date:
        parser.error("--start-date must be on or before --end-date")
    if args.delay_seconds <= 0:
        parser.error("--delay-seconds must be greater than zero")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.status_checkpoint_every <= 0:
        parser.error("--status-checkpoint-every must be greater than zero")
    if args.output.resolve() == args.translation_output.resolve():
        parser.error("--output and --translation-output must be different files")
    if args.urls_input.resolve() in {
        args.output.resolve(),
        args.translation_output.resolve(),
    }:
        parser.error("The URL inventory and output CSV paths must be different files")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.install_translation_model:
        install_translation_model()
        return 0

    selected_years = range(args.start_date.year, args.end_date.year + 1)
    metadata_outputs = {
        year: path
        for year, path in _existing_yearly_outputs(args.output).items()
        if year in selected_years
    }
    translation_outputs = {
        year: path
        for year, path in _existing_yearly_outputs(args.translation_output).items()
        if year in selected_years
    }
    if not args.urls_only and not args.resume:
        for base_path, outputs, option in (
            (args.output, metadata_outputs, "--output"),
            (args.translation_output, translation_outputs, "--translation-output"),
        ):
            if base_path.exists() or outputs:
                existing = next(iter(outputs.values()), base_path)
                raise FileExistsError(
                    f"{existing} already exists. Choose another {option} base path "
                    "or pass --resume."
                )
    if args.resume:
        for base_path, option in (
            (args.output, "--output"),
            (args.translation_output, "--translation-output"),
        ):
            if base_path.exists():
                raise ValueError(
                    f"{base_path} is a legacy single-file output. {option} now "
                    "expects year-suffixed files; split or rename the existing "
                    "output before resuming."
                )
        for output_path in metadata_outputs.values():
            _validate_resume_schema(output_path)
        for output_path in translation_outputs.values():
            _validate_resume_schema(
                output_path,
                TRANSLATION_FIELDS,
                "--translation-output",
            )
        orphaned_translation_years = (
            translation_outputs.keys() - metadata_outputs.keys()
        )
        if orphaned_translation_years:
            raise ValueError(
                "Translation output exists without matching metadata for year(s): "
                f"{', '.join(map(str, sorted(orphaned_translation_years)))}."
            )

    fetcher = (
        _SeleniumFetcher(args.delay_seconds)
        if args.selenium
        else _Fetcher(args.delay_seconds)
    )
    try:
        robot_parser = _load_robots(fetcher)
        if args.urls_only or not args.urls_input.exists():
            fresh_records = discover_recipe_urls(fetcher, robot_parser)
            existing_records = _load_url_inventory(args.urls_input)
            url_records = _refresh_inventory(
                fresh_records,
                existing_records,
                robot_parser,
            )
            _write_url_inventory(url_records, args.urls_input)
            disallowed = sum(
                record["scrape_status"] == "robots_disallowed"
                for record in url_records
            )
            print(
                f"Found {len(url_records):,} recipe URLs; "
                f"{disallowed:,} are disallowed by robots.txt. "
                f"Inventory saved to {args.urls_input.resolve()}."
            )
            if args.urls_only:
                return 0
        else:
            url_records = _load_url_inventory(args.urls_input)

        completed = (
            _completed_urls(tuple(metadata_outputs.values()))
            if args.resume
            else {}
        )
        for record in url_records:
            if record["url"] in completed:
                record["scraped"] = "yes"
                record["scrape_status"] = completed[record["url"]]
            elif not _allowed_by_robots(robot_parser, record["url"]):
                record["scraped"] = "no"
                record["scrape_status"] = "robots_disallowed"
            elif record["scrape_status"] == "robots_disallowed":
                record["scrape_status"] = ""

        completed_in_range = {
            record["url"]
            for record in url_records
            if record["scraped"] == "yes"
            and (
                sitemap_date := parse_iso_date(record.get("sitemap_lastmod"))
            ) is not None
            and args.start_date <= sitemap_date <= args.end_date
        }
        if args.resume and not completed_in_range.issubset(completed):
            raise ValueError(
                "Some completed URLs in the selected date range are missing from "
                "the yearly metadata outputs; restore those files or refresh the "
                "matching inventory rows."
            )
        if not args.resume and completed_in_range:
            raise ValueError(
                "The URL inventory contains completed rows in the selected date "
                "range. Pass --resume with their yearly metadata outputs or refresh "
                "those inventory rows before starting a new output."
            )

        pending, missing_sitemap_dates = _pending_records_for_date_range(
            url_records,
            args.start_date,
            args.end_date,
        )
        if args.limit is not None:
            pending = pending[: args.limit]
        disallowed_count = sum(
            record["scrape_status"] == "robots_disallowed" for record in url_records
        )
        estimated_hours = len(pending) * args.delay_seconds / 3600
        print(
            f"{len(url_records):,} inventory URLs; {len(pending):,} crawlable pages "
            f"remain. {disallowed_count:,} URL(s) are marked robots_disallowed. "
            f"Minimum pacing time: {estimated_hours:.1f} hours, excluding load time."
        )
        print(
            f"Sitemap lastmod filter: {args.start_date} through {args.end_date} "
            "(inclusive). Recipe datePublished is retained as page metadata."
        )
        if missing_sitemap_dates:
            print(
                f"{missing_sitemap_dates:,} inventory URLs have no valid sitemap "
                "lastmod date and are excluded from this date-range scan."
            )
        if not args.confirm_large_scan:
            print(
                "No recipe pages were fetched. Rerun with --confirm-large-scan "
                "after reviewing the scope and rate limit."
            )
            return 2
        if not pending and not (args.resume and metadata_outputs):
            _write_url_inventory(url_records, args.urls_input)
            print("No pending recipe URLs fall within the selected sitemap date range.")
            return 0

        translator = LocalTranslator()
        translation_writers: dict[int, TranslationWriter] = {}
        output_files: dict[int, TextIO] = {}
        output_writers: dict[int, csv.DictWriter] = {}

        def translation_writer_for(year: int) -> TranslationWriter:
            if year not in translation_writers:
                output_path = _yearly_output_path(args.translation_output, year)
                translation_outputs[year] = output_path
                translation_writers[year] = TranslationWriter(
                    output_path,
                    translator.translate,
                    resume=args.resume,
                )
            return translation_writers[year]

        def output_writer_for(year: int) -> csv.DictWriter:
            if year not in output_writers:
                output_path = _yearly_output_path(args.output, year)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_exists = output_path.exists() and output_path.stat().st_size > 0
                mode = "a" if args.resume else "w"
                output_file = output_path.open(
                    mode,
                    newline="",
                    encoding="utf-8",
                )
                output_files[year] = output_file
                writer = csv.DictWriter(output_file, fieldnames=FIELDS)
                if not output_exists or not args.resume:
                    writer.writeheader()
                    output_file.flush()
                output_writers[year] = writer
                metadata_outputs[year] = output_path
            return output_writers[year]

        matched_count = 0
        missing_date_count = 0
        malformed_block_count = 0
        try:
            if args.resume:
                for year, metadata_path in metadata_outputs.items():
                    translation_path = translation_outputs.get(year)
                    translated_urls = (
                        set(_completed_urls(translation_path))
                        if translation_path
                        else set()
                    )
                    for record in untranslated_metadata_rows(
                        metadata_path,
                        translated_urls,
                    ):
                        translation_writer_for(year).submit(record)

            for index, inventory_record in enumerate(pending, start=1):
                url = inventory_record["url"]
                sitemap_date = parse_iso_date(inventory_record["sitemap_lastmod"])
                if sitemap_date is None:
                    raise ValueError(f"Missing sitemap date for pending URL: {url}")
                year = sitemap_date.year
                writer = output_writer_for(year)
                try:
                    html = fetcher.get(url).decode("utf-8", errors="replace")
                except RuntimeError:
                    _write_url_inventory(url_records, args.urls_input)
                    raise
                recipes, malformed, missing_dates = extract_recipe_metadata(html)
                malformed_block_count += malformed
                missing_date_count += missing_dates

                if not recipes:
                    page_status = (
                        "missing_date"
                        if missing_dates
                        else "malformed_jsonld"
                        if malformed
                        else "no_recipe_jsonld"
                    )
                    writer.writerow(
                        {
                            "url": url,
                            "sitemap_lastmod": inventory_record["sitemap_lastmod"],
                            "status": page_status,
                            "details": (
                                f"Malformed JSON-LD blocks: {malformed}; "
                                "Recipe objects without datePublished: "
                                f"{missing_dates}."
                            ),
                        }
                    )
                else:
                    page_status = "matched"
                    for recipe in recipes:
                        output_record = {
                            "url": url,
                            "sitemap_lastmod": inventory_record["sitemap_lastmod"],
                            **recipe,
                            "status": "matched",
                        }
                        writer.writerow(output_record)
                        output_files[year].flush()
                        translation_writer_for(year).submit(output_record)
                        matched_count += 1

                output_files[year].flush()
                inventory_record["scraped"] = "yes"
                inventory_record["scrape_status"] = page_status
                if index % args.status_checkpoint_every == 0:
                    _write_url_inventory(url_records, args.urls_input)
                if index % 100 == 0 or index == len(pending):
                    print(f"Checked {index:,}/{len(pending):,} recipe pages")
            _write_url_inventory(url_records, args.urls_input)

            if malformed_block_count:
                warnings.warn(
                    f"Skipped {malformed_block_count} malformed JSON-LD block(s).",
                    stacklevel=2,
                )
            print(
                {
                    "inventory_recipe_urls": len(url_records),
                    "pages_checked_this_run": len(pending),
                    "recipe_records_written": matched_count,
                    "recipes_without_datePublished": missing_date_count,
                    "malformed_jsonld_blocks": malformed_block_count,
                    "sitemap_lastmod_range": f"{args.start_date}..{args.end_date}",
                    "output_csvs": [
                        str(path.resolve())
                        for path in sorted(metadata_outputs.values())
                    ],
                    "translation_csvs": [
                        str(path.resolve())
                        for path in sorted(translation_outputs.values())
                    ],
                }
            )
            return 0
        finally:
            for output_file in output_files.values():
                output_file.close()
            for translation_writer in translation_writers.values():
                translation_writer.close()
    finally:
        close = getattr(fetcher, "close", None)
        if close is not None:
            close()


if __name__ == "__main__":
    raise SystemExit(main())
