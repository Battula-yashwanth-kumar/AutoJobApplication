# Central map of ats_type → handler class path.
# Imported by application_worker.py and portal passthrough handlers
# (foundit, shine, timesjobs) so the map is defined exactly once.
#
# To activate a new handler: uncomment its line here.
# Nothing else needs to change.

HANDLER_MAP: dict[str, str] = {
    # ── Platform-native apply ─────────────────────────────────────────────────
    "linkedin":        "app.apply.handlers.linkedin_easy_apply.LinkedInEasyApplyHandler",
    "naukri":          "app.apply.handlers.naukri_quick_apply.NaukriQuickApplyHandler",
    "indeed":          "app.apply.handlers.indeed_apply.IndeedApplyHandler",
    # "internshala":   disabled — OTP-only login, Playwright script needs update
    "wellfound":       "app.apply.handlers.wellfound_apply.WellfoundApplyHandler",

    # ── Portal passthrough handlers ───────────────────────────────────────────
    "foundit":         "app.apply.handlers.foundit_apply.FounditApplyHandler",
    # "shine":         disabled — login flow needs verification
    # "timesjobs":     disabled — login flow needs verification
    "hirist":          "app.apply.handlers.hirist_apply.HiristApplyHandler",

    # ── ATS handlers (uncomment as Days 16-20 complete) ───────────────────────
     "workday":       "app.apply.handlers.workday_handler.WorkdayHandler",
    "greenhouse":    "app.apply.handlers.greenhouse_handler.GreenhouseHandler",
    "lever":         "app.apply.handlers.lever_handler.LeverHandler",
    "icims":         "app.apply.handlers.icims_handler.IcimsHandler",
    "taleo":         "app.apply.handlers.taleo_handler.TaleoHandler",
    "smartrecruiters":"app.apply.handlers.smartrecruiters_handler.SmartRecruitersHandler",
    "ashby":         "app.apply.handlers.ashby_handler.AshbyHandler",
    "generic":       "app.apply.handlers.generic_handler.GenericHandler",
}
