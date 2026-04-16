import os
from apify_client import ApifyClient


def fetch_jobs(queries=None,locations=None):
    client = ApifyClient(os.getenv("APIFY_API_TOKEN"))

    if not queries:
       queries = os.getenv("JOB_QUERIES", "").split(",")
    if  not locations:
       locations = [os.getenv("JOB_LOCATION", "India")]
    max_jobs = int(os.getenv("MAX_JOBS", 11))

    all_jobs = []

    for query in queries:
        for location in locations:
            query = query.strip()

            print(f"Fetching jobs for: {query}")

            run_input = {
    "job_title": query,
    "location": location,
    "jobs_entries": max_jobs,
    "company_names": [],
    "experience_level": "2",
    "job_type": "F",
    "work_schedule": "1",
    "job_post_time": "",
    "start_jobs": 0,
       }

        # ✅ Correct actor
            run = client.actor("JkfTWxtpgfvcRQn3p").call(run_input=run_input)

            dataset = client.dataset(run["defaultDatasetId"])

            for item in dataset.iterate_items():
                  print(item)  # debug

                  all_jobs.append({
                "title": item.get("title") or item.get("job_title"),
                "company": item.get("company") or item.get("company_name"),
                "description": item.get("description") or item.get("job_description") or  " ",
                "link": item.get("url") or item.get("job_link") or item.get("job_url"),
                "query": query
                })

    return all_jobs