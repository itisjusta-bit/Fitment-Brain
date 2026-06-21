"""
engine/coach_tips_engine.py
─────────────────────────────
Generates the "new day" coach message shown in the popup when the user
opens the app. Pure templates — zero API calls, zero cost, deterministic.

Priority order (first match wins):
  1. First day ever (no history)
  2. Streak milestone hit (7 / 14 / 30 / 60 / 90)
  3. Protection token consumed (streak saved)
  4. Streak broken / reset
  5. Discipline score improved vs yesterday
  6. Discipline score dropped vs yesterday
  7. Injury-adjusted plan note
  8. Generic motivational fallback (date-seeded, rotates daily)
"""
import random
from datetime import date

MILESTONES = [7, 14, 30, 60, 90, 180, 365]

_MILESTONE_MESSAGES = {
    7:   "🔥 7-day streak! You've officially built a habit. Keep showing up.",
    14:  "🔥 14 days straight! Your consistency is starting to compound.",
    30:  "🏆 30-day streak! A full month of discipline — this is who you are now.",
    60:  "🏆 60 days! Most people quit by week 2. You're built different.",
    90:  "👑 90-day streak! Quarter-year of consistency — your body is a different machine now.",
    180: "👑 6 months straight. This isn't a phase anymore — it's a lifestyle.",
    365: "🐐 365 days. One full year. Absolutely legendary.",
}

_FALLBACK_POOL = [
    "💪 Every rep today is a deposit in tomorrow's strength.",
    "🌿 Small consistent steps beat occasional heroics. Let's go.",
    "⚡ Your only competition is who you were yesterday.",
    "🎯 Show up, do the work, trust the process.",
    "🔥 Discipline is choosing what you want most over what you want now.",
    "🌱 Progress isn't always visible day to day — but it's happening.",
    "💯 The plan is ready. All that's left is the rep.",
]


def _first_day_message(profile: dict) -> str:
    name = profile.get('persona', {}).get('name', 'athlete')
    return (f"🎉 Welcome to your first day! You've been set up as a "
            f"{name}. Today's workout and meal plan are ready — let's build "
            f"the habit, one day at a time.")


def _injury_note(injuries: list) -> str:
    if not injuries:
        return None
    area = injuries[0]
    return (f"🩹 Noted your {area} — today's workout has been adjusted to "
            f"train safely around it. Keep recovering!")


def generate_coach_tip(context: dict) -> dict:
    """
    Args (context dict):
      is_first_day          : bool
      current_streak         : int
      streak_just_hit_milestone : bool
      streak_was_reset        : bool
      protection_token_used   : bool
      yesterday_score         : int or None
      today_score_so_far      : int (usually 0 at refresh time)
      injuries                : list[str]
      goal                    : str

    Returns: { 'message': str, 'category': str }
    """
    if context.get('is_first_day'):
        return {'message': _first_day_message(context.get('profile', {})), 'category': 'welcome'}

    streak = context.get('current_streak', 0)
    if context.get('streak_just_hit_milestone') and streak in MILESTONES:
        return {'message': _MILESTONE_MESSAGES[streak], 'category': 'milestone'}

    if context.get('protection_token_used'):
        return {
            'message': f"🛡️ Missed yesterday, but your streak protection kicked in — "
                       f"still at {streak} days! Token used, resets next Monday.",
            'category': 'protection',
        }

    if context.get('streak_was_reset'):
        return {
            'message': "🔄 Streak reset, but that's okay — today is a fresh start. "
                      "Every champion has had a day one. This is yours again.",
            'category': 'reset',
        }

    yesterday = context.get('yesterday_score')
    if yesterday is not None:
        if yesterday >= 85:
            return {
                'message': f"⭐ Yesterday you scored {yesterday}/100 — excellent discipline! "
                          f"Today's plan keeps that momentum going.",
                'category': 'score_high',
            }
        elif yesterday < 50:
            return {
                'message': f"📈 Yesterday was a {yesterday}/100 — today's a clean slate. "
                          f"Even one good meal logged moves the needle.",
                'category': 'score_low',
            }

    injuries = context.get('injuries', [])
    inj_note = _injury_note(injuries)
    if inj_note:
        return {'message': inj_note, 'category': 'injury'}

    # Deterministic daily rotation — same message all day for this user,
    # different message tomorrow, no randint() variance mid-day
    seed = int(date.today().strftime('%Y%m%d')) + hash(context.get('user_id', '')) % 1000
    rng = random.Random(seed)
    return {'message': rng.choice(_FALLBACK_POOL), 'category': 'motivational'}


if __name__ == '__main__':
    print(generate_coach_tip({'is_first_day': True, 'profile': {'persona': {'name': 'Gym Newbie'}}}))
    print(generate_coach_tip({'current_streak': 7, 'streak_just_hit_milestone': True}))
    print(generate_coach_tip({'protection_token_used': True, 'current_streak': 12}))
    print(generate_coach_tip({'streak_was_reset': True}))
    print(generate_coach_tip({'yesterday_score': 92, 'current_streak': 3}))
    print(generate_coach_tip({'yesterday_score': 35, 'current_streak': 1}))
    print(generate_coach_tip({'injuries': ['knee']}))
    print(generate_coach_tip({'user_id': 'abc123'}))
