"""
NCS Crawler - Unified crawler for Nature, Cell, and Science journals.
Extracts article titles, authors, and per-author affiliations.
Only keeps research articles:
  - Cell: Article, Short Article, Resource
  - Nature: Article
  - Science: Research Article

Data sources:
  - OpenAlex API: DOI discovery (precise volume+issue filtering) + article type classification + affiliation patching
  - Crossref API: Author metadata (names, affiliations when available)

Usage:
  python ncs_crawler.py                              # Crawl default issues
  python ncs_crawler.py --catalog journal_issues.json              # Crawl ALL issues
  python ncs_crawler.py --catalog journal_issues.json --from 2020  # From 2020 onwards
  python ncs_crawler.py --catalog journal_issues.json --journal Cell --from 2024
"""

import httpx
import time
import json
import sys
import os

# ---------- Configuration ----------

EMAIL = "tangj79sysu@163.com"

# Default test issues (used when no --catalog is given)
DEFAULT_ISSUES = [
    ("Science", "0036-8075", "378", "6625"),
    ("Cell",    "0092-8674", "187", "5"),
    ("Nature",  "0028-0836", "628", "8009"),
]

# OpenAlex types that are NOT research articles
# "article" in OpenAlex covers: Article, Short Article, Resource, Research Article, Report
NON_RESEARCH_TYPES = {
    "editorial", "letter", "paratext", "grant", "peer-review",
    "dataset", "repository", "report", "review", "erratum",
    "book-chapter", "book-part", "book-section", "book-series",
    "book-set", "book", "component", "dissertation",
    "posted-content", "proceedings-article", "proceedings-series",
    "proceedings", "reference-entry", "other",
}

# Additional title-based exclusions (catches edge cases)
EXCLUDE_TITLE_KEYWORDS = [
    "editorial", "issue highlights", "table of contents",
    "correction", "correspondence", "announcement",
    "masthead", "previews", "in this issue",
    "snapshot", "obituary", "book review", "careers",
    "corrigendum", "addendum", "retraction",
    "news & views", "news and views", "world view",
    "expression of concern", "molecular biology select",
    "news at a glance", "best books of", "breakdowns of the year",
    "working life", "policy forum", "perspective",
    "author correction", "publisher correction",
]

HEADERS = {
    "User-Agent": f"NCS_Crawler/3.0 (mailto:{EMAIL})"
}

CROSSREF_API = "https://api.crossref.org/works"
OPENALEX_API = "https://api.openalex.org/works"


# ---------- Crawler ----------

