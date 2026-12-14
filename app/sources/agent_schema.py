"""Shared TinyAgent output schema + goal text for listing pages that need a real browser."""

EVENT_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "organiser": {"type": "string"},
                    "event_url": {"type": "string"},
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "registration_deadline": {"type": "string"},
                    "mode": {"type": "string"},
                    "location": {"type": "string"},
                    "prize": {"type": "string"},
                    "eligibility": {"type": "string"},
                    "team_size": {"type": "string"},
                    "fee": {"type": "string"},
                    "themes": {"type": "array", "items": {"type": "string"}},
                    "registration_status": {"type": "string"},
                },
                "required": ["name", "event_url"],
            },
        }
    },
    "required": ["events"],
}

RULES = (
    "Rules: This is read-only. Do NOT log in, do NOT sign up, do NOT click register/apply buttons, do NOT submit any form. "
    "If a login wall or CAPTCHA appears, stop and return what you have. "
    "Copy every value exactly as shown on the page. If a value is not visible, return an empty string — never guess. "
    "event_url must be the full absolute URL of the event's own page (copy it from the card link). "
    "registration_status: copy the status text shown (e.g. 'Registrations open', '5 days left', 'Closed')."
)


def listing_goal(what: str, n: int, interests: list[str] | None = None) -> str:
    # interests are deliberately NOT part of the goal: ranking is done locally, so one agent run can be reused
    # (cached) across different profiles — fewer paid agent calls.
    return (
        f"{what} Scroll down to load more cards until you have collected about {n} upcoming events (or the list ends). "
        f"For each event card collect: name, organiser, event_url, start_date, end_date, registration_deadline, mode "
        f"(online/offline/hybrid), location, prize, eligibility, team_size, fee, themes, registration_status. "
        + RULES
    )
