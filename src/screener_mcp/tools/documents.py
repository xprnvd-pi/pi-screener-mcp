"""
Document listing — annual report and earnings call transcript links.

Lists document links found on Screener.in (falling back to NSE for annual
reports). It never downloads PDFs or fetches arbitrary URLs; the URLs are
returned for the caller to open.
"""

import logging
import re

from bs4 import BeautifulSoup

from ..core.company_page import fetch_company_page
from ..core.envelope import ToolError, ToolResult
from ..core.nse_client import NSEError, get_nse_client

logger = logging.getLogger(__name__)


_ANNUAL_REPORT_RE = re.compile(r"annual\s*report", re.I)
_ANNUAL_REPORT_EXCLUDE_RE = re.compile(
    r"general\s*meeting|\bagm\b|newspaper|notice|brsr|business\s*responsibility",
    re.I,
)


def _looks_like_annual_report(href: str, text: str) -> bool:
    combined = f"{text} {href}"
    if _ANNUAL_REPORT_EXCLUDE_RE.search(combined):
        return False
    return bool(_ANNUAL_REPORT_RE.search(combined))


def _parse_annual_reports(html: str) -> list[dict]:
    """Extract annual report PDF links from the Screener.in company page."""
    soup = BeautifulSoup(html, "lxml")
    reports = []

    for section_id in ["annual-reports", "documents", "filings"]:
        section = soup.find(id=section_id)
        if not section:
            continue
        for a in section.find_all("a", href=True):
            href = a["href"]
            text = re.sub(r"\s+", " ", a.get_text()).strip()
            if not _looks_like_annual_report(href, text):
                continue
            year = re.search(r"20\d{2}", text + " " + href)
            url = href if href.startswith("http") else f"https://www.screener.in{href}"
            reports.append({
                "year": year.group() if year else "Unknown",
                "title": text or "Annual Report",
                "url": url,
                "type": "annual_report",
                "source": "screener",
            })
        break

    if not reports:
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = re.sub(r"\s+", " ", a.get_text()).strip()
            if not _looks_like_annual_report(href, text):
                continue
            year = re.search(r"20\d{2}", text + " " + href)
            url = href if href.startswith("http") else f"https://www.screener.in{href}"
            reports.append({
                "year": year.group() if year else "Unknown",
                "title": text or "Annual Report",
                "url": url,
                "type": "annual_report",
                "source": "screener",
            })

    return reports


def _parse_earnings_calls(html: str) -> list[dict]:
    """Extract earnings call transcript links from the Screener.in company page.

    Screener nests these under `#documents .concalls`, not a dedicated
    "concalls"/"transcripts" element id — each entry is an `<li>` whose first
    text node is a "Mon YYYY" period label (not a proper "Q_FY__" quarter),
    followed by chip links ("Transcript", "AI Summary", "PPT", "REC").
    """
    soup = BeautifulSoup(html, "lxml")
    transcripts = []

    documents_section = soup.find(id="documents")
    concalls_box = documents_section.find(class_="concalls") if documents_section else None
    if not concalls_box:
        return transcripts

    for li in concalls_box.select("ul.list-links li"):
        link = next(
            (a for a in li.find_all("a", href=True) if "transcript" in a.get_text(strip=True).lower()),
            None,
        )
        if not link:
            continue
        href = link["href"]
        # The period label is the <li>'s leading text, before the chip links.
        period = re.sub(r"\s+", " ", li.get_text(" ", strip=True)).split(" Transcript")[0].strip()
        quarter = re.search(r"Q[1-4]\s*FY?\s*\d{2,4}", period, re.I)
        url = href if href.startswith("http") else f"https://www.screener.in{href}"
        transcripts.append({
            "quarter": quarter.group().upper().replace(" ", "") if quarter else period or "Unknown",
            "title": f"Earnings Call Transcript — {period}" if period else "Earnings Call Transcript",
            "url": url,
            "type": "earnings_call",
            "source": "screener",
        })

    return transcripts


def _dedupe_reports(reports: list[dict]) -> list[dict]:
    """One report per year, preferring a PDF: Screener sometimes lists the same
    year twice (a .zip and a .pdf), and a .zip can't be indexed."""
    by_year: dict[str, dict] = {}
    for r in reports:
        r = {**r, "format": "zip" if r.get("url", "").lower().split("?")[0].endswith(".zip") else "pdf"}
        prev = by_year.get(str(r.get("year")))
        if prev is None or (prev["format"] != "pdf" and r["format"] == "pdf"):
            by_year[str(r.get("year"))] = r
    return sorted(by_year.values(), key=lambda x: str(x.get("year", "")), reverse=True)


async def _annual_reports(page, warnings: list[str]) -> list[dict]:
    reports = _parse_annual_reports(page.html)
    if not reports:
        try:
            reports = await (await get_nse_client()).get_annual_reports(page.symbol)
        except NSEError as e:
            warnings.append(f"NSE annual-report lookup failed ({e}) — the list may be incomplete.")
    return _dedupe_reports(reports)


async def get_document_list(symbol: str) -> ToolResult:
    """List all available annual reports and earnings call transcripts for a company."""
    page = await fetch_company_page(symbol, "consolidated")
    nse_warnings: list[str] = []
    reports = await _annual_reports(page, nse_warnings)
    warnings = list(page.warnings) + nse_warnings
    calls = _parse_earnings_calls(page.html)

    if not reports:
        warnings.append("No annual reports found via Screener.in or NSE — check the company's investor relations page.")
    if not calls:
        warnings.append("No earnings call transcripts listed on Screener.in.")
    if any(r["format"] == "zip" for r in reports):
        warnings.append("Some years are only available as .zip archives.")
    return ToolResult(
        data={
            "symbol": page.symbol,
            "annual_reports": [
                {"year": r.get("year"), "title": r.get("title"), "url": r.get("url"), "format": r["format"],
                 "source": r.get("source") or r.get("exchange")}
                for r in reports
            ],
            "earnings_calls": [
                {"quarter": c.get("quarter"), "title": c.get("title"), "url": c.get("url")} for c in calls
            ],
        },
        warnings=warnings,
        partial=bool(nse_warnings),
        reason=nse_warnings[0] if nse_warnings else None,
        meta=page.meta,
    )
