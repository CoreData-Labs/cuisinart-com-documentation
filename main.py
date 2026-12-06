import asyncio  # Provides asynchronous execution.
import logging  # Provides application logging.
import os  # Manages directories and files.
import re  # Sanitizes filenames and matches URLs.
from pathlib import Path  # Provides cross-platform filesystem paths.
from urllib.parse import urljoin, urlparse, urldefrag  # Resolves and normalizes URLs.

from playwright.async_api import (
    async_playwright,
    Page,
    BrowserContext,
)  # Imports Playwright browser automation APIs.

STARTING_URL = (
    "https://www.cuisinart.com/support/manuals/"  # Defines the starting manuals page.
)
DOWNLOAD_DIRECTORY = Path("PDFs")  # Defines the PDF download directory.
WEBSITE_DOMAIN = "www.cuisinart.com"  # Defines the official website domain.
HEADLESS_MODE = True  # Runs Chromium without displaying its window.
REQUEST_TIMEOUT = 60000  # Sets the request timeout to 60 seconds.
PAGE_WAIT_TIME = 3000  # Defines the JavaScript rendering wait time in milliseconds.
SCROLL_DELAY = 1000  # Defines the delay between scrolling operations in milliseconds.

logging.basicConfig(  # Configures application-wide logging.
    level=logging.DEBUG,  # Enables DEBUG-level logging.
    format="%(asctime)s [%(levelname)s] %(message)s",  # Defines the console log format.
    handlers=[logging.StreamHandler()],  # Sends logs to the console.
)  # Ends logging configuration.

logger = logging.getLogger("cuisinart_scraper")  # Creates the scraper logger.

CATEGORY_URL_PATTERN = re.compile(r"^/manuals/[^/]+/$")  # Matches manual category URLs.
INVALID_FILENAME_PATTERN = re.compile(
    r"[^a-z0-9]+"
)  # Matches invalid filename characters.
REPEATED_UNDERSCORE_PATTERN = re.compile(r"_+")  # Matches consecutive underscores.


def generate_filename(
    pdf_url: str,
) -> str:  # Generates a sanitized filename from a PDF URL.
    parsed_url = urlparse(pdf_url)  # Parses the PDF URL.
    original_filename = Path(parsed_url.path).name  # Extracts the original filename.
    filename_without_extension = Path(
        original_filename
    ).stem  # Removes the file extension.
    filename_without_extension = (
        filename_without_extension.lower()
    )  # Converts the filename to lowercase.
    filename_without_extension = INVALID_FILENAME_PATTERN.sub(
        "_", filename_without_extension
    )  # Replaces invalid characters.
    filename_without_extension = REPEATED_UNDERSCORE_PATTERN.sub(
        "_", filename_without_extension
    )  # Removes repeated underscores.
    filename_without_extension = filename_without_extension.strip(
        "_"
    )  # Removes leading and trailing underscores.

    if (
        not filename_without_extension
    ):  # Checks whether the sanitized filename is empty.
        filename_without_extension = "manual"  # Assigns a fallback filename.

    return f"{filename_without_extension}.pdf"  # Returns the sanitized PDF filename.


async def scroll_page_to_bottom(
    page: Page,
) -> None:  # Scrolls through a page to trigger lazy-loaded content.
    logger.debug("Starting page scrolling.")  # Logs the scrolling operation.

    previous_height = 0  # Tracks the previous document height.
    unchanged_height_count = (
        0  # Tracks consecutive scrolling attempts without height changes.
    )

    for scroll_attempt in range(30):  # Limits scrolling to 30 attempts.
        current_height = await page.evaluate(
            "document.body.scrollHeight"
        )  # Reads the current document height.
        logger.debug(
            "Scroll attempt %s, document height: %s", scroll_attempt + 1, current_height
        )  # Logs scrolling progress.

        await page.evaluate(
            "window.scrollTo(0, document.body.scrollHeight)"
        )  # Scrolls to the bottom of the page.
        await page.wait_for_timeout(SCROLL_DELAY)  # Waits for lazy-loaded content.

        new_height = await page.evaluate(
            "document.body.scrollHeight"
        )  # Reads the updated document height.

        if new_height == previous_height:  # Checks whether the document height changed.
            unchanged_height_count += 1  # Increments the unchanged height counter.
        else:  # Handles document height changes.
            unchanged_height_count = 0  # Resets the unchanged height counter.

        if (
            unchanged_height_count >= 3
        ):  # Checks whether scrolling has stopped revealing new content.
            logger.debug(
                "No additional page content detected."
            )  # Logs the end of scrolling.
            break  # Stops scrolling.

        previous_height = new_height  # Updates the previous document height.

    await page.evaluate(
        "window.scrollTo(0, 0)"
    )  # Returns the browser to the top of the page.
    logger.debug("Finished page scrolling.")  # Logs the scrolling completion.


