"""
engine/diet_engine.py
────────────────────────
Turns the macro targets from ProfileEngine into an actual 5-meal Indian
food plan, respecting diet_type (hard filter), region (soft priority),
fasting mode, and freshness (excluding recently-used foods).
"""
import os, json, random, sys
from datetime import date

BASE      = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOOD_PATH = os.path.join(BASE, 'data', 'foods_indian.json')
sys.path.insert(0, BASE)
from engine.profile_engine import MEAL_DISTRIBUTION

_foods = None

def _load_foods():
    global _foods
    if _foods is None:
        with open(FOOD_PATH, 'r') as f:
            _foods = json.load(f)
    return _foods


MEAL_CONFIG = [
    {'key': 'breakfast',     'label': 'Breakfast',     'time': '7:30 AM',  'emoji': '🌅', 'category': 'breakfast'},
    {'key': 'mid_morning',   'label': 'Mid-Morning',   'time': '10:30 AM', 'emoji': '🍎', 'category': 'snack'},
    {'key': 'lunch',         'label': 'Lunch',         'time': '1:00 PM',  'emoji': '🍽️', 'category': 'lunch'},
    {'key': 'evening_snack', 'label': 'Evening Snack', 'time': '5:30 PM',  'emoji': '🥜', 'category': 'snack'},
    {'key': 'dinner',        'label': 'Dinner',        'time': '8:00 PM',  'emoji': '🌙', 'category': 'dinner'},
]

DIET_FILTER = {
    'standard':    ['veg', 'vegan', 'eggetarian', 'non_veg'],
    'vegetarian':  ['veg', 'vegan'],
    'vegan':       ['vegan'],
    'jain':        ['jain'],
    'eggetarian':  ['veg', 'vegan', 'eggetarian'],
    'non_veg':     ['veg', 'vegan', 'eggetarian', 'non_veg'],
}

FASTING_REQUIRED_TAGS = {
    'navratri': ['fasting_food'],
    'ekadashi': ['fasting_food'],
}

REGION_PRIORITY = {
    'indian':  ['north', 'south', 'east', 'west', 'all', 'punjab'],
    'western': ['all'],
    'global':  ['all', 'north', 'south'],
}


def _filter_foods(category: str, diet_type: str, region: str,
                  fasting: str = None, exclude_ids: set = None) -> list:
    foods = _load_foods()
    allowed_diets = DIET_FILTER.get(diet_type, DIET_FILTER['standard'])
    priority_regions = REGION_PRIORITY.get(region, REGION_PRIORITY['indian'])
    exclude_ids = exclude_ids or set()

    pool = []
    for f in foods:
        if f['id'] in exclude_ids:
            continue
        if f['category'] != category:
            continue
        if not any(d in allowed_diets for d in f['diet_types']):
            continue
        if fasting and fasting in FASTING_REQUIRED_TAGS:
            required = FASTING_REQUIRED_TAGS[fasting]
            if not any(t in f.get('tags', []) for t in required):
                continue
        pool.append(f)

    priority = [f for f in pool if any(r in f.get('region', []) for r in priority_regions)]
    others   = [f for f in pool if f not in priority]
    return priority + others


def _serving_cal(food: dict) -> float:
    return food['cal_per_100g'] * food['serving_size'] / 100


def _best_qty(food: dict, target_cal: float):
    base_cal = _serving_cal(food)
    best_qty, best_diff = 1.0, abs(base_cal - target_cal)
    for q in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]:
        diff = abs(base_cal * q - target_cal)
        if diff < best_diff:
            best_diff, best_qty = diff, q
    return best_qty, base_cal * best_qty


def _make_item(food: dict, qty: float) -> dict:
    base_cal = _serving_cal(food)
    return {
        'food_id':   food['id'],
        'name':      food['name'],
        'quantity':  round(qty, 2),
        'unit':      f"{qty}x {food['serving_name']}",
        'calories':  round(base_cal * qty),
        'protein_g': round(food['protein'] * food['serving_size'] * qty / 100, 1),
        'carbs_g':   round(food['carbs']   * food['serving_size'] * qty / 100, 1),
        'fat_g':     round(food['fat']     * food['serving_size'] * qty / 100, 1),
        'tags':      food.get('tags', []),
    }


