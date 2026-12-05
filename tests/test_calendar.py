from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from mirror_agenda.model import Event
from mirror_agenda.sources.calendar import merge, parse_events

TZ = ZoneInfo("America/Los_Angeles")

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:standup
SUMMARY:Standup
DTSTART;TZID=America/New_York:20261102T120000
DTEND;TZID=America/New_York:20261102T123000
RRULE:FREQ=DAILY
END:VEVENT
BEGIN:VEVENT
UID:allday
SUMMARY:Trash pickup
DTSTART;VALUE=DATE:20261207
DTEND;VALUE=DATE:20261208
END:VEVENT
BEGIN:VEVENT
UID:utc
SUMMARY:Dentist
LOCATION:450 Sutter St
DTSTART:20261207T163000Z
DTEND:20261207T171500Z
END:VEVENT
BEGIN:VEVENT
UID:cancelled
SUMMARY:Cancelled thing
STATUS:CANCELLED
DTSTART:20261207T180000Z
DTEND:20261207T190000Z
END:VEVENT
BEGIN:VEVENT
UID:floating
SUMMARY:Floating
DTSTART:20261207T200000
DTEND:20261207T203000
END:VEVENT
END:VCALENDAR
"""


def events_on(year, month, day):
    start = datetime(year, month, day, tzinfo=TZ)
    found = parse_events(ICS, start, start + timedelta(days=1), TZ)
    return {e.title: e for e in found}


def test_recurring_event_is_expanded_and_converted_to_local_time():
    standup = events_on(2026, 12, 7)["Standup"]
    assert (standup.start.hour, standup.start.minute) == (9, 0)  # noon Eastern
    assert standup.start.tzinfo is TZ
    assert not standup.all_day


def test_all_day_event():
    trash = events_on(2026, 12, 7)["Trash pickup"]
    assert trash.all_day
    assert trash.end - trash.start == timedelta(days=1)
    assert "Trash pickup" not in events_on(2026, 12, 8)


def test_utc_event_and_location():
    dentist = events_on(2026, 12, 7)["Dentist"]
    assert (dentist.start.hour, dentist.start.minute) == (8, 30)
    assert dentist.location == "450 Sutter St"


def test_cancelled_events_are_dropped():
    assert "Cancelled thing" not in events_on(2026, 12, 7)


def test_floating_time_uses_display_zone():
    assert events_on(2026, 12, 7)["Floating"].start.hour == 20


def test_recurrence_keeps_wall_time_across_dst_change():
    # US clocks changed on 2026-11-01; the series is defined in New York time.
    before = events_on(2026, 11, 2)["Standup"].start
    after = events_on(2026, 12, 7)["Standup"].start
    assert before.hour == after.hour == 9


def test_events_are_stamped_with_calendar_name():
    start = datetime(2026, 12, 7, tzinfo=TZ)
    found = parse_events(ICS, start, start + timedelta(days=1), TZ, "Family")
    assert found and all(e.calendar == "Family" for e in found)


def test_merge_keeps_shared_invite_once_from_first_calendar():
    def at(hour):
        return datetime(2026, 12, 7, hour, tzinfo=TZ)

    family = [Event("Dinner", at(18), at(19), calendar="Family"), Event("Swim", at(9), at(10), calendar="Family")]
    mine = [Event("Dinner", at(18), at(19), calendar="Me"), Event("Swim", at(15), at(16), calendar="Me")]
    merged = merge([family, mine])
    assert [(e.title, e.start.hour, e.calendar) for e in merged] == [
        ("Swim", 9, "Family"),
        ("Swim", 15, "Me"),
        ("Dinner", 18, "Family"),
    ]