async def prepare_page(
    page: Page, page_url: str
) -> None:  # Navigates to a page and waits for JavaScript rendering.
    logger.debug("Navigating to: %s", page_url)  # Logs the requested URL.

    response = await page.goto(  # Navigates the browser to the requested URL.
        page_url,  # Supplies the destination URL.
        wait_until="domcontentloaded",  # Waits until the initial HTML document is loaded.
        timeout=REQUEST_TIMEOUT,  # Applies the configured timeout.
    )  # Ends the navigation call.

    if response is None:  # Checks whether navigation returned a response.
        raise RuntimeError(
            f"No navigation response received: {page_url}"
        )  # Reports the missing response.

    logger.debug(
        "Navigation status: %s for %s", response.status, page_url
    )  # Logs the HTTP status.

    await page.wait_for_timeout(
        PAGE_WAIT_TIME
    )  # Waits for JavaScript execution and dynamic content.
    await scroll_page_to_bottom(page)  # Triggers lazy-loaded page content.


async def discover_category_urls(
    page: Page,
) -> list[str]:  # Discovers manual category URLs from the listing page.
    discovered_category_urls = set()  # Stores unique category URLs.

    await prepare_page(page, STARTING_URL)  # Opens the starting manuals page.

    for discovery_attempt in range(
        10
    ):  # Repeats discovery to account for dynamically loaded links.
        logger.debug(
            "Category discovery attempt: %s", discovery_attempt + 1
        )  # Logs the discovery attempt.

        page_links = await page.locator(
            "a[href]"
        ).evaluate_all(  # Extracts all hyperlink destinations.
            "(elements) => elements.map(element => element.href)"  # Returns absolute hyperlink URLs.
        )  # Ends the hyperlink extraction.

        for page_link in page_links:  # Processes every discovered hyperlink.
            normalized_url, _ = urldefrag(page_link)  # Removes URL fragments.
            parsed_url = urlparse(normalized_url)  # Parses the hyperlink URL.

            if (
                parsed_url.hostname != WEBSITE_DOMAIN
            ):  # Checks whether the URL belongs to Cuisinart.
                continue  # Ignores unrelated websites.

            if CATEGORY_URL_PATTERN.match(
                parsed_url.path
            ):  # Checks whether the URL matches the category pattern.
                normalized_category_url = f"https://{WEBSITE_DOMAIN}{parsed_url.path}"  # Normalizes the category URL.

                if (
                    normalized_category_url not in discovered_category_urls
                ):  # Checks whether the URL is new.
                    discovered_category_urls.add(
                        normalized_category_url
                    )  # Stores the category URL.
                    logger.debug(
                        "Discovered category URL: %s", normalized_category_url
                    )  # Logs the discovered URL.

        next_button = page.locator(  # Locates potential pagination controls.
            'a[rel="next"], button[aria-label*="next" i], a[aria-label*="next" i]'  # Selects common next-page controls.
        ).first  # Selects the first matching pagination control.

        if await next_button.count() > 0:  # Checks whether a next-page control exists.
            if (
                await next_button.is_visible()
            ):  # Checks whether the pagination control is visible.
                next_url = await next_button.get_attribute(
                    "href"
                )  # Retrieves the next-page destination.

                if next_url:  # Checks whether the pagination control has a URL.
                    resolved_next_url = urljoin(
                        page.url, next_url
                    )  # Resolves the pagination URL.
                    logger.debug(
                        "Discovered pagination URL: %s", resolved_next_url
                    )  # Logs the pagination URL.

                    await prepare_page(
                        page, resolved_next_url
                    )  # Navigates to the next listing page.
                    continue  # Continues category discovery.

        break  # Stops when no supported pagination control is available.

    category_urls = sorted(
        discovered_category_urls
    )  # Sorts category URLs for predictable processing.
    logger.info(
        "Total category URLs discovered: %s", len(category_urls)
    )  # Logs the category count.

    return category_urls  # Returns all discovered category URLs.