def _select_foods_for_target(category: str, cal_target: int, protein_target: float,
                              diet_type: str, region: str, fasting: str,
                              exclude_ids: set, rng: random.Random) -> list:
    pool = _filter_foods(category, diet_type, region, fasting, exclude_ids)
    if not pool:
        pool = _filter_foods(category, diet_type, region, None, exclude_ids)
    if not pool:
        return []

    pool = list(pool)
    rng.shuffle(pool)

    # ── Protein-aware primary selection ──────────────────────────────────
    # Plain closest-calorie-match tends to pick carb-heavy staples (rice,
    # roti) and silently under-shoots protein targets. When this meal's
    # protein target is meaningful, prefer high_protein-tagged foods whose
    # calories are still reasonably close to target; only fall back to a
    # pure calorie-match if no high-protein option exists in this pool.
    high_protein_pool = [f for f in pool if 'high_protein' in f.get('tags', [])]
    primary_target = cal_target * rng.uniform(0.45, 0.60)

    if protein_target > 15 and high_protein_pool:
        primary = min(high_protein_pool, key=lambda f: abs(_serving_cal(f) - primary_target))
    else:
        primary = min(pool, key=lambda f: abs(_serving_cal(f) - primary_target))

    qty, used_cal = _best_qty(primary, primary_target)
    selected = [_make_item(primary, qty)]
    remaining_cal = cal_target - used_cal
    remaining_protein = protein_target - selected[0]['protein_g']

    if remaining_cal > 80:
        secondary_pool = [f for f in pool if f['id'] != primary['id']]
        if remaining_protein > 8:
            hp_secondary = [f for f in secondary_pool if 'high_protein' in f.get('tags', [])]
            if hp_secondary:
                secondary_pool = hp_secondary
        if secondary_pool:
            secondary = min(secondary_pool, key=lambda f: abs(_serving_cal(f) - remaining_cal))
            qty2, _ = _best_qty(secondary, remaining_cal)
            selected.append(_make_item(secondary, qty2))

    return selected


def generate_diet(profile: dict, fasting: str = None,
                  freshness_context: dict = None) -> dict:
    """
    Main entry point.

    Args:
      profile           : output of profile_engine.build_profile()
      fasting            : 'navratri' | 'ekadashi' | None
      freshness_context  : { 'recent_food_ids': [...] }  — foods used in
                            the last 2-3 days, excluded today

    Returns: complete diet dict ready to store in user_protocols.diet
    """
    freshness_context = freshness_context or {}
    targets   = profile['diet_targets']
    user      = profile['user']
    diet_type = user.get('diet_type', 'standard')
    region    = user.get('region', 'indian')
    exclude_ids = set(freshness_context.get('recent_food_ids', []))

    date_seed = int(date.today().strftime('%Y%m%d'))
    used_food_ids = set()

    meals = []
    total_cal = total_prot = total_carbs = total_fat = 0

    for i, mc in enumerate(MEAL_CONFIG):
        meal_target   = targets['meal_calories'][mc['key']]
        meal_protein_target = targets['protein_g'] * MEAL_DISTRIBUTION[mc['key']]
        rng = random.Random(date_seed + i * 97)

        items = _select_foods_for_target(
            mc['category'], meal_target, meal_protein_target, diet_type, region,
            fasting, exclude_ids | used_food_ids, rng,
        )

        meal_cal   = sum(it['calories']  for it in items)
        meal_prot  = sum(it['protein_g'] for it in items)
        meal_carbs = sum(it['carbs_g']   for it in items)
        meal_fat   = sum(it['fat_g']     for it in items)

        total_cal   += meal_cal
        total_prot  += meal_prot
        total_carbs += meal_carbs
        total_fat   += meal_fat

        for it in items:
            used_food_ids.add(it['food_id'])

        meals.append({
            'key': mc['key'], 'label': mc['label'], 'time': mc['time'], 'emoji': mc['emoji'],
            'items': items, 'calories': meal_cal,
            'protein_g': round(meal_prot, 1), 'carbs_g': round(meal_carbs, 1), 'fat_g': round(meal_fat, 1),
            'target_cal': meal_target, 'logged': False,
        })

    return {
        'date':         date.today().isoformat(),
        'diet_type':    diet_type,
        'region':       region,
        'fasting_mode': fasting,
        'meals':        meals,
        'totals': {
            'calories':  round(total_cal),
            'protein_g': round(total_prot, 1),
            'carbs_g':   round(total_carbs, 1),
            'fat_g':     round(total_fat, 1),
        },
        'targets': {
            'calories':  targets['calories'],
            'protein_g': targets['protein_g'],
            'carbs_g':   targets['carbs_g'],
            'fat_g':     targets['fat_g'],
        },
        'food_ids_used': list(used_food_ids),
    }


if __name__ == '__main__':
    import sys
    sys.path.insert(0, BASE)
    from engine.profile_engine import build_profile

    user = {
        'goal': 'lose_weight', 'gender': 'Female', 'age': 26,
        'height_cm': 162, 'weight_kg': 65, 'diet_type': 'vegetarian',
        'activity_level': 'moderate', 'equipment': 'dumbbells',
        'frequency': 4, 'region': 'indian', 'experience_level': 'intermediate',
    }
    profile = build_profile(user)
    diet = generate_diet(profile)
    print(f"Target: {diet['targets']['calories']} kcal | "
          f"P:{diet['targets']['protein_g']}g C:{diet['targets']['carbs_g']}g F:{diet['targets']['fat_g']}g\n")
    for m in diet['meals']:
        print(f"{m['emoji']} {m['label']} ({m['time']}) — {m['calories']} kcal")
        for it in m['items']:
            print(f"    • {it['name']} ({it['unit']}) — {it['calories']} kcal")
    print(f"\nActual: {diet['totals']['calories']} kcal | "
          f"P:{diet['totals']['protein_g']}g C:{diet['totals']['carbs_g']}g F:{diet['totals']['fat_g']}g")
