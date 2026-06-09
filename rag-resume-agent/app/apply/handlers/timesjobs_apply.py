# app/apply/handlers/shine_apply.py
# app/apply/handlers/timesjobs_apply.py
#
# These are identical in structure to FounditApplyHandler.
# Only the profile dir, login URL, and selectors differ.
# The _dispatch() method is shared logic — ideal candidate for a
# PortalApplyMixin base class once all three are working.



class TimesJobsApplyHandler(BaseHandler):
    ats_type    = "timesjobs"
    _PROFILE    = "data/timesjobs_profile"
    _HOME       = "https://www.timesjobs.com"
    _LOGIN      = "https://www.timesjobs.com/candidate/login.html"

    # ... same structure