class NCSCrawler:
    def __init__(self, email):
        self.email = email

    # --- Phase 1: DOI discovery via OpenAlex API ---

    def get_dois(self, issn, volume, issue, journal_name):
        """Get DOIs for a journal issue from OpenAlex API (precise volume+issue filtering)."""
        all_dois = []
        page = 1

        try:
            while True:
                params = {
                    "filter": f"primary_location.source.issn:{issn},biblio.volume:{volume},biblio.issue:{issue}",
                    "select": "id,doi",
                    "per_page": 100,
                    "page": page,
                    "mailto": self.email,
                }
                resp = httpx.get(OPENALEX_API, params=params, timeout=30.0, verify=False)
                if resp.status_code != 200:
                    break

                data = resp.json()
                results = data.get("results", [])
                if not results:
                    break

                for item in results:
                    doi = item.get("doi", "")
                    if doi:
                        all_dois.append(doi.replace("https://doi.org/", ""))

                total = data.get("meta", {}).get("count", 0)
                if len(all_dois) >= total or page >= 10:
                    break
                page += 1

        except Exception:
            pass

        return all_dois

    # --- Phase 2: Fetch metadata from Crossref API ---

    def fetch_from_crossref(self, doi):
        """Fetch article metadata from Crossref API."""
        url = f"{CROSSREF_API}/{doi}"
        try:
            with httpx.Client(verify=False, headers=HEADERS, timeout=20.0) as client:
                resp = client.get(url, params={"mailto": self.email})
                if resp.status_code != 200:
                    return None
                msg = resp.json().get("message", {})

            title = msg.get("title", ["Unknown"])[0]

            date_info = (
                msg.get("published-print")
                or msg.get("published-online")
                or msg.get("created", {})
            )
            date_parts = date_info.get("date-parts", [[None]])[0]
            date_str = "-".join([str(p) for p in date_parts if p])

            authors = []
            for auth in msg.get("author", []):
                name = f"{auth.get('given', '')} {auth.get('family', '')}".strip()
                affs = [a.get("name") for a in auth.get("affiliation", []) if a.get("name")]
                authors.append({"name": name, "affiliations": affs})

            return {"doi": doi, "title": title, "date": date_str, "authors": authors}
        except Exception:
            return None

    # --- Phase 3: OpenAlex enrichment (type + affiliations) ---

    def _enrich_via_openalex(self, doi, authors, needs_affs):
        """Fetch type + optionally affiliations from OpenAlex API.
        Returns (updated_authors, openalex_type)."""
        url = f"{OPENALEX_API}/https://doi.org/{doi}"
        try:
            resp = httpx.get(url, params={"mailto": self.email}, timeout=20.0, verify=False)
            if resp.status_code != 200:
                return authors, None

            data = resp.json()
            oa_type = data.get("type")

            if needs_affs:
                oa_authorships = data.get("authorships", [])
                if oa_authorships:
                    oa_by_name = {}
                    for auth in oa_authorships:
                        name = auth.get("author", {}).get("display_name", "")
                        raw_affs = auth.get("raw_affiliation_strings", [])
                        if raw_affs:
                            cleaned = []
                            for aff in raw_affs:
                                aff = aff.split(". Electronic address:")[0]
                                aff = aff.split("; Electronic address:")[0]
                                cleaned.append(aff.strip())
                            oa_by_name[name] = cleaned

                    for author in authors:
                        if author["affiliations"]:
                            continue
                        if author["name"] in oa_by_name:
                            author["affiliations"] = oa_by_name[author["name"]]
                            continue
                        for oa_name, oa_affs in oa_by_name.items():
                            if self._names_match(author["name"], oa_name):
                                author["affiliations"] = oa_affs
                                break

            return authors, oa_type
        except Exception:
            return authors, None

    @staticmethod
    def _names_match(name1, name2):
        """Fuzzy name comparison."""
        parts1 = name1.lower().replace(".", " ").split()
        parts2 = name2.lower().replace(".", " ").split()
        if not parts1 or not parts2:
            return False
        if parts1[-1] != parts2[-1]:
            return False
        if parts1[0][0] != parts2[0][0]:
            return False
        return True

    # --- Phase 4: Filtering ---

    @staticmethod
    def filter_research_articles(articles):
        """Keep only research articles.
        Cell: Article, Short Article, Resource
        Nature: Article
        Science: Research Article
        All map to OpenAlex type='article'. Exclude everything else."""
        filtered = []
        for item in articles:
            if not item or not item.get("authors"):
                continue
            # OpenAlex type must be "article" (the only type that maps to research)
            oa_type = (item.get("type") or "").lower()
            if oa_type and oa_type != "article":
                continue
            # Title-based exclusion as backup
            title_lower = item["title"].lower()
            if any(kw in title_lower for kw in EXCLUDE_TITLE_KEYWORDS):
                continue
            filtered.append(item)
        return filtered

    # --- Orchestration ---

    def crawl_issue(self, journal_name, issn, volume, issue, verbose=True):
        """Full pipeline for one journal issue."""
        if verbose:
            print(f"\n  [{journal_name}] Vol {volume}, Issue {issue}")

        # Phase 1: Get DOIs
        dois = self.get_dois(issn, volume, issue, journal_name)
        if not dois:
            if verbose:
                print(f"    No DOIs found")
            return []

        # Phase 2: Fetch metadata from Crossref
        raw_results = []
        for doi in dois:
            detail = self.fetch_from_crossref(doi)
            if detail:
                raw_results.append(detail)
            time.sleep(0.2)

        if not raw_results:
            return []

        # Check affiliation coverage
        with_affs = sum(
            1 for art in raw_results
            if any(a["affiliations"] for a in art["authors"])
        )
        needs_aff_patch = (with_affs / len(raw_results)) < 0.5

        # Phase 3: OpenAlex enrichment (type for all + affiliations if needed)
        for art in raw_results:
            needs_affs = needs_aff_patch and not any(a["affiliations"] for a in art["authors"])
            art["authors"], oa_type = self._enrich_via_openalex(
                art["doi"], art["authors"], needs_affs
            )
            if oa_type:
                art["type"] = oa_type
            time.sleep(0.15)

        # Phase 4: Filter to research articles only
        filtered = self.filter_research_articles(raw_results)

        if verbose:
            aff_count = sum(
                1 for art in filtered
                for a in art["authors"] if a["affiliations"]
            )
            total_auth = sum(len(art["authors"]) for art in filtered)
            print(f"    {len(dois)} DOIs -> {len(raw_results)} fetched -> {len(filtered)} research articles")
            if total_auth > 0:
                print(f"    Authors: {total_auth}, with affiliations: {aff_count} ({aff_count/total_auth*100:.0f}%)")

        return filtered


# ---------- Catalog-based crawling ----------

