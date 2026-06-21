"""
engine/profile_engine.py
──────────────────────────
Converts raw onboarding data into everything downstream engines need:
  - BMR / TDEE / calorie & macro targets
  - Training parameters (Axis 1: WHAT to train, Axis 2: HOW HARD)
  - Persona (COSMETIC ONLY — deterministic lookup, zero influence on
    exercise/food selection. This replaces the old ML classifier.)

╔══════════════════════════════════════════════════════════════════╗
║  WHY NO ML MODEL HERE                                              ║
║  The old system ran 10 inputs through a trained classifier that    ║
║  collapsed them into 1 of 9 persona buckets, and the workout        ║
║  generator only ever looked at the bucket. Two users with the same ║
║  goal+equipment but different experience_level could land in the   ║
║  same bucket — so experience_level silently had zero effect.       ║
║                                                                      ║
║  FIX: experience_level (and every other input) is read DIRECTLY    ║
║  by WorkoutEngine and DietEngine. Persona is computed here only     ║
║  for display purposes (badge name / coach voice) and is never       ║
║  passed into generation logic.                                      ║
╚══════════════════════════════════════════════════════════════════╝
"""

# ── BMR / TDEE constants ──────────────────────────────────────────────────────
ACTIVITY_MULTIPLIERS = {
    'sedentary':   1.20,
    'light':       1.375,
    'moderate':    1.55,
    'active':      1.725,
    'very_active': 1.90,
}

GOAL_CALORIE_DELTA = {
    'lose_weight':     -450,
    'build_muscle':    +300,
    'stay_active':        0,
    'improve_stamina': -100,
}

GOAL_MACRO_SPLIT = {
    'lose_weight':     {'protein': 0.35, 'carbs': 0.40, 'fat': 0.25},
    'build_muscle':    {'protein': 0.30, 'carbs': 0.50, 'fat': 0.20},
    'stay_active':     {'protein': 0.25, 'carbs': 0.50, 'fat': 0.25},
    'improve_stamina': {'protein': 0.20, 'carbs': 0.60, 'fat': 0.20},
}

MEAL_DISTRIBUTION = {
    'breakfast':     0.25,
    'mid_morning':   0.10,
    'lunch':         0.35,
    'evening_snack': 0.10,
    'dinner':        0.20,
}

# Experience nudges protein ceiling slightly — more trained mass to support.
EXPERIENCE_PROTEIN_MULTIPLIER = {
    'newbie':       1.00,
    'intermediate': 1.05,
    'pro':          1.10,
}


# ── AXIS 1: WHAT to train — split structure by goal + frequency ──────────────
# Each split entry: { name, emoji, muscles[] }. The WorkoutEngine picks
# split[day_index % len(split)] to get today's target muscles.

_SPLIT_3_DAY = [
    {'name': 'Full Body A', 'emoji': '💪', 'muscles': ['chest', 'back', 'legs', 'core']},
    {'name': 'Full Body B', 'emoji': '🏋️', 'muscles': ['shoulders', 'back', 'legs', 'biceps', 'triceps']},
    {'name': 'Full Body C', 'emoji': '⚡', 'muscles': ['chest', 'legs', 'core', 'biceps', 'triceps']},
]

_SPLIT_4_DAY = [
    {'name': 'Push Day',   'emoji': '🔥', 'muscles': ['chest', 'shoulders', 'triceps']},
    {'name': 'Pull Day',   'emoji': '💪', 'muscles': ['back', 'biceps']},
    {'name': 'Leg Day',    'emoji': '🦵', 'muscles': ['legs', 'core']},
    {'name': 'Upper Body', 'emoji': '⚡', 'muscles': ['chest', 'back', 'shoulders', 'biceps', 'triceps']},
]

_SPLIT_5_DAY = [
    {'name': 'Chest Day',    'emoji': '💪', 'muscles': ['chest', 'triceps']},
    {'name': 'Back Day',     'emoji': '🏋️', 'muscles': ['back', 'biceps']},
    {'name': 'Leg Day',      'emoji': '🦵', 'muscles': ['legs']},
    {'name': 'Shoulder Day', 'emoji': '⚡', 'muscles': ['shoulders', 'core']},
    {'name': 'Arms Day',     'emoji': '🔥', 'muscles': ['biceps', 'triceps', 'core']},
]

