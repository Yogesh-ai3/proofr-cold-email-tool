"""Public website email discovery with conservative crawling and DNS checks.

Only scans the supplied company's public website, obeys robots.txt, stays on the
same host, uses a small page budget, and records the exact page where an email
was visible. MX records indicate domain mail routing, not mailbox existence.
"""
from __future__ import annotations

import re
import time
import urllib.robotparser
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.-])",
    re.I,
)
PATH_HINTS = (
    "about", "team", "contact", "leadership", "founder", "company", "careers"
)
EXCLUDED_LOCALS = (
    "noreply", "no-reply", "donotreply", "example", "test", "privacy"
)
USER_AGENT = "ProofrOutreachResearchBot/1.0 (polite public-page contact discovery)"


def valid_email_syntax(email: str) -> bool:
    return bool(
        re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            (email or "").strip(),
        )
    )


def valid_source_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except Exception:
        return False


def email_domain(email: str) -> str:
    return (
        email.rsplit("@", 1)[1].lower()
        if "@" in (email or "")
        else ""
    )


def check_mx(email: str) -> tuple[str, str]:
    """Check DNS MX only; never claims that an individual mailbox exists."""
    if not valid_email_syntax(email):
        return (
            "Invalid syntax",
            "The address does not pass basic email syntax validation.",
        )

    domain = email_domain(email)

    try:
        import dns.resolver

        answers = dns.resolver.resolve(domain, "MX", lifetime=4)
        hosts = sorted({
            str(answer.exchange).rstrip(".")
            for answer in answers
        })

        if hosts:
            return (
                "MX present — mailbox unverified",
                "MX records found: " + ", ".join(hosts[:3]),
            )

        return "No MX record found", "No MX records were returned for this domain."

    except ImportError:
        return (
            "MX check unavailable",
            "Install dnspython to perform a DNS MX lookup.",
        )
    except Exception as exc:
        return (
            "MX lookup inconclusive",
            f"DNS lookup did not confirm MX records ({type(exc).__name__}).",
        )


def _normalise_url(url: str) -> str:
    url = urldefrag(url.strip())[0]
    parsed = urlparse(url)

    if parsed.scheme not in {"http", "https"}:
        return ""

    return url