async def discover_pdf_urls(
    page: Page, category_url: str
) -> list[str]:  # Discovers PDF links on a category page.
    await prepare_page(page, category_url)  # Opens the category page.

    discovered_pdf_urls = set()  # Stores unique PDF URLs.

    page_links = await page.locator(
        "a[href]"
    ).evaluate_all(  # Extracts all hyperlinks from the rendered page.
        "(elements) => elements.map(element => element.href)"  # Returns absolute hyperlink URLs.
    )  # Ends hyperlink extraction.

    for page_link in page_links:  # Processes every hyperlink.
        normalized_url, _ = urldefrag(page_link)  # Removes URL fragments.
        parsed_url = urlparse(normalized_url)  # Parses the hyperlink URL.

        if parsed_url.scheme not in (
            "http",
            "https",
        ):  # Checks whether the URL uses HTTP or HTTPS.
            continue  # Ignores unsupported URL schemes.

        if not parsed_url.path.lower().endswith(
            ".pdf"
        ):  # Checks whether the URL points to a PDF file.
            continue  # Ignores non-PDF URLs.

        if (
            normalized_url not in discovered_pdf_urls
        ):  # Checks whether the PDF URL is new.
            discovered_pdf_urls.add(normalized_url)  # Stores the PDF URL.
            logger.debug("Discovered PDF URL: %s", normalized_url)  # Logs the PDF URL.

    pdf_urls = sorted(
        discovered_pdf_urls
    )  # Sorts the PDF URLs for predictable processing.
    logger.info(
        "Found %s PDFs on %s", len(pdf_urls), category_url
    )  # Logs the number of discovered PDFs.

    return pdf_urls  # Returns all discovered PDF URLs.


async def download_pdf(
    browser_context: BrowserContext, pdf_url: str
) -> bool:  # Downloads a PDF using the browser request context.
    filename = generate_filename(pdf_url)  # Generates a sanitized PDF filename.
    destination_path = (
        DOWNLOAD_DIRECTORY / filename
    )  # Defines the final download destination.
    temporary_path = (
        DOWNLOAD_DIRECTORY / f"{filename}.part"
    )  # Defines the temporary download destination.

    logger.debug(
        "Preparing download: %s", pdf_url
    )  # Logs the PDF download preparation.

    if (
        destination_path.exists() and destination_path.stat().st_size > 0
    ):  # Checks whether the PDF already exists.
        logger.debug(
            "Skipping existing PDF: %s", destination_path
        )  # Logs the skipped file.
        return False  # Skips the existing PDF.

    try:  # Starts the download error handling block.
        logger.debug("Requesting PDF: %s", pdf_url)  # Logs the download request.

        response = await browser_context.request.get(  # Sends the PDF request using the browser context.
            pdf_url,  # Supplies the PDF URL.
            timeout=REQUEST_TIMEOUT,  # Applies the request timeout.
        )  # Ends the HTTP request.

        logger.debug(
            "PDF response status: %s", response.status
        )  # Logs the HTTP response status.

        if not response.ok:  # Checks whether the HTTP request succeeded.
            raise RuntimeError(
                f"HTTP {response.status} while downloading {pdf_url}"
            )  # Reports the HTTP error.

        response_body = await response.body()  # Reads the downloaded response body.

        if not response_body:  # Checks whether the downloaded response is empty.
            raise RuntimeError(
                f"Downloaded file is empty: {pdf_url}"
            )  # Reports the empty response.

        if not response_body.startswith(
            b"%PDF-"
        ):  # Checks whether the downloaded content begins with a PDF signature.
            raise RuntimeError(
                f"Response does not contain a valid PDF signature: {pdf_url}"
            )  # Rejects non-PDF responses.

        with temporary_path.open(
            "wb"
        ) as pdf_file:  # Opens a temporary file for binary writing.
            pdf_file.write(response_body)  # Writes the PDF content to disk.

        temporary_path.replace(
            destination_path
        )  # Moves the completed temporary file to its final destination.

        logger.info(
            "Downloaded: %s (%s bytes)", destination_path, len(response_body)
        )  # Logs successful download information.

        return True  # Reports a successful download.

    except Exception as download_error:  # Handles download errors.
        logger.exception(
            "Failed to download %s: %s", pdf_url, download_error
        )  # Logs the complete exception.

        if (
            temporary_path.exists()
        ):  # Checks whether an incomplete temporary file exists.
            temporary_path.unlink()  # Removes the incomplete temporary file.

        return False  # Reports an unsuccessful download.