_SPLIT_6_DAY = [
    {'name': 'Push A', 'emoji': '🔥', 'muscles': ['chest', 'shoulders', 'triceps']},
    {'name': 'Pull A', 'emoji': '💪', 'muscles': ['back', 'biceps']},
    {'name': 'Leg A',  'emoji': '🦵', 'muscles': ['legs']},
    {'name': 'Push B', 'emoji': '⚡', 'muscles': ['chest', 'shoulders', 'triceps']},
    {'name': 'Pull B', 'emoji': '🏋️', 'muscles': ['back', 'biceps', 'core']},
    {'name': 'Leg B',  'emoji': '🔥', 'muscles': ['legs', 'core']},
]

_LOW_IMPACT_SPLIT = [
    {'name': 'Upper Body (Low Impact)', 'emoji': '💪', 'muscles': ['chest', 'back', 'biceps', 'triceps', 'shoulders']},
    {'name': 'Lower Body (Low Impact)', 'emoji': '🦵', 'muscles': ['legs']},
    {'name': 'Core & Mobility',         'emoji': '🧘', 'muscles': ['core']},
]

_SPLITS_BY_FREQUENCY = {3: _SPLIT_3_DAY, 4: _SPLIT_4_DAY, 5: _SPLIT_5_DAY, 6: _SPLIT_6_DAY}


def get_weekly_split(frequency: int, age: int) -> list:
    """
    Axis 1 — returns the full week's split structure.
    Age 55+ forces low-impact split regardless of frequency requested
    (safety override — see get_difficulty_profile for the matching
    difficulty-ceiling override).
    """
    if age >= 55:
        return _LOW_IMPACT_SPLIT
    freq = max(3, min(6, int(frequency)))
    return _SPLITS_BY_FREQUENCY[freq]


# ── AXIS 2: HOW HARD — difficulty/volume profile by experience level ─────────
# This is the field that was previously getting silently ignored.
# It now directly controls: difficulty ceiling, sets, rep range, rest time,
# compound:isolation ratio, and exercise count per session.

EXPERIENCE_PARAMS = {
    'newbie': {
        'difficulty_ceiling': 1,
        'sets':               3,
        'reps_range':         [12, 15],
        'rest_sec':           90,
        'compound_ratio':     0.40,   # 40% compound, 60% isolation — easier to learn
        'n_exercises':        5,
        'coaching_depth':     'detailed',   # full instructions + form cues shown
    },
    'intermediate': {
        'difficulty_ceiling': 2,
        'sets':               4,
        'reps_range':         [8, 12],
        'rest_sec':           75,
        'compound_ratio':     0.55,
        'n_exercises':        6,
        'coaching_depth':     'standard',
    },
    'pro': {
        'difficulty_ceiling': 3,
        'sets':               5,
        'reps_range':         [5, 8],
        'rest_sec':           100,
        'compound_ratio':     0.65,   # pros do more heavy compounds
        'n_exercises':        7,
        'coaching_depth':     'minimal',   # just name + sets/reps, no hand-holding
    },
}

# Goal-based fine-tuning applied ON TOP of the experience baseline.
# This is intentionally a small, explainable nudge — not a full override —
# so the experience_level signal always remains dominant and visible.
_GOAL_ADJUSTMENTS = {
    'lose_weight':     {'reps_shift': +3, 'rest_shift': -15, 'style': 'endurance_circuit'},
    'improve_stamina': {'reps_shift': +4, 'rest_shift': -20, 'style': 'endurance_circuit'},
    'build_muscle':    {'reps_shift':  0, 'rest_shift':   0, 'style': 'hypertrophy'},
    'stay_active':     {'reps_shift': +1, 'rest_shift':   0, 'style': 'balanced'},
}


