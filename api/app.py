"""
api/app.py
─────────────
The Fitment Brain — Flask API. 100% STATELESS.

This service holds no database, no cache files, no per-user state.
Every request must include all the context the Brain needs (user profile +
freshness_context). The caller (Supabase Edge Function for the nightly
batch, or the app directly for the fallback/injury paths) is responsible
for reading state from Supabase and passing it in, then writing the
response back to Supabase.

This statelessness is deliberate: Railway can restart, scale to zero, or
redeploy at any time with zero risk of losing user history, because
Railway never owned that history in the first place.

Endpoints:
  POST /api/v2/protocol/generate   -> full day (workout + diet + coach tip)
  POST /api/v2/workout/regenerate  -> workout ONLY (used by the injury button)
  POST /api/v2/diet/generate       -> diet ONLY
  GET  /api/v2/health              -> health check
"""
import os, sys
from flask import Flask, request, jsonify

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from engine.profile_engine    import build_profile
from engine.workout_engine    import generate_workout
from engine.diet_engine       import generate_diet
from engine.coach_tips_engine import generate_coach_tip

app = Flask(__name__)

REQUIRED_USER_FIELDS = [
    'goal', 'gender', 'age', 'height_cm', 'weight_kg', 'diet_type',
    'activity_level', 'equipment', 'frequency', 'region', 'experience_level',
]


def _err(msg, code=400):
    return jsonify({'success': False, 'error': msg}), code

def _ok(data):
    return jsonify({'success': True, **data})

def _validate_user(user):
    if not user:
        return 'user object required'
    missing = [f for f in REQUIRED_USER_FIELDS if f not in user]
    if missing:
        return 'Missing required fields: ' + ', '.join(missing)
    if user['experience_level'] not in ('newbie', 'intermediate', 'pro'):
        return 'experience_level must be one of: newbie, intermediate, pro'
    return None


@app.route('/api/v2/health', methods=['GET'])
def health():
    return _ok({'status': 'running', 'service': 'Fitment Brain v2 (stateless)'})


@app.route('/api/v2/protocol/generate', methods=['POST'])
def protocol_generate():
    """
    Full day generation. Used by:
      - the nightly 4 AM batch (one call per user)
      - the app's self-healing fallback (if no plan exists for today)

    Body:
    {
      "user": { goal, gender, age, height_cm, weight_kg, diet_type,
                activity_level, equipment, frequency, region,
                experience_level, active_injuries: [] },
      "day_index": 0,
      "fasting": null,
      "freshness_context": {
          "recent_exercise_ids": [],
          "recent_rotation_groups": {},
          "recent_food_ids": []
      },
      "coach_context": {
          "is_first_day": false,
          "current_streak": 7,
          "streak_just_hit_milestone": true,
          "protection_token_used": false,
          "streak_was_reset": false,
          "yesterday_score": 82,
          "user_id": "uuid"
      }
    }
    """
    body = request.get_json(silent=True) or {}
    user = body.get('user')

    err = _validate_user(user)
    if err:
        return _err(err)

    day_index = int(body.get('day_index', 0))
    fasting   = body.get('fasting')
    freshness = body.get('freshness_context') or {}
    coach_ctx = body.get('coach_context') or {}
    injuries  = user.get('active_injuries', [])

    try:
        profile = build_profile(user)

        workout = generate_workout(
            profile=profile, day_index=day_index,
            injuries=injuries, freshness_context=freshness,
        )

        diet = generate_diet(
            profile=profile, fasting=fasting, freshness_context=freshness,
        )

        coach_ctx.setdefault('profile', profile)
        coach_ctx.setdefault('injuries', injuries)
        coach_tip = generate_coach_tip(coach_ctx)

        return _ok({
            'profile': {
                'bmr': profile['bmr'],
                'tdee': profile['tdee'],
                'persona': profile['persona'],
                'diet_targets': profile['diet_targets'],
            },
            'workout': workout,
            'diet': diet,
            'coach_tip': coach_tip,
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return _err(str(e), 500)


@app.route('/api/v2/workout/regenerate', methods=['POST'])
def workout_regenerate():
    """
    Workout-only regeneration. Used by the injury button on the Workout
    tab. Diet is intentionally left untouched (an injury doesn't change
    BMR/TDEE/macros, only exercise eligibility).

    Body:
    {
      "user": { ...same as above..., "active_injuries": ["knee"] },
      "day_index": 0,
      "freshness_context": { "recent_exercise_ids": [], "recent_rotation_groups": {} }
    }
    """
    body = request.get_json(silent=True) or {}
    user = body.get('user')

    err = _validate_user(user)
    if err:
        return _err(err)

    day_index = int(body.get('day_index', 0))
    freshness = body.get('freshness_context') or {}
    injuries  = user.get('active_injuries', [])

    try:
        profile = build_profile(user)
        workout = generate_workout(
            profile=profile, day_index=day_index,
            injuries=injuries, freshness_context=freshness,
        )
        return _ok({'workout': workout})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return _err(str(e), 500)


@app.route('/api/v2/diet/generate', methods=['POST'])
def diet_generate():
    """
    Diet-only generation (exposed for completeness / a future
    "regenerate just my diet" feature).
    """
    body = request.get_json(silent=True) or {}
    user = body.get('user')

    err = _validate_user(user)
    if err:
        return _err(err)

    fasting   = body.get('fasting')
    freshness = body.get('freshness_context') or {}

    try:
        profile = build_profile(user)
        diet = generate_diet(profile=profile, fasting=fasting, freshness_context=freshness)
        return _ok({'diet': diet})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return _err(str(e), 500)


if __name__ == '__main__':
    print('Fitment Brain v2 (stateless) starting...')
    print('  POST /api/v2/protocol/generate')
    print('  POST /api/v2/workout/regenerate')
    print('  POST /api/v2/diet/generate')
    app.run(host='0.0.0.0', port=8000, debug=True)
