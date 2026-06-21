"""
engine/workout_engine.py
──────────────────────────
Consumes the training_parameters produced by ProfileEngine (Axis 1 + Axis 2)
and turns them into an actual list of exercises (Axis 3: eligibility +
freshness rotation).

This module NEVER reads persona. It reads:
  - profile['training_parameters']['weekly_split']   (Axis 1)
  - profile['training_parameters']['difficulty']      (Axis 2 — driven by
    experience_level, this is the fix for the original bug)
  - equipment, age, injuries                          (Axis 3 — eligibility)
  - freshness_context                                 (rotation / cooldown)
"""
import os, json, random
from datetime import date

BASE    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX_PATH = os.path.join(BASE, 'data', 'exercises.json')

_exercises = None

def _load_exercises():
    global _exercises
    if _exercises is None:
        with open(EX_PATH, 'r') as f:
            _exercises = json.load(f)
    return _exercises


# ── Axis 3 inputs ──────────────────────────────────────────────────────────────
EQUIP_MAP = {
    'no_equipment': ['none', 'bodyweight'],
    'dumbbells':    ['none', 'bodyweight', 'dumbbells'],
    'full_gym':     ['none', 'bodyweight', 'dumbbells', 'gym', 'pullup_bar'],
}

INJURY_BLOCKS = {
    'knee':     ['legs'],
    'back':     ['back'],
    'shoulder': ['shoulders', 'chest'],
    'wrist':    ['chest', 'triceps', 'biceps'],
    'neck':     ['shoulders'],
}


def _eligible_pool(target_muscles: list, equipment_key: str,
                   difficulty_ceiling: int, injuries: list,
                   force_joint_friendly: bool) -> list:
    """Axis 3 — filter the full exercise DB down to what's usable today."""
    exercises_db  = _load_exercises()
    allowed_equip = EQUIP_MAP.get(equipment_key, EQUIP_MAP['no_equipment'])

    blocked_muscles = set()
    for inj in (injuries or []):
        blocked_muscles.update(INJURY_BLOCKS.get(inj, []))

    safe_muscles = [m for m in target_muscles if m not in blocked_muscles]
    if not safe_muscles:
        safe_muscles = ['core']  # always fall back to something trainable

    pool = []
    for ex in exercises_db:
        if ex['muscle'] not in safe_muscles:
            continue
        if not any(e in allowed_equip for e in ex['equipment']):
            continue
        if ex['difficulty'] > difficulty_ceiling:
            continue
        if force_joint_friendly and not ex.get('joint_friendly', True):
            continue
        pool.append(ex)

    return pool, safe_muscles


def _apply_freshness(pool: list, recent_exercise_ids: list,
                     recent_rotation_groups: dict) -> list:
    """
    Two-layer freshness:
      1. Exclude exercise IDs used in the last N sessions (hard exclude).
      2. Among muscles with rotation_group tags (chest/back/legs/shoulders),
         deprioritize sub-patterns trained very recently — e.g. don't give
         'flat_press' four days running even if individual exercise IDs differ.
    """
    recent_ids = set(recent_exercise_ids or [])
    fresh = [e for e in pool if e['id'] not in recent_ids]
    if len(fresh) < 3:
        fresh = pool  # relax if too few options remain

    # Rotation-group deprioritization (soft — only applied if it doesn't
    # empty the pool)
    if recent_rotation_groups:
        non_recent_group = [
            e for e in fresh
            if not e.get('rotation_group')
            or recent_rotation_groups.get(e['rotation_group'], 0) == 0
        ]
        if len(non_recent_group) >= 3:
            fresh = non_recent_group

    return fresh


def generate_workout(profile: dict, day_index: int,
                     injuries: list = None,
                     freshness_context: dict = None) -> dict:
    """
    Main entry point.

    Args:
      profile            : output of profile_engine.build_profile()
      day_index           : which day in this user's split rotation (0-based)
      injuries             : list like ['knee', 'shoulder']
      freshness_context    : {
          'recent_exercise_ids':   [...],   # last ~3 sessions
          'recent_rotation_groups':{ 'flat_press': 1, ... }  # group -> count
                                                                used in last
                                                                ~3 sessions
      }

    Returns: complete workout dict ready to store in user_protocols.workout
    """
    injuries = injuries or []
    freshness_context = freshness_context or {}

    tp          = profile['training_parameters']
    weekly_split= tp['weekly_split']
    difficulty  = tp['difficulty']          # Axis 2 — from experience_level
    user        = profile['user']
    age         = int(user.get('age', 25))
    equipment   = user.get('equipment', 'no_equipment')

    today_split = weekly_split[day_index % len(weekly_split)]
    target_muscles = today_split['muscles']

    force_joint_friendly = age >= 45 or len(injuries) >= 2

    pool, safe_muscles = _eligible_pool(
        target_muscles, equipment,
        difficulty['difficulty_ceiling'], injuries,
        force_joint_friendly,
    )

    pool = _apply_freshness(
        pool,
        freshness_context.get('recent_exercise_ids'),
        freshness_context.get('recent_rotation_groups'),
    )

    # ── Select exercises respecting compound:isolation ratio (Axis 2) ──
    seed = int(date.today().strftime('%Y%m%d')) + day_index + hash(user.get('goal', '')) % 1000
    rng = random.Random(seed)

    n_total      = difficulty['n_exercises']
    n_compound   = max(1, round(n_total * difficulty['compound_ratio']))
    n_isolation  = n_total - n_compound

    compounds  = [e for e in pool if e['category'] == 'compound']
    isolations = [e for e in pool if e['category'] != 'compound']

    def _pick_n_biased_toward_difficulty(items, n, rng):
        """
        Prefer exercises closest to the user's difficulty ceiling first
        (e.g. a Pro with ceiling=3 gets difficulty-3 lifts before
        difficulty-1 ones), while staying randomized WITHIN each tier so
        the exact exercise still rotates day to day.
        """
        tiers = {}
        for e in items:
            tiers.setdefault(e['difficulty'], []).append(e)
        result = []
        for diff_level in sorted(tiers.keys(), reverse=True):
            bucket = list(tiers[diff_level])
            rng.shuffle(bucket)
            result.extend(bucket)
            if len(result) >= n:
                break
        return result[:n]

    selected = []
    selected += _pick_n_biased_toward_difficulty(compounds, n_compound, rng)
    remaining_isolations = [e for e in isolations if e not in selected]
    selected += _pick_n_biased_toward_difficulty(remaining_isolations, n_isolation, rng)
    if len(selected) < n_total:
        extras = [e for e in pool if e not in selected]
        extras = _pick_n_biased_toward_difficulty(extras, n_total - len(selected), rng)
        selected += extras

    # ── Build final exercise list using Axis 2 sets/reps/rest ──
    lo_rep, hi_rep = difficulty['reps_range']
    base_rest      = difficulty['rest_sec']
    base_sets      = difficulty['sets']
    coaching_depth = difficulty['coaching_depth']

    plan_exercises = []
    total_calories = 0
    total_minutes  = 0

    for ex in selected:
        sets = max(ex['sets_range'][0], min(base_sets, ex['sets_range'][1]))
        reps = rng.randint(max(lo_rep, 1), max(hi_rep, lo_rep + 1))
        rest = base_rest if ex['category'] == 'compound' else max(30, base_rest - 15)

        cal_est = ex.get('calories_per_set', 10) * sets
        total_calories += cal_est
        total_minutes  += (sets * 45 + (sets - 1) * rest) / 60

        item = {
            'id':       ex['id'],
            'name':     ex['name'],
            'muscle':   ex['muscle'],
            'category': ex['category'],
            'sets':     sets,
            'reps':     reps,
            'rest_sec': rest,
            'home_alt': ex.get('home_alt', ex['name']),
        }
        # Coaching depth controls how much text the app needs to show —
        # newbies get full form cues, pros get a clean minimal card.
        if coaching_depth in ('detailed', 'standard'):
            item['instructions'] = ex['instructions']
        plan_exercises.append(item)

    total_minutes = round(total_minutes + len(selected) * 1.5)

    return {
        'date':              date.today().isoformat(),
        'day_index':         day_index,
        'split_name':        today_split['name'],
        'split_emoji':       today_split['emoji'],
        'muscle_groups':     safe_muscles,
        'exercises':         plan_exercises,
        'total_exercises':   len(plan_exercises),
        'estimated_minutes': total_minutes,
        'calories_burned':   round(total_calories * 1.4),
        'training_style':    difficulty['training_style'],
        'experience_level':  difficulty['experience_level_used'],
        'difficulty_ceiling':difficulty['difficulty_ceiling'],
        'age_override_applied': difficulty['age_override_applied'],
        'injuries_applied':  injuries,
        'equipment_used':    equipment,
        # exercise IDs + rotation groups used today — caller persists this
        # so tomorrow's freshness_context can be built from it
        'exercise_ids_used': [e['id'] for e in selected],
        'rotation_groups_used': list({
            e['rotation_group'] for e in selected if e.get('rotation_group')
        }),
    }


if __name__ == '__main__':
    import sys
    sys.path.insert(0, BASE)
    from engine.profile_engine import build_profile

    base_user = {
        'goal': 'build_muscle', 'gender': 'Male', 'age': 24,
        'height_cm': 175, 'weight_kg': 70, 'diet_type': 'standard',
        'activity_level': 'moderate', 'equipment': 'full_gym',
        'frequency': 4, 'region': 'indian',
    }
    for exp in ['newbie', 'intermediate', 'pro']:
        u = dict(base_user, experience_level=exp)
        profile = build_profile(u)
        w = generate_workout(profile, day_index=0)
        print(f"\n[{exp.upper()}] {w['split_name']} {w['split_emoji']} "
              f"| {w['total_exercises']} ex | ~{w['estimated_minutes']}min "
              f"| ceiling={w['difficulty_ceiling']}")
        for ex in w['exercises']:
            print(f"   {ex['name']:<26} {ex['sets']}x{ex['reps']:<3} "
                  f"rest:{ex['rest_sec']}s diff_cat:{ex['category']}")