def get_difficulty_profile(experience_level: str, goal: str, age: int) -> dict:
    """
    Axis 2 — returns the full training-intensity profile.

    Safety overrides (cannot be bypassed by experience_level, on purpose —
    a 60-year-old who selects "Pro" still gets a capped difficulty ceiling):
        age >= 55           → ceiling capped at 1
        45 <= age < 55       → ceiling capped at 2
    """
    exp = experience_level if experience_level in EXPERIENCE_PARAMS else 'newbie'
    base = dict(EXPERIENCE_PARAMS[exp])  # copy, don't mutate the constant

    goal_adj = _GOAL_ADJUSTMENTS.get(goal, _GOAL_ADJUSTMENTS['stay_active'])
    lo, hi = base['reps_range']
    base['reps_range']   = [lo + goal_adj['reps_shift'], hi + goal_adj['reps_shift']]
    base['rest_sec']     = max(30, base['rest_sec'] + goal_adj['rest_shift'])
    base['training_style'] = goal_adj['style']

    # ── Age safety override (explicit, explainable, logged) ──
    original_ceiling = base['difficulty_ceiling']
    if age >= 55:
        base['difficulty_ceiling'] = 1
    elif age >= 45:
        base['difficulty_ceiling'] = min(base['difficulty_ceiling'], 2)

    base['age_override_applied'] = base['difficulty_ceiling'] != original_ceiling
    base['experience_level_used'] = exp
    return base


# ── Cosmetic Persona (deterministic, NOT ML, NOT used for generation) ────────

PERSONA_CATALOG = {
    'lean_beginner':      {'name': 'Lean Beginner',      'emoji': '🌱', 'desc': 'Starting your fitness journey with the fundamentals.'},
    'home_warrior':       {'name': 'Home Warrior',       'emoji': '🏠', 'desc': 'Consistent home training, building real strength.'},
    'gym_newbie':         {'name': 'Gym Newbie',         'emoji': '🆕', 'desc': 'Learning the gym ropes — compound lifts and good form.'},
    'intermediate_lifter':{'name': 'Intermediate Lifter','emoji': '💪', 'desc': 'Solid training age, pushing progressive overload.'},
    'advanced_athlete':   {'name': 'Advanced Athlete',   'emoji': '🏆', 'desc': 'High-performance training with precise programming.'},
    'busy_professional':  {'name': 'Busy Professional',  'emoji': '⏱️', 'desc': 'Efficient sessions that fit a packed schedule.'},
    'weight_loss_focus':  {'name': 'Weight Loss Focus',  'emoji': '🔥', 'desc': 'Cardio-forward training with a calorie-smart plan.'},
    'senior_fit':         {'name': 'Senior Fit',         'emoji': '🌿', 'desc': 'Joint-friendly training to stay strong and mobile.'},
    'dedicated_toner':    {'name': 'Dedicated Toner',    'emoji': '✨', 'desc': 'Toning and conditioning with balanced nutrition.'},
}


def get_persona(user: dict) -> dict:
    """
    COSMETIC ONLY. Simple, fully explainable if/elif chain — no model,
    no probability, no bottleneck. Used purely for badge name + coach
    voice; WorkoutEngine and DietEngine never read this.
    """
    age      = int(user.get('age', 25))
    goal     = user.get('goal', 'stay_active')
    exp      = user.get('experience_level', 'newbie')
    gender   = user.get('gender', 'Other')
    equip    = user.get('equipment', 'no_equipment')
    activity = user.get('activity_level', 'moderate')
    bmi      = _safe_bmi(user)

    if age >= 55:
        key = 'senior_fit'
    elif goal == 'lose_weight' and bmi and bmi >= 27:
        key = 'weight_loss_focus'
    elif exp == 'pro' and goal == 'build_muscle' and equip == 'full_gym':
        key = 'advanced_athlete'
    elif exp == 'intermediate' and equip == 'full_gym':
        key = 'intermediate_lifter'
    elif equip == 'full_gym' and exp == 'newbie':
        key = 'gym_newbie'
    elif equip in ('dumbbells', 'no_equipment') and goal == 'build_muscle':
        key = 'home_warrior'
    elif activity in ('sedentary', 'light') and goal == 'stay_active':
        key = 'busy_professional'
    elif gender == 'Female' and goal in ('stay_active', 'lose_weight'):
        key = 'dedicated_toner'
    else:
        key = 'lean_beginner'

    entry = PERSONA_CATALOG[key]
    return {'id': key, 'name': entry['name'], 'emoji': entry['emoji'], 'description': entry['desc']}


def _safe_bmi(user: dict):
    try:
        h = float(user['height_cm']) / 100
        w = float(user['weight_kg'])
        return round(w / (h * h), 1)
    except Exception:
        return None


