"""What the scheduler sends, and when. Pure functions: no database, no clock.

Messaging policy (docs/CLAUDE.md):
- At most `max_daily_messages` (3) service-started messages a day; safety excluded.
- Medicine reminders are grouped: a morning message (doses before 5 PM) and an
  evening message (doses from 5 PM), at her chosen reminder times. Visit reminders
  ride along: "today" in the morning message, "tomorrow" in the evening one.
- Check-ins are optional, at her time, every `checkin_every_days` days.
- After she says she feels low: one small step a day for a few days (app/support/mood.py),
  the least important message when the daily limit bites.
- Check-up visits: the evening before, the reminder adds how to get her report (REPORT /
  SHARE). The morning after, one question: did she go? (1 yes / 2 no, read by code; "no"
  alerts her health worker and her report shows the visit as missed). While that answer is
  awaited, no check-in is sent, so a "1" can only mean one thing.
- Text comes from fixed templates filled from her VERIFIED plan, never from the
  model, so a reminder cannot invent a medicine or a time.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.agent import replies
from app.models import MessageKind

EVENING_FROM = time(17, 0)  # doses from 5 PM go in the evening message
GRACE = timedelta(minutes=60)  # a slot missed by up to an hour (restart) still goes out
GOOD_STREAK_FOR_LESS_OFTEN = 5
VISIT_ASK_DAYS = 3  # ask "did you go?" up to this many days after the visit date

MONTHS_KN = ["ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್", "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್",
             "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"]  # fmt: skip


@dataclass(frozen=True)
class MedView:
    name: str
    dose: str
    times: tuple[str, ...]  # "HH:MM"
    instructions: str | None = None
    start: date | None = None
    end: date | None = None

    def running(self, day: date) -> bool:
        return (self.start is None or self.start <= day) and (self.end is None or day <= self.end)


@dataclass(frozen=True)
class ApptView:
    id: int
    title: str
    day: date
    at: time | None = None
    location: str | None = None


@dataclass(frozen=True)
class MotherView:
    name: str
    morning: time
    evening: time
    checkin_enabled: bool
    checkin_time: time | None
    checkin_every_days: int
    support_from: date | None = None


@dataclass
class Planned:
    key: str  # unique per mother: never sent twice
    kind: MessageKind
    text: str
    priority: int  # lower is more important when the daily limit bites
    pending: str | None = None  # her answer to this message is read by code ("visit:<id>")


# ---------------------------------------------------------------- formatting


def hm(t: time | str) -> str:
    """'20:00' -> '8 PM', '08:30' -> '8:30 AM'."""
    t = time.fromisoformat(t) if isinstance(t, str) else t
    hour = t.hour % 12 or 12
    suffix = "AM" if t.hour < 12 else "PM"
    return f"{hour}:{t.minute:02d} {suffix}" if t.minute else f"{hour} {suffix}"


def hm_kn(t: time | str) -> str:
    t = time.fromisoformat(t) if isinstance(t, str) else t
    part = "ಬೆಳಿಗ್ಗೆ" if 4 <= t.hour < 12 else "ಮಧ್ಯಾಹ್ನ" if t.hour < 17 else "ಸಂಜೆ" if t.hour < 19 else "ರಾತ್ರಿ"
    hour = t.hour % 12 or 12
    return f"{part} {hour}:{t.minute:02d}" if t.minute else f"{part} {hour}"


def day_en(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


def day_kn(d: date) -> str:
    return f"{MONTHS_KN[d.month - 1]} {d.day}"


def _doses(meds: list[MedView], day: date, evening: bool) -> list[tuple[str, list[MedView]]]:
    by_time: dict[str, list[MedView]] = {}
    for med in meds:
        if not med.running(day):
            continue
        for t in med.times:
            if (time.fromisoformat(t) >= EVENING_FROM) == evening:
                by_time.setdefault(t, []).append(med)
    return sorted(by_time.items())


def _dose_lines(doses: list[tuple[str, list[MedView]]], kn: bool) -> str:
    lines = []
    for t, meds in doses:
        names = ", ".join(f"{m.name} ({m.dose})" for m in meds)
        lines.append(f"• {hm_kn(t) if kn else hm(t)}: {names}")
    return "\n".join(lines)


def _appt_line(appt: ApptView, when_kn: str, when_en: str) -> tuple[str, str]:
    at_kn = f" {hm_kn(appt.at)}" if appt.at else ""
    at_en = f" at {hm(appt.at)}" if appt.at else ""
    where = f", {appt.location}" if appt.location else ""
    return (f"📅 {when_kn}{at_kn}: {appt.title}{where}", f"📅 {when_en}{at_en}: {appt.title}{where}")


def reminder_text(name: str, doses: list[tuple[str, list[MedView]]], appts: list[tuple[ApptView, str, str]],
                  evening: bool) -> str:  # fmt: skip
    hello_kn = f"ನಮಸ್ಕಾರ {name}." if evening else f"ಶುಭೋದಯ {name}!"
    hello_en = f"Good evening {name}." if evening else f"Good morning {name}!"
    kn = [hello_kn]
    en = [hello_en]
    if doses:
        kn += ["ಇಂದಿನ ಔಷಧಿಗಳು:" if not evening else "ಇಂದು ರಾತ್ರಿಯ ಔಷಧಿಗಳು:", _dose_lines(doses, kn=True)]
        en += ["Your medicines today:" if not evening else "Your medicines tonight:", _dose_lines(doses, kn=False)]
    for appt, when_kn, when_en in appts:
        line_kn, line_en = _appt_line(appt, when_kn, when_en)
        kn.append(line_kn)
        en.append(line_en)
    if evening and appts:  # the visit is tomorrow: how to take her report along
        kn.append(replies.VISIT_REPORT_HINT_KN)
        en.append(replies.VISIT_REPORT_HINT_EN)
    kn.append("ತೊಂದರೆ ಇದ್ದರೆ ಯಾವಾಗ ಬೇಕಾದರೂ ಬರೆಯಿರಿ.")
    en.append("Message me any time if something is wrong.")
    return replies.bilingual("\n".join(kn), "\n".join(en))


# ---------------------------------------------------------------- what is due


def _within(slot: time, now: datetime) -> bool:
    start = datetime.combine(now.date(), slot, tzinfo=now.tzinfo)
    return start <= now < start + GRACE


def due_messages(
    mother: MotherView,
    meds: list[MedView],
    appts: list[ApptView],
    now: datetime,  # local (IST) time
    last_checkin_day: date | None,
    awaiting_answer: bool = False,  # a question of ours (visit, call offer, share) waits for her answer
    visit_pending: bool = False,  # the "did you go?" answer in particular
) -> list[Planned]:
    today = now.date()
    planned: list[Planned] = []

    # The morning after a visit (or up to 3 days later, if something else was waiting): did she go?
    past = sorted((a for a in appts if today - timedelta(days=VISIT_ASK_DAYS) <= a.day < today), key=lambda a: a.day)
    if past and not awaiting_answer and _within(mother.morning, now):
        a = past[0]
        planned.append(Planned(
            key=f"visit-{a.id}", kind=MessageKind.reminder, priority=1, pending=f"visit:{a.id}",
            text=replies.VISIT_ASK.format(name=mother.name, title=a.title, day_kn=day_kn(a.day), day_en=day_en(a.day)),
        ))  # fmt: skip

    if _within(mother.morning, now):
        doses = _doses(meds, today, evening=False)
        todays = [(a, "ಇಂದು", "Today") for a in appts if a.day == today]
        if doses or todays:
            planned.append(Planned(
                key=f"med-morning-{today}", kind=MessageKind.reminder, priority=1 if todays else 2,
                text=reminder_text(mother.name, doses, todays, evening=False),
            ))  # fmt: skip

    if _within(mother.evening, now):
        doses = _doses(meds, today, evening=True)
        tomorrows = [(a, "ನಾಳೆ", "Tomorrow") for a in appts if a.day == today + timedelta(days=1)]
        if doses or tomorrows:
            planned.append(Planned(
                key=f"med-evening-{today}", kind=MessageKind.reminder, priority=1 if tomorrows else 2,
                text=reminder_text(mother.name, doses, tomorrows, evening=True),
            ))  # fmt: skip

    if mother.checkin_enabled and mother.checkin_time and not visit_pending and _within(mother.checkin_time, now):
        every = max(1, mother.checkin_every_days)
        if last_checkin_day is None or (today - last_checkin_day).days >= every:
            planned.append(Planned(key=f"checkin-{today}", kind=MessageKind.checkin, priority=3,
                                   text=replies.CHECKIN_QUESTION.format(name=mother.name)))  # fmt: skip

    from app.support.mood import SUPPORT_TIME, tip_for  # local: mood imports the database layer

    tip = tip_for(mother.support_from, today)
    if tip and _within(SUPPORT_TIME, now):
        planned.append(Planned(key=f"support-{today}", kind=MessageKind.support, priority=4, text=tip))
    return planned


def apply_daily_limit(planned: list[Planned], sent_today: int, limit: int) -> tuple[list[Planned], list[Planned]]:
    """Most important first; anything past the limit is held (not sent)."""
    room = max(0, limit - sent_today)
    ordered = sorted(planned, key=lambda p: p.priority)
    return ordered[:room], ordered[room:]


# ---------------------------------------------------------------- plan summary (end of onboarding)


def plan_summary(name: str, meds: list[MedView], appts: list[ApptView], today: date,
                 morning: time, evening: time) -> str:  # fmt: skip
    """Her verified plan in a few lines, sent when onboarding finishes."""
    current = [m for m in meds if m.end is None or m.end >= today]
    timed = _doses(current, today, evening=False) + _doses(current, today, evening=True)
    as_needed = [m for m in current if not m.times]
    upcoming = sorted((a for a in appts if a.day >= today), key=lambda a: a.day)[:2]

    kn = [f"{name}, ನಿಮ್ಮ ಯೋಜನೆ (ನರ್ಸ್ ಪರಿಶೀಲಿಸಿದ್ದು):"]
    en = [f"{name}, here is your plan (checked by your nurse):"]
    if timed:
        kn += ["💊 ಔಷಧಿಗಳು:", _dose_lines(timed, kn=True)]
        en += ["💊 Medicines:", _dose_lines(timed, kn=False)]
    if as_needed:
        kn.append("💊 ಬೇಕಾದಾಗ ಮಾತ್ರ: " + ", ".join(m.name for m in as_needed))
        en.append("💊 Only when needed: " + ", ".join(m.name for m in as_needed))
    for a in upcoming:
        line_kn, line_en = _appt_line(a, day_kn(a.day), day_en(a.day))
        kn.append(line_kn)
        en.append(line_en)
    kn.append(f"ನಾನು {hm_kn(morning)} ಮತ್ತು {hm_kn(evening)} ಕ್ಕೆ ನೆನಪಿಸುತ್ತೇನೆ. ಯಾವಾಗ ಬೇಕಾದರೂ ಪ್ರಶ್ನೆ ಕೇಳಿ. "
              "ಆಯ್ಕೆಗಳಿಗೆ HELP ಕಳುಹಿಸಿ.")  # fmt: skip
    en.append(f"I will remind you at {hm(morning)} and {hm(evening)}. Ask me anything about your plan. "
              "Send HELP for options.")  # fmt: skip
    return replies.bilingual("\n".join(kn), "\n".join(en))