def load_catalog(path, journal_filter=None, year_from=None):
    """Load journal_issues.json and return list of (name, issn, volume, issue) tuples."""
    with open(path) as f:
        catalog = json.load(f)

    tasks = []
    for name, info in catalog.items():
        if journal_filter and name.lower() != journal_filter.lower():
            continue
        issn = info["issn"]
        for vol_str, issues in info["volumes"].items():
            vol = int(vol_str) if vol_str.isdigit() else 0
            # Apply year filter: approximate year from volume number
            # Cell: Vol 1 = 1974, ~3 vols/year -> year ≈ 1974 + vol/3
            # Science: Vol 1 = 1880, ~4 vols/year -> year ≈ 1880 + vol/4
            # Nature: Vol 1 = 1869, ~2 vols/year -> year ≈ 1869 + vol/2
            if year_from:
                approx_year = {
                    "Cell": 1974 + vol / 3,
                    "Science": 1880 + vol / 4,
                    "Nature": 1869 + vol / 2,
                }.get(name, 0)
                if approx_year < year_from:
                    continue

            for iss in issues:
                tasks.append((name, issn, vol_str, iss))

    return tasks


def main():
    # Parse arguments
    args = sys.argv[1:]
    catalog_path = None
    journal_filter = None
    year_from = None
    email = EMAIL

    i = 0
    while i < len(args):
        if args[i] == "--catalog" and i + 1 < len(args):
            catalog_path = args[i + 1]
            i += 2
        elif args[i] == "--journal" and i + 1 < len(args):
            journal_filter = args[i + 1]
            i += 2
        elif args[i] == "--from" and i + 1 < len(args):
            year_from = int(args[i + 1])
            i += 2
        elif args[i] == "--email" and i + 1 < len(args):
            email = args[i + 1]
            i += 2
        else:
            print(f"Unknown argument: {args[i]}")
            print("Usage: python ncs_crawler.py [--catalog FILE] [--journal NAME] [--from YEAR] [--email EMAIL]")
            sys.exit(1)

    crawler = NCSCrawler(email)

    if catalog_path:
        # Catalog mode: crawl all issues from JSON file
        if not os.path.exists(catalog_path):
            print(f"Error: {catalog_path} not found")
            sys.exit(1)

        tasks = load_catalog(catalog_path, journal_filter, year_from)
        print(f"Loaded {len(tasks)} issues to crawl from {catalog_path}")
        if year_from:
            print(f"  Filtering from year ~{year_from}")
        if journal_filter:
            print(f"  Journal: {journal_filter}")

        # Group results by journal -> volume -> issue
        results_by_journal = {}
        for idx, (name, issn, vol, iss) in enumerate(tasks, 1):
            if idx % 100 == 0 or idx == len(tasks):
                print(f"\n--- Progress: {idx}/{len(tasks)} issues ---")

            articles = crawler.crawl_issue(name, issn, vol, iss, verbose=(idx % 50 == 0))

            if name not in results_by_journal:
                results_by_journal[name] = {}
            key = (vol, iss)
            results_by_journal[name][key] = articles

            # Save periodically (every 200 issues)
            if idx % 200 == 0:
                _save_results_to_folders(results_by_journal)

            time.sleep(0.5)

        # Final save
        _save_results_to_folders(results_by_journal)

    else:
        # Single-issue mode: crawl default issues
        for name, issn, vol, iss in DEFAULT_ISSUES:
            print(f"\n{'='*60}")
            print(f"  {name}  Vol {vol}, Issue {iss}")
            print(f"{'='*60}")

            results = crawler.crawl_issue(name, issn, vol, iss)

            if results:
                output_file = f"{name}_Vol{vol}_Issue{iss}.json"
                with open(output_file, "w", encoding="utf-8") as f:
                    json.dump(results, f, ensure_ascii=False, indent=4)
                print(f"\n  Saved: {output_file}")
            else:
                print(f"\n  No results")


def _save_results_to_folders(results_by_journal):
    """Save results into per-journal folders: Cell/, Nature/, Science/
    Each folder contains per-issue JSON files: Vol{vol}_Issue{iss}.json
    """
    for journal_name, issues_dict in results_by_journal.items():
        # Create journal folder
        folder = journal_name
        os.makedirs(folder, exist_ok=True)

        total_articles = 0
        total_authors = 0
        authors_with_affs = 0

        for (vol, iss), articles in issues_dict.items():
            if not articles:
                continue

            # Add volume/issue to each article
            for art in articles:
                art["volume"] = vol
                art["issue"] = iss

            # Save per-issue file
            output_file = os.path.join(folder, f"Vol{vol}_Issue{iss}.json")
            with open(output_file, "w", encoding="utf-8") as f:
                json.dump(articles, f, ensure_ascii=False, indent=2)

            total_articles += len(articles)
            total_authors += sum(len(art["authors"]) for art in articles)
            authors_with_affs += sum(
                1 for art in articles
                for a in art["authors"] if a["affiliations"]
            )

        if total_articles > 0:
            print(f"\n  {folder}/: {len(issues_dict)} issues, {total_articles} articles")
            print(f"  Authors: {total_authors}, with affiliations: {authors_with_affs} ({authors_with_affs/total_authors*100:.0f}%)")
        if total_authors > 0:
            print(f"  Affiliation coverage: {authors_with_affs/total_authors*100:.0f}%")


if __name__ == "__main__":
    main()