# ── BMR / TDEE / Macro targets ────────────────────────────────────────────────

def calc_bmr(weight_kg: float, height_cm: float, age: int, gender: str) -> float:
    """Mifflin-St Jeor equation."""
    if gender.lower().startswith('m'):
        return 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
    elif gender.lower().startswith('f'):
        return 10 * weight_kg + 6.25 * height_cm - 5 * age - 161
    else:
        male   = 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
        female = 10 * weight_kg + 6.25 * height_cm - 5 * age - 161
        return (male + female) / 2


def calc_tdee(bmr: float, activity_level: str) -> float:
    return bmr * ACTIVITY_MULTIPLIERS.get(activity_level, 1.55)


def calc_diet_targets(tdee: float, goal: str, experience_level: str) -> dict:
    cal_target = max(1200, tdee + GOAL_CALORIE_DELTA.get(goal, 0))
    split = GOAL_MACRO_SPLIT.get(goal, GOAL_MACRO_SPLIT['stay_active'])

    protein_mult = EXPERIENCE_PROTEIN_MULTIPLIER.get(experience_level, 1.0)
    protein_g = round((cal_target * split['protein']) / 4 * protein_mult)
    carbs_g   = round((cal_target * split['carbs'])   / 4)
    fat_g     = round((cal_target * split['fat'])     / 9)

    return {
        'calories':  round(cal_target),
        'protein_g': int(protein_g),
        'carbs_g':   int(carbs_g),
        'fat_g':     int(fat_g),
        'meal_calories': {k: round(cal_target * v) for k, v in MEAL_DISTRIBUTION.items()},
    }


# ── Main entry point ──────────────────────────────────────────────────────────

def build_profile(user: dict) -> dict:
    """
    The ONLY function other engines should call.

    Required user fields:
      goal, gender, age, height_cm, weight_kg, diet_type,
      activity_level, equipment, frequency, region, experience_level

    Returns:
      {
        bmr, tdee,
        diet_targets: {...},
        training_parameters: {
            weekly_split: [...],          ← Axis 1
            difficulty: {...}             ← Axis 2
        },
        persona: {...},                   ← cosmetic only
        user: {...original input...}
      }
    """
    age    = int(user.get('age', 25))
    exp    = user.get('experience_level', 'newbie')
    goal   = user.get('goal', 'stay_active')

    bmr  = calc_bmr(float(user['weight_kg']), float(user['height_cm']), age, user.get('gender', 'Other'))
    tdee = calc_tdee(bmr, user.get('activity_level', 'moderate'))
    diet_targets = calc_diet_targets(tdee, goal, exp)

    weekly_split = get_weekly_split(int(user.get('frequency', 4)), age)
    difficulty   = get_difficulty_profile(exp, goal, age)

    persona = get_persona(user)

    return {
        'bmr':  round(bmr),
        'tdee': round(tdee),
        'diet_targets': diet_targets,
        'training_parameters': {
            'weekly_split': weekly_split,
            'difficulty':   difficulty,
        },
        'persona': persona,
        'user': user,
    }


if __name__ == '__main__':
    # Quick sanity check — same inputs, only experience_level differs
    base = {
        'goal': 'build_muscle', 'gender': 'Male', 'age': 24,
        'height_cm': 175, 'weight_kg': 70, 'diet_type': 'standard',
        'activity_level': 'moderate', 'equipment': 'full_gym',
        'frequency': 4, 'region': 'indian',
    }
    for exp in ['newbie', 'intermediate', 'pro']:
        u = dict(base, experience_level=exp)
        p = build_profile(u)
        d = p['training_parameters']['difficulty']
        print(f"\n[{exp.upper()}]")
        print(f"  Persona       : {p['persona']['name']}")
        print(f"  Difficulty cap: {d['difficulty_ceiling']}")
        print(f"  Sets x Reps   : {d['sets']} x {d['reps_range']}")
        print(f"  Rest          : {d['rest_sec']}s")
        print(f"  Compound ratio: {d['compound_ratio']}")
        print(f"  N exercises   : {d['n_exercises']}")
        print(f"  Protein target: {p['diet_targets']['protein_g']}g")