async def main() -> None:  # Coordinates the complete scraping workflow.
    logger.info("Starting Cuisinart PDF scraper.")  # Logs application startup.

    DOWNLOAD_DIRECTORY.mkdir(
        parents=True, exist_ok=True
    )  # Creates the PDF directory if necessary.

    downloaded_pdf_count = 0  # Tracks successful downloads.
    skipped_pdf_count = 0  # Tracks existing files.
    failed_pdf_count = 0  # Tracks failed downloads.

    async with async_playwright() as playwright:  # Starts the Playwright runtime.
        browser = await playwright.chromium.launch(  # Launches Chromium.
            headless=HEADLESS_MODE,  # Configures browser visibility.
            args=[
                "--disable-blink-features=AutomationControlled"
            ],  # Disables one Chromium automation indicator.
        )  # Ends browser launch.

        browser_context = await browser.new_context(  # Creates a browser context.
            accept_downloads=True,  # Allows browser downloads.
            ignore_https_errors=False,  # Keeps HTTPS certificate validation enabled.
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",  # Defines the browser user agent.
        )  # Ends browser context creation.

        page = await browser_context.new_page()  # Creates a new browser page.
        page.set_default_timeout(
            REQUEST_TIMEOUT
        )  # Configures the default Playwright timeout.

        page.on(
            "console",
            lambda message: logger.debug(
                "Browser console [%s]: %s", message.type, message.text
            ),
        )  # Logs browser console messages.
        page.on(
            "pageerror",
            lambda error: logger.error("Browser JavaScript error: %s", error),
        )  # Logs JavaScript errors.
        page.on(
            "requestfailed",
            lambda request: logger.debug(
                "Browser request failed: %s - %s", request.url, request.failure
            ),
        )  # Logs failed browser requests.

        try:  # Starts the browser workflow error handling block.
            category_urls = await discover_category_urls(
                page
            )  # Discovers every available manual category.

            for category_index, category_url in enumerate(
                category_urls, start=1
            ):  # Processes every category URL.
                logger.info(
                    "Processing category %s/%s: %s",
                    category_index,
                    len(category_urls),
                    category_url,
                )  # Logs category progress.

                try:  # Handles category-specific errors.
                    pdf_urls = await discover_pdf_urls(
                        page, category_url
                    )  # Discovers PDFs on the category page.

                    for pdf_url in pdf_urls:  # Processes every discovered PDF.
                        was_downloaded = await download_pdf(
                            browser_context, pdf_url
                        )  # Downloads the PDF.

                        if was_downloaded:  # Checks whether a PDF was downloaded.
                            downloaded_pdf_count += (
                                1  # Increments successful downloads.
                            )
                        elif (
                            DOWNLOAD_DIRECTORY / generate_filename(pdf_url)
                        ).exists():  # Checks whether the destination file exists.
                            skipped_pdf_count += 1  # Increments skipped downloads.
                        else:  # Handles failed downloads.
                            failed_pdf_count += 1  # Increments failed downloads.

                        await asyncio.sleep(0.3)  # Adds a delay between PDF downloads.

                except Exception:  # Handles category-specific exceptions.
                    failed_pdf_count += 1  # Records the category processing failure.
                    logger.exception(
                        "Category processing failed: %s", category_url
                    )  # Logs the category exception.

                await asyncio.sleep(0.5)  # Adds a delay between category pages.

        finally:  # Ensures browser resources are released.
            await browser_context.close()  # Closes the browser context.
            await browser.close()  # Closes Chromium.

    logger.info("Scraping completed.")  # Logs scraper completion.
    logger.info(
        "Successfully downloaded: %s", downloaded_pdf_count
    )  # Logs successful download count.
    logger.info(
        "Skipped existing files: %s", skipped_pdf_count
    )  # Logs skipped download count.
    logger.info("Failed downloads: %s", failed_pdf_count)  # Logs failed download count.


if __name__ == "__main__":  # Checks whether the script is being executed directly.
    asyncio.run(main())  # Runs the asynchronous scraper.
