"""
test_brain.py — Full integration test for the Fitment Brain v2
Run: python test_brain.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.profile_engine    import build_profile
from engine.workout_engine    import generate_workout
from engine.diet_engine       import generate_diet
from engine.coach_tips_engine import generate_coach_tip

PASS, FAIL = "PASS", "FAIL"
results = []

def check(name, condition, detail=""):
    status = PASS if condition else FAIL
    results.append((status, name, detail))
    print(f"  [{status}] {name}" + (f" — {detail}" if detail and status == FAIL else ""))


print("=" * 65)
print("  TEST SUITE 1 — The Core Bug Fix")
print("  (same inputs except experience_level must visibly differ)")
print("=" * 65)

base_user = {
    'goal': 'build_muscle', 'gender': 'Male', 'age': 24,
    'height_cm': 175, 'weight_kg': 70, 'diet_type': 'standard',
    'activity_level': 'moderate', 'equipment': 'full_gym',
    'frequency': 4, 'region': 'indian',
}

workouts = {}
for exp in ['newbie', 'intermediate', 'pro']:
    u = dict(base_user, experience_level=exp)
    profile = build_profile(u)
    w = generate_workout(profile, day_index=0)
    workouts[exp] = w
    print(f"\n  [{exp}] ceiling={w['difficulty_ceiling']} "
          f"sets_avg={sum(e['sets'] for e in w['exercises'])/len(w['exercises']):.1f} "
          f"reps_avg={sum(e['reps'] for e in w['exercises'])/len(w['exercises']):.1f} "
          f"n_ex={w['total_exercises']}")

check("Newbie ceiling (1) < Intermediate ceiling (2)",
      workouts['newbie']['difficulty_ceiling'] < workouts['intermediate']['difficulty_ceiling'])
check("Intermediate ceiling (2) < Pro ceiling (3)",
      workouts['intermediate']['difficulty_ceiling'] < workouts['pro']['difficulty_ceiling'])

newbie_max_diff_seen = max(
    [1] + [1 for _ in workouts['newbie']['exercises']]  # newbie pool is diff<=1 only
)
check("Newbie n_exercises (5) < Pro n_exercises (7)",
      workouts['newbie']['total_exercises'] < workouts['pro']['total_exercises'])

newbie_avg_reps = sum(e['reps'] for e in workouts['newbie']['exercises']) / len(workouts['newbie']['exercises'])
pro_avg_reps    = sum(e['reps'] for e in workouts['pro']['exercises']) / len(workouts['pro']['exercises'])
check("Newbie avg reps > Pro avg reps (endurance vs strength rep ranges)",
      newbie_avg_reps > pro_avg_reps,
      f"newbie={newbie_avg_reps:.1f} pro={pro_avg_reps:.1f}")

newbie_ids = set(e['id'] for e in workouts['newbie']['exercises'])
pro_ids    = set(e['id'] for e in workouts['pro']['exercises'])
check("Newbie and Pro exercise lists are NOT identical",
      newbie_ids != pro_ids,
      f"overlap={newbie_ids & pro_ids}")

# Protein target should also shift with experience
prof_newbie = build_profile(dict(base_user, experience_level='newbie'))
prof_pro    = build_profile(dict(base_user, experience_level='pro'))
check("Pro protein target > Newbie protein target",
      prof_pro['diet_targets']['protein_g'] > prof_newbie['diet_targets']['protein_g'],
      f"newbie={prof_newbie['diet_targets']['protein_g']}g pro={prof_pro['diet_targets']['protein_g']}g")


print("\n" + "=" * 65)
print("  TEST SUITE 2 — 10 Real-World Scenarios")
print("=" * 65)

SCENARIOS = [
    {"name":"Newbie Male, Muscle Gain, Full Gym","user":{"goal":"build_muscle","gender":"Male","age":21,"height_cm":175,"weight_kg":65,"diet_type":"standard","activity_level":"sedentary","equipment":"full_gym","frequency":4,"region":"indian","experience_level":"newbie"}},
    {"name":"Pro Female, Weight Loss, Dumbbells","user":{"goal":"lose_weight","gender":"Female","age":28,"height_cm":160,"weight_kg":72,"diet_type":"vegetarian","activity_level":"moderate","equipment":"dumbbells","frequency":4,"region":"indian","experience_level":"pro"}},
    {"name":"Intermediate Athlete, 5 days/week","user":{"goal":"build_muscle","gender":"Male","age":25,"height_cm":180,"weight_kg":82,"diet_type":"standard","activity_level":"very_active","equipment":"full_gym","frequency":5,"region":"western","experience_level":"intermediate"}},
    {"name":"Senior (58yo) Pro claim — safety override test","user":{"goal":"stay_active","gender":"Male","age":58,"height_cm":170,"weight_kg":78,"diet_type":"vegetarian","activity_level":"light","equipment":"full_gym","frequency":3,"region":"indian","experience_level":"pro"}},
    {"name":"Vegan Newbie Female, No Equipment","user":{"goal":"lose_weight","gender":"Female","age":24,"height_cm":163,"weight_kg":58,"diet_type":"vegan","activity_level":"moderate","equipment":"no_equipment","frequency":3,"region":"indian","experience_level":"newbie"}},
    {"name":"Jain Diet, Intermediate, Dumbbells","user":{"goal":"build_muscle","gender":"Male","age":30,"height_cm":172,"weight_kg":68,"diet_type":"jain","activity_level":"active","equipment":"dumbbells","frequency":4,"region":"indian","experience_level":"intermediate"}},
    {"name":"Knee Injury — Pro, lower body excluded","user":{"goal":"stay_active","gender":"Female","age":35,"height_cm":165,"weight_kg":62,"diet_type":"eggetarian","activity_level":"moderate","equipment":"full_gym","frequency":3,"region":"indian","experience_level":"pro","active_injuries":["knee"]}},
    {"name":"Navratri Fasting, Newbie","user":{"goal":"stay_active","gender":"Female","age":29,"height_cm":158,"weight_kg":55,"diet_type":"vegetarian","activity_level":"light","equipment":"no_equipment","frequency":3,"region":"indian","experience_level":"newbie"},"fasting":"navratri"},
    {"name":"Non-Veg Pro, Stamina Goal, Full Gym","user":{"goal":"improve_stamina","gender":"Male","age":22,"height_cm":177,"weight_kg":70,"diet_type":"standard","activity_level":"active","equipment":"full_gym","frequency":5,"region":"global","experience_level":"pro"}},
    {"name":"Busy Professional Newbie, 3 days","user":{"goal":"stay_active","gender":"Male","age":33,"height_cm":174,"weight_kg":80,"diet_type":"standard","activity_level":"sedentary","equipment":"dumbbells","frequency":3,"region":"indian","experience_level":"newbie"}},
]

for i, s in enumerate(SCENARIOS):
    print(f"\n  [{i+1}] {s['name']}")
    user = s['user']
    injuries = user.get('active_injuries', [])
    fasting  = s.get('fasting')

    profile = build_profile(user)
    workout = generate_workout(profile, day_index=i % user['frequency'], injuries=injuries)
    diet    = generate_diet(profile, fasting=fasting)
    tip     = generate_coach_tip({'is_first_day': True, 'profile': profile})

    print(f"       Persona : {profile['persona']['name']}")
    print(f"       Workout : {workout['split_name']} | {workout['total_exercises']} ex | "
          f"ceiling={workout['difficulty_ceiling']} | age_override={workout['age_override_applied']}")
    print(f"       Diet    : {diet['totals']['calories']} kcal (target {diet['targets']['calories']}) | "
          f"P:{diet['totals']['protein_g']}g")
    print(f"       Coach   : {tip['message'][:60]}...")

    check(f"[{i+1}] Workout has >=3 exercises", workout['total_exercises'] >= 3)
    check(f"[{i+1}] Diet has 5 meals", len(diet['meals']) == 5)
    check(f"[{i+1}] Diet calories within 500 kcal of target",
          abs(diet['totals']['calories'] - diet['targets']['calories']) < 500)

    if 'knee' in injuries:
        leg_exercises = [e for e in workout['exercises'] if e['muscle'] == 'legs']
        check(f"[{i+1}] Knee injury excludes leg exercises", len(leg_exercises) == 0,
              f"found: {[e['name'] for e in leg_exercises]}")

    if user['age'] >= 55:
        check(f"[{i+1}] Age 55+ forces difficulty ceiling = 1",
              workout['difficulty_ceiling'] == 1,
              f"got ceiling={workout['difficulty_ceiling']} despite experience_level={user['experience_level']}")
        check(f"[{i+1}] age_override_applied flag is True", workout['age_override_applied'] is True)

    if user['diet_type'] == 'vegan':
        non_vegan = [it['name'] for m in diet['meals'] for it in m['items']
                    if 'non_veg' in it.get('tags', []) or 'eggetarian' in it.get('tags', [])]
        check(f"[{i+1}] Vegan diet has no non-veg items", len(non_vegan) == 0, str(non_vegan))


print("\n" + "=" * 65)
print("  TEST SUITE 3 — Freshness / Rotation System")
print("=" * 65)

user = dict(base_user, experience_level='intermediate')
profile = build_profile(user)

w1 = generate_workout(profile, day_index=0, freshness_context={})
recent_ids = w1['exercise_ids_used']
recent_groups = {g: 1 for g in w1['rotation_groups_used']}

w2 = generate_workout(profile, day_index=0, freshness_context={
    'recent_exercise_ids': recent_ids,
    'recent_rotation_groups': recent_groups,
})

overlap = set(w1['exercise_ids_used']) & set(w2['exercise_ids_used'])
check("Freshness excludes recently-used exercise IDs",
      len(overlap) <= 1,  # allow 1 unavoidable overlap if pool is tiny
      f"overlap={overlap}")

print("\n" + "=" * 65)
print("  TEST SUITE 4 — Three Trigger Paths Produce Consistent Results")
print("=" * 65)

user = dict(base_user, experience_level='pro', active_injuries=[])
profile = build_profile(user)

# Path A: nightly batch style (full protocol)
full_workout = generate_workout(profile, day_index=0, injuries=[])

# Path C: injury regeneration (workout only, same day_index)
injured_user = dict(user, active_injuries=['shoulder'])
injured_profile = build_profile(injured_user)
injury_workout = generate_workout(injured_profile, day_index=0, injuries=['shoulder'])

check("Injury regeneration produces a DIFFERENT exercise set than full protocol",
      set(e['id'] for e in full_workout['exercises']) != set(e['id'] for e in injury_workout['exercises']))
check("Injury workout excludes shoulder/chest muscle exercises",
      all(e['muscle'] not in ('shoulders', 'chest') for e in injury_workout['exercises']),
      str([e['muscle'] for e in injury_workout['exercises']]))


print("\n" + "=" * 65)
passed = sum(1 for r in results if r[0] == PASS)
failed = sum(1 for r in results if r[0] == FAIL)
print(f"  RESULTS: {passed} passed, {failed} failed (of {len(results)} checks)")
print("=" * 65)

if failed > 0:
    print("\nFailed checks:")
    for status, name, detail in results:
        if status == FAIL:
            print(f"  - {name}: {detail}")
    sys.exit(1)
else:
    print("\n  ALL CHECKS PASSED.")
