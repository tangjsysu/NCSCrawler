"""
Generate journal_issues.json - catalog of all volume/issue pairs for Cell, Science, Nature.
Uses OpenAlex API with async parallel requests.
"""

import asyncio
import httpx
import json
import sys

EMAIL = "tangj79sysu@163.com"

JOURNALS = {
    "Cell":    {"issn": "0092-8674"},
    "Science": {"issn": "0036-8075"},
    "Nature":  {"issn": "0028-0836"},
}

# Concurrency limit for API requests
CONCURRENCY = 10
OPENALEX_API = "https://api.openalex.org/works"


async def fetch_volumes(client, issn, journal_name, email):
    """Get all volumes for a journal via OpenAlex group_by."""
    all_volumes = set()

    # OpenAlex limits group_by to 200 results, so we split by year ranges
    year_ranges = [
        ("1800-1990",),
        ("1990-2000",),
        ("2000-2010",),
        ("2010-2020",),
        ("2020-2027",),
    ]

    for (year_range,) in year_ranges:
        url = OPENALEX_API
        params = {
            "filter": f"primary_location.source.issn:{issn},publication_year:{year_range}",
            "group_by": "biblio.volume",
            "mailto": email,
        }
        try:
            resp = await client.get(url, params=params, timeout=30.0)
            if resp.status_code == 200:
                groups = resp.json().get("group_by", [])
                for g in groups:
                    vol = g.get("key", "")
                    if vol and vol.isdigit():
                        all_volumes.add(vol)
        except Exception as e:
            print(f"  Error fetching {journal_name} volumes ({year_range}): {e}")

    volumes = sorted(all_volumes, key=int)
    print(f"  {journal_name}: {len(volumes)} volumes ({volumes[0] if volumes else '?'}-{volumes[-1] if volumes else '?'})")
    return volumes


async def fetch_issues_for_volume(client, issn, volume, semaphore, email):
    """Get all issues for a specific volume."""
    async with semaphore:
        url = OPENALEX_API
        params = {
            "filter": f"primary_location.source.issn:{issn},biblio.volume:{volume}",
            "group_by": "biblio.issue",
            "mailto": email,
        }
        try:
            resp = await client.get(url, params=params, timeout=20.0)
            if resp.status_code == 200:
                groups = resp.json().get("group_by", [])
                issues = sorted(
                    [g["key"] for g in groups if g.get("key", "").isdigit()],
                    key=int,
                )
                return issues
        except Exception:
            pass
        return []


async def fetch_all_issues(client, journal_name, issn, volumes, email):
    """Get issues for all volumes of a journal."""
    semaphore = asyncio.Semaphore(CONCURRENCY)
    results = {}

    # Process in batches to avoid overwhelming the API
    batch_size = 50
    total_issues = 0

    for batch_start in range(0, len(volumes), batch_size):
        batch = volumes[batch_start:batch_start + batch_size]
        tasks = [
            fetch_issues_for_volume(client, issn, vol, semaphore, email)
            for vol in batch
        ]
        batch_results = await asyncio.gather(*tasks)

        for vol, issues in zip(batch, batch_results):
            if issues:
                results[vol] = issues
                total_issues += len(issues)

        progress = min(batch_start + batch_size, len(volumes))
        print(f"  {journal_name}: {progress}/{len(volumes)} volumes processed, {total_issues} issues so far")

    return results


async def main(email):
    catalog = {}

    async with httpx.AsyncClient(verify=False) as client:
        for journal_name, info in JOURNALS.items():
            issn = info["issn"]
            print(f"\n=== {journal_name} (ISSN {issn}) ===")

            # Step 1: Get all volumes
            volumes = await fetch_volumes(client, issn, journal_name, email)

            if not volumes:
                print(f"  No volumes found for {journal_name}")
                continue

            # Step 2: Get issues for each volume
            print(f"  Fetching issues for {len(volumes)} volumes...")
            vol_issues = await fetch_all_issues(client, journal_name, issn, volumes, email)

            catalog[journal_name] = {
                "issn": issn,
                "volumes": vol_issues,
            }

    # Save catalog
    output_file = "journal_issues.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)

    # Summary
    print(f"\n{'='*60}")
    print(f"  Saved: {output_file}")
    for name, info in catalog.items():
        total_issues = sum(len(v) for v in info["volumes"].values())
        print(f"  {name}: {len(info['volumes'])} volumes, {total_issues} issues")


if __name__ == "__main__":
    # Parse arguments
    args = sys.argv[1:]
    email = EMAIL

    i = 0
    while i < len(args):
        if args[i] == "--email" and i + 1 < len(args):
            email = args[i + 1]
            i += 2
        else:
            print(f"Unknown argument: {args[i]}")
            print("Usage: python generate_catalog.py [--email EMAIL]")
            sys.exit(1)

    asyncio.run(main(email))