def _same_site(url: str, base_host: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    base_host = base_host.lower().removeprefix("www.")
    host = host.removeprefix("www.")

    return host == base_host or host.endswith("." + base_host)


def discover_public_emails(
    website: str,
    founder_name: str = "",
    max_pages: int = 6,
) -> dict:
    """Find visibly published emails on a small set of public company pages.

    Returns:
      {
        "pages_scanned": int,
        "skipped": str,
        "candidates": [
            {
                "email": str,
                "source_url": str,
                "source_type": str,
                "confidence_label": str,
                "mx_status": str,
                "mx_detail": str
            }
        ],
        "errors": list[str]
      }
    """
    start = _normalise_url(website)

    if not start:
        return {
            "pages_scanned": 0,
            "skipped": "Enter a valid http(s) company website.",
            "candidates": [],
            "errors": [],
        }

    parsed_start = urlparse(start)
    base_host = (
        parsed_start.hostname or ""
    ).lower().removeprefix("www.")

    if not base_host:
        return {
            "pages_scanned": 0,
            "skipped": "Website host could not be parsed.",
            "candidates": [],
            "errors": [],
        }

    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })

    robots_url = f"{parsed_start.scheme}://{parsed_start.netloc}/robots.txt"
    robots = urllib.robotparser.RobotFileParser()
    robots.set_url(robots_url)

    try:
        robots.read()
    except Exception:
        return {
            "pages_scanned": 0,
            "skipped": (
                "Could not read robots.txt; scan skipped to avoid "
                "crawling without permission."
            ),
            "candidates": [],
            "errors": [],
        }

    queue = deque([start])
    visited = set()
    found = {}
    errors = []
    pages_scanned = 0
    max_pages = max(1, min(int(max_pages), 8))

    while queue and pages_scanned < max_pages:
        url = _normalise_url(queue.popleft())

        if (
            not url
            or url in visited
            or not _same_site(url, base_host)
        ):
            continue

        visited.add(url)

        if not robots.can_fetch(USER_AGENT, url):
            continue

        try:
            response = session.get(
                url,
                timeout=7,
                allow_redirects=False,
                stream=True,
            )

            # Follow only same-site redirects. Never fetch an external redirect.
            if response.status_code in {301, 302, 303, 307, 308}:
                redirect_to = _normalise_url(
                    urljoin(url, response.headers.get("Location", ""))
                )
                response.close()

                if redirect_to and _same_site(redirect_to, base_host):
                    queue.appendleft(redirect_to)

                continue

            content_type = response.headers.get(
                "Content-Type", ""
            ).lower()

            if response.status_code != 200 or "text/html" not in content_type:
                response.close()
                continue

            raw = response.raw.read(1_000_000, decode_content=True)
            response.close()

            html = raw.decode(
                response.encoding or "utf-8",
                errors="ignore",
            )
            soup = BeautifulSoup(html, "html.parser")
            pages_scanned += 1

            page_emails = set(
                EMAIL_RE.findall(soup.get_text(" ", strip=True))
            )

            for anchor in soup.select('a[href^="mailto:"]'):
                value = (
                    anchor.get("href", "")
                    .split(":", 1)[-1]
                    .split("?", 1)[0]
                    .strip()
                )

                if valid_email_syntax(value):
                    page_emails.add(value)

            for email in page_emails:
                email = email.strip(".,;:()[]{}<>\"'").lower()

                if not valid_email_syntax(email):
                    continue

                local = email.split("@", 1)[0]

                if any(term in local for term in EXCLUDED_LOCALS):
                    continue

                domain = email_domain(email)

                if domain != base_host and not domain.endswith("." + base_host):
                    continue

                founder_tokens = [
                    token.lower()
                    for token in re.findall(r"[a-zA-Z]+", founder_name)
                    if len(token) > 2
                ]
                local_compact = re.sub(r"[^a-z0-9]", "", local)

                founder_match = bool(
                    founder_tokens
                    and any(token in local_compact for token in founder_tokens)
                )

                if founder_match:
                    label = "Possible founder-specific — manually review"
                    source_type = (
                        "Public company website — name-pattern match"
                    )
                elif local in {
                    "hello", "info", "contact", "support",
                    "careers", "jobs", "press", "media", "sales",
                }:
                    label = (
                        "Role-based company inbox — not a founder address"
                    )
                    source_type = "Public company website — role inbox"
                else:
                    label = "Publicly listed address — owner unclear"
                    source_type = (
                        "Public company website — owner unclear"
                    )

                found.setdefault(
                    email,
                    {
                        "email": email,
                        "source_url": url,
                        "source_type": source_type,
                        "confidence_label": label,
                    },
                )

            for anchor in soup.find_all("a", href=True):
                href = _normalise_url(urljoin(url, anchor["href"]))

                if (
                    not href
                    or not _same_site(href, base_host)
                    or href in visited
                ):
                    continue

                path = (urlparse(href).path or "").lower()
                text = (
                    anchor.get_text(" ", strip=True) or ""
                ).lower()

                if any(
                    hint in path or hint in text
                    for hint in PATH_HINTS
                ):
                    queue.append(href)

            time.sleep(0.4)  # polite delay between requests

        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}")

    candidates = []

    for item in found.values():
        mx_status, mx_detail = check_mx(item["email"])
        candidates.append({
            **item,
            "mx_status": mx_status,
            "mx_detail": mx_detail,
        })

    candidates.sort(
        key=lambda item: (
            "founder-specific" not in item["confidence_label"].lower(),
            item["email"],
        )
    )

    return {
        "pages_scanned": pages_scanned,
        "skipped": "",
        "candidates": candidates,
        "errors": errors,
    }