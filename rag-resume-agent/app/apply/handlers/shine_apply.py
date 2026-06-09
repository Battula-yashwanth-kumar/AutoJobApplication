# app/apply/handlers/shine_apply.py
# app/apply/handlers/timesjobs_apply.py
#
# These are identical in structure to FounditApplyHandler.
# Only the profile dir, login URL, and selectors differ.
# The _dispatch() method is shared logic — ideal candidate for a
# PortalApplyMixin base class once all three are working.

class ShineApplyHandler(BaseHandler):
    ats_type    = "shine"
    _PROFILE    = "data/shine_profile"
    _HOME       = "https://www.shine.com"
    _LOGIN      = "https://www.shine.com/login/"

    # ... same structure as FounditApplyHandler
    # _dispatch() is identical — copy from Foundit



