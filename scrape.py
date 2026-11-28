"""Daily scrape of fresh junior MERN / React / Node jobs in Mumbai, sent to the JobHunter app."""
import json
import os
import re
import sys
import time
import urllib.request

import pandas as pd
from jobspy import scrape_jobs

INGEST_URL = os.environ["INGEST_URL"]
INGEST_SECRET = os.environ["INGEST_SECRET"]
HOURS_OLD = int(os.environ.get("HOURS_OLD", "36"))
DRY = os.environ.get("DRY_RUN") == "1"

TERMS = ["MERN stack developer", "React developer", "Node.js developer", "Full stack developer", "Next.js developer"]
SITES = [("naukri", "Mumbai"), ("indeed", "Mumbai, Maharashtra"), ("linkedin", "Mumbai, Maharashtra")]

STACK = r"\b(react|reactjs|react\.js|node|nodejs|node\.js|mern|next\.?js|javascript|typescript|express)\b"
WRONG_TITLE = r"(?<!\w)(java|\.net|dotnet|c#|asp\.net|salesforce|php|laravel|python|django|data|android|ios|flutter|sap|qa|test|devops|ai|ml|blockchain|web ?3|intern|internship|trainee)(?!\w)"
SENIOR = r"\b(senior|sr\.?|lead|principal|architect|manager|head|staff|director|vp)\b"
HIGH_EXP = r"\b([4-9]|1[0-9])\s*(\+|-|to)?\s*\d*\s*(years|yrs)\b"
OTHER_CITY = r"\b(delhi|faridabad|gurgaon|gurugram|noida|bangalore|bengaluru|pune|hyderabad|chennai|kolkata|ahmedabad|indore|navi mumbai|thane)\b"
RECRUITER = r"\b(recruit\w*|consultan\w*|placement\w*|staffing|manpower|hr solutions|jobs|careers|talent|hiring|outsourcing)\b"
WESTERN = r"\b(mira road|bhayandar|dahisar|borivali|kandivali|malad|goregaon|jogeshwari|andheri|vile parle|santacruz|khar|bandra|bkc|mahim|matunga|dadar|prabhadevi|lower parel|worli|mahalaxmi|mumbai central|grant road|charni road|marine lines|churchgate|nariman point|ballard estate|fort|seepz|marol|chakala|saki naka|powai)\b"
SKILLS = ["React", "Next.js", "Node.js", "Express", "TypeScript", "JavaScript", "MongoDB", "PostgreSQL", "MySQL", "Redis", "AWS", "Docker", "REST", "GraphQL", "Tailwind", "Redux"]


def text(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)


def scrape() -> pd.DataFrame:
    frames = []
    for site, location in SITES:
        for term in TERMS:
            try:
                df = scrape_jobs(
                    site_name=[site], search_term=term, location=location,
                    country_indeed="India", hours_old=HOURS_OLD, results_wanted=20,
                    fetch_description=True, verbose=0,
                )
                df["site"] = site
                frames.append(df)
                print(f"{site:8} | {term:22} | {len(df):3} jobs")
            except Exception as e:  # one blocked search must not kill the run
                print(f"{site:8} | {term:22} | failed: {type(e).__name__}: {str(e)[:100]}")
            # LinkedIn answers bursts with 429, so give it room
            time.sleep(25 if site == "linkedin" else 3)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).drop_duplicates(subset=["job_url"])


def keep(row) -> bool:
    title, desc, loc, company = text(row.get("title")), text(row.get("description")), text(row.get("location")), text(row.get("company"))
    fits = re.search(STACK, title, re.I) or (
        re.search(STACK, desc, re.I) and re.search(r"full ?stack|web developer|software (engineer|developer)|sde", title, re.I)
    )
    if not fits or re.search(WRONG_TITLE, title, re.I):
        return False
    if re.search(SENIOR, title, re.I) or re.search(HIGH_EXP, title, re.I):
        return False
    if re.search(OTHER_CITY, title, re.I):
        return False
    if re.search(OTHER_CITY, loc, re.I) and not re.search(r"\bmumbai\b", loc, re.I):
        return False
    if re.search(RECRUITER, company, re.I):
        return False
    return True


def to_payload(row) -> dict:
    loc, desc = text(row.get("location")), text(row.get("description"))
    area = re.search(WESTERN, loc, re.I) or re.search(WESTERN, desc, re.I)
    emails = row.get("emails")
    emails = [e for e in re.split(r"[,\s]+", text(emails)) if "@" in e] if not isinstance(emails, list) else emails
    website = text(row.get("company_url_direct")) or None
    return {
        "company": text(row.get("company")).strip(),
        "title": text(row.get("title")).strip(),
        "area": area.group(0).title() if area else "",
        "location": re.sub(r",?\s*India$", "", loc).strip() or "Mumbai",
        "job_url": text(row.get("job_url_direct")) or text(row.get("job_url")),
        "site": row.get("site"),
        "date_posted": text(row.get("date_posted"))[:10],
        "emails": emails,
        "website": website,
        "skills": [s for s in SKILLS if re.search(rf"\b{re.escape(s)}\b", desc, re.I)][:6],
    }


def send(jobs: list[dict]) -> dict:
    url = INGEST_URL + ("?dry=1" if DRY else "")
    req = urllib.request.Request(
        url, data=json.dumps({"jobs": jobs}).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {INGEST_SECRET}"},
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.loads(res.read())


def main():
    df = scrape()
    print(f"\nscraped {len(df)} unique jobs")
    if df.empty:
        sys.exit(1)  # nothing at all usually means every site blocked us; fail so it shows in Actions
    kept = [to_payload(r) for _, r in df.iterrows() if keep(r)]
    print(f"kept {len(kept)} after filters")
    for j in kept:
        print(f"  - {j['company'][:30]:30} | {j['title'][:45]:45} | {j['area'] or j['location'][:20]} | {j['site']}")
    if not kept:
        return
    result = send(kept)
    print("\napp response:", json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
