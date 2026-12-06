"""Public website email discovery with conservative crawling and DNS checks.

Only scans the supplied company's public website, checks robots.txt before
fetching pages, stays on the exact host, uses a bounded request/page budget,
and records the exact page where an email was visible. MX records indicate
mail routing for a domain, not the existence or ownership of a mailbox.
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
    "about", "team", "contact", "leadership", "founder", "company",
    "careers", "our-story", "who-we-are",
)
SEED_PATHS = (
    "about", "about-us", "our-story", "who-we-are", "team",
    "our-team", "leadership", "founders", "contact", "contact-us",
    "careers",
)
EXCLUDED_LOCALS = (
    "noreply", "no-reply", "donotreply", "example", "test", "privacy"
)
ROLE_LOCALS = {
    "hello", "info", "contact", "support", "careers", "jobs",
    "press", "media", "sales", "partnerships", "admin",
}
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
    """Check domain-level MX only; never claims an individual mailbox exists."""
    if not valid_email_syntax(email):
        return (
            "Invalid syntax",
            "The address does not pass basic email syntax validation.",
        )

    domain = email_domain(email)

    try:
        import dns.resolver

        answers = dns.resolver.resolve(domain, "MX", lifetime=4)
        hosts = sorted({str(answer.exchange).rstrip(".") for answer in answers})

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
    url = urldefrag((url or "").strip())[0]
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return url


def _same_site(url: str, base_host: str) -> bool:
    """Restrict crawling to the exact supplied host (www is normalised)."""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    base_host = (base_host or "").lower().removeprefix("www.")
    return bool(host and base_host and host == base_host)


def _empty_result(skipped: str) -> dict:
    return {
        "pages_scanned": 0,
        "requests_made": 0,
        "skipped": skipped,
        "candidates": [],
        "errors": [],
    }


def discover_public_emails(
    website: str,
    founder_name: str = "",
    max_pages: int = 8,
) -> dict:
    """Find visibly published email addresses on a small set of public pages."""
    start = _normalise_url(website)
    if not start:
        return _empty_result("Enter a valid http(s) company website.")

    parsed_start = urlparse(start)
    base_host = (parsed_start.hostname or "").lower().removeprefix("www.")
    if not base_host:
        return _empty_result("Website host could not be parsed.")

    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })

    # Fetch robots.txt with explicit timeouts. A 404 means no robots file;
    # other non-200 responses fail closed rather than crawling blindly.
    robots_url = f"{parsed_start.scheme}://{parsed_start.netloc}/robots.txt"
    robots = urllib.robotparser.RobotFileParser()
    robots.set_url(robots_url)
    try:
        robots_response = session.get(
            robots_url,
            timeout=(3, 5),
            allow_redirects=False,
        )
        if robots_response.status_code == 404:
            robots.parse([])
        elif robots_response.status_code == 200:
            robots.parse(robots_response.text.splitlines())
        else:
            robots_response.close()
            return _empty_result(
                "Could not safely read robots.txt; scan skipped."
            )
        robots_response.close()
    except requests.RequestException:
        return _empty_result(
            "Could not reach robots.txt; scan skipped to avoid crawling blindly."
        )

    base_url = f"{parsed_start.scheme}://{parsed_start.netloc}/"
    queue = deque([start])
    queue.extend(urljoin(base_url, path) for path in SEED_PATHS)

    visited = set()
    found = {}
    errors = []
    pages_scanned = 0
    requests_made = 0
    max_pages = max(1, min(int(max_pages), 8))
    max_requests = max_pages * 3

    while (
        queue
        and pages_scanned < max_pages
        and requests_made < max_requests
    ):
        url = _normalise_url(queue.popleft())

        if not url or url in visited or not _same_site(url, base_host):
            continue

        visited.add(url)
        if not robots.can_fetch(USER_AGENT, url):
            continue

        try:
            requests_made += 1
            response = session.get(
                url,
                timeout=(3, 7),
                allow_redirects=False,
                stream=True,
            )

            if response.status_code in {301, 302, 303, 307, 308}:
                redirect_to = _normalise_url(
                    urljoin(url, response.headers.get("Location", ""))
                )
                response.close()
                if redirect_to and _same_site(redirect_to, base_host):
                    queue.appendleft(redirect_to)
                continue

            content_type = response.headers.get("Content-Type", "").lower()
            if response.status_code != 200 or "text/html" not in content_type:
                response.close()
                continue

            raw = response.raw.read(1_000_000, decode_content=True)
            encoding = response.encoding or "utf-8"
            response.close()

            soup = BeautifulSoup(
                raw.decode(encoding, errors="ignore"),
                "html.parser",
            )
            pages_scanned += 1

            page_emails = set(EMAIL_RE.findall(soup.get_text(" ", strip=True)))
            for anchor in soup.select('a[href^="mailto:"]'):
                value = (
                    anchor.get("href", "")
                    .split(":", 1)[-1]
                    .split("?", 1)[0]
                    .strip()
                )
                if valid_email_syntax(value):
                    page_emails.add(value)

            founder_tokens = [
                token.casefold()
                for token in re.findall(r"[a-zA-Z]+", founder_name)
                if len(token) > 2
            ]

            for email in page_emails:
                email = email.strip(".,;:()[]{}<>\"'").lower()
                if not valid_email_syntax(email):
                    continue

                local = email.split("@", 1)[0]
                if any(term in local for term in EXCLUDED_LOCALS):
                    continue

                # Only retain addresses using the supplied company's domain.
                if email_domain(email) != base_host:
                    continue

                local_compact = re.sub(r"[^a-z0-9]", "", local)
                founder_match = bool(
                    founder_tokens
                    and any(token in local_compact for token in founder_tokens)
                )

                if founder_match:
                    label = "Possible founder-specific — manually review"
                    source_type = "Public company website — name-pattern match"
                elif local in ROLE_LOCALS:
                    label = "Role-based company inbox — not a founder address"
                    source_type = "Public company website — role inbox"
                else:
                    label = "Publicly listed address — owner unclear"
                    source_type = "Public company website — owner unclear"

                found.setdefault(email, {
                    "email": email,
                    "source_url": url,
                    "source_type": source_type,
                    "confidence_label": label,
                })

            # Queue likely relevant internal pages discovered from page links.
            for anchor in soup.find_all("a", href=True):
                href = _normalise_url(urljoin(url, anchor["href"]))
                if (
                    not href
                    or not _same_site(href, base_host)
                    or href in visited
                ):
                    continue

                path = (urlparse(href).path or "").lower()
                text = (anchor.get_text(" ", strip=True) or "").casefold()
                if any(hint in path or hint in text for hint in PATH_HINTS):
                    queue.append(href)

            time.sleep(0.35)

        except requests.RequestException as exc:
            errors.append(f"{url}: {type(exc).__name__}")
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}")

    # MX is a domain-level check, so cache one result per unique domain.
    candidates = []
    mx_cache = {}
    for item in found.values():
        domain = email_domain(item["email"])
        if domain not in mx_cache:
            mx_cache[domain] = check_mx(item["email"])
        mx_status, mx_detail = mx_cache[domain]
        candidates.append({
            **item,
            "mx_status": mx_status,
            "mx_detail": mx_detail,
        })

    candidates.sort(key=lambda item: (
        "founder-specific" not in item["confidence_label"].casefold(),
        item["email"],
    ))

    return {
        "pages_scanned": pages_scanned,
        "requests_made": requests_made,
        "skipped": "",
        "candidates": candidates,
        "errors": errors,
    }
