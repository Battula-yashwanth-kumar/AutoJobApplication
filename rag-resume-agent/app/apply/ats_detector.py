# Detects which ATS a job URL belongs to by URL pattern matching.
# Add new patterns here as new ATS handlers are built

import re

ATS_PATTERNS: list[tuple[str, str]] = [
    # (regex_pattern, ats_type)
    (r"myworkdayjobs\.com",         "workday"),
    (r"wd\d+\.myworkday\.com",      "workday"),
    (r"boards\.greenhouse\.io",     "greenhouse"),
    (r"greenhouse\.io",             "greenhouse"),
    (r"jobs\.lever\.co",            "lever"),
    (r"lever\.co",                  "lever"),
    (r"\.icims\.com",               "icims"),
    (r"taleo\.net",                 "taleo"),
    (r"jobs\.smartrecruiters\.com", "smartrecruiters"),
    (r"smartrecruiters\.com",       "smartrecruiters"),
    (r"jobs\.ashbyhq\.com",         "ashby"),
    (r"ashbyhq\.com",               "ashby"),
    # Platform-native apply (handlers built Days 10-12)
    (r"linkedin\.com/jobs",         "linkedin"),
    (r"naukri\.com",                "naukri"),
    (r"indeed\.com",                "indeed"),
    (r"internshala\.com",           "internshala"),
    (r"wellfound\.com",             "wellfound"),
    (r"foundit\.in",        "foundit"),
(r"shine\.com",         "shine"),
(r"timesjobs\.com",     "timesjobs"),
(r"monsterindia\.com",  "foundit"),   # Foundit's old domain still in some links
    # Indian portal passthrough — has dedicated handler
    (r"hirist\.tech",               "hirist"),
    (r"hirist\.com",                "hirist"),
    # Notify-only platforms — worker skips auto-apply
    (r"toptal\.com",                "notify_only"),
    (r"upwork\.com",                "notify_only"),
]

def detect_ats(url:str)->str:
    """Returns the ATS type string for a given job url.
    Falls back to 'generic if no pattern matches.
    Args:
        url (str): _description_

    Returns:
        str: _description_
    """
    if not url:
        return "generic"
    for pattern, ats_type in ATS_PATTERNS:
        if re.search(pattern,url,re.IGNORECASE):
            return ats_type
    return "generic"

def is_notify_only(url:str)->bool:
    return detect_ats(url) == "notify_only"


def is_easy_apply_platform(url: str) -> bool:
    """True for platforms with a native one-click apply (built Days 10-12)."""
    return detect_ats(url) in {"linkedin", "naukri", "indeed", "internshala", "wellfound"}