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

Endpoints:
  POST /api/v2/protocol/generate   -> full day (workout + diet + coach tip)
  POST /api/v2/workout/regenerate  -> workout ONLY (used by the injury button)
  POST /api/v2/diet/generate       -> diet ONLY
  POST /api/v2/cron/nightly        -> automated 4 AM batch processor
  GET  /api/v2/health              -> health check
"""
import os, sys, json, requests
from flask import Flask, request, jsonify
from datetime import datetime, timezone, timedelta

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

CRON_SECRET = "my_super_secret_cron_key_123"
# Explicitly define Indian Standard Time (UTC + 5:30)
IST = timezone(timedelta(hours=5, minutes=30))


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


@app.route('/api/v2/cron/nightly', methods=['POST'])
def run_nightly_generation():
    """
    Automated batch processing route. Iterates over active users, 
    evaluates discipline streaks, generates next logical splits, 
    and saves directly back to the cloud storage layer.
    """
    auth_header = request.headers.get('Authorization')
    if auth_header != f"Bearer {CRON_SECRET}":
        return _err("Unauthorized Cron Trigger", 401)

    sb_url = os.environ.get("SUPABASE_URL")
    sb_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

    if not sb_url or not sb_key:
        return _err("Missing environment keys for cloud sync connection", 500)

    headers = {
        "apikey": sb_key,
        "Authorization": f"Bearer {sb_key}",
        "Content-Type": "application/json",
        "Prefer": "return=representation"
    }

    # FIX: Calculate dates using explicit IST time to beat the Midnight Timezone Trap
    ist_now = datetime.now(IST)
    today_str = ist_now.strftime("%Y-%m-%d")
    yesterday_str = (ist_now - timedelta(days=1)).strftime("%Y-%m-%d")

    processed_count = 0
    errors = []

    try:
        profiles_res = requests.get(f"{sb_url}/rest/v1/profiles?select=*", headers=headers)
        if not profiles_res.ok:
            return _err(f"Failed fetching user dataset: {profiles_res.text}", 500)
        users = profiles_res.json()
    except Exception as ex:
        return _err(f"Connection failure during extraction phase: {str(ex)}", 500)

    for user in users:
        user_id = user.get('id')
        if not user_id:
            continue

        try:
            # ─── STREAK SYSTEM JUDGE (SCORE > 40 EVALUATION) ───
            yesterday_score = 0
            try:
                log_res = requests.get(
                    f"{sb_url}/rest/v1/daily_logs?user_id=eq.{user_id}&log_date=eq.{yesterday_str}",
                    headers=headers
                )
                if log_res.ok:
                    logs = log_res.json()
                    if logs and len(logs) > 0:
                        yesterday_score = float(logs[0].get('score', 0))
            except Exception as e:
                errors.append(f"User {user_id} score evaluation lookup failed: {str(e)}")

            current_streak = 0
            streak_exists = False
            try:
                streak_res = requests.get(
                    f"{sb_url}/rest/v1/streaks?user_id=eq.{user_id}",
                    headers=headers
                )
                if streak_res.ok:
                    streaks = streak_res.json()
                    if streaks and len(streaks) > 0:
                        current_streak = int(streaks[0].get('current_streak', 0))
                        streak_exists = True
            except Exception as e:
                errors.append(f"User {user_id} streak extraction failed: {str(e)}")

            # Evaluate performance against target threshold
            if yesterday_score > 40:
                new_streak = current_streak + 1
            else:
                new_streak = 0

            # Commit updated score validation record to the cloud database
            try:
                streak_payload = {
                    "user_id": user_id,
                    "current_streak": new_streak,
                    "last_active_date": yesterday_str
                }
                if streak_exists:
                    requests.patch(f"{sb_url}/rest/v1/streaks?user_id=eq.{user_id}", headers=headers, json=streak_payload)
                else:
                    requests.post(f"{sb_url}/rest/v1/streaks", headers=headers, json=streak_payload)
            except Exception as e:
                errors.append(f"User {user_id} streak database sync failed: {str(e)}")
            
            # ─── PROTOCOL GENERATION ENGINE ───
            recent_res = requests.get(
                f"{sb_url}/rest/v1/user_protocols?user_id=eq.{user_id}&order=generated_at.desc&limit=1",
                headers=headers
            )
            proto_data = recent_res.json() if recent_res.ok else []

            day_index = 0
            if proto_data and len(proto_data) > 0:
                last_workout = proto_data[0].get('workout', {})
                if isinstance(last_workout, str):
                    last_workout = json.loads(last_workout)
                if 'workout' in last_workout:
                    last_workout = last_workout['workout']
                
                last_day_index = last_workout.get('day_index', -1)
                day_index = last_day_index + 1

            exp = user.get('experience_level', 'newbie')
            if exp not in ('newbie', 'intermediate', 'pro'):
                exp = 'newbie'

            user_payload = {
                'goal': user.get('goal', 'build_muscle'),
                'gender': user.get('gender', 'Male'),
                'age': int(user.get('age', 25)),
                'height_cm': float(user.get('height_cm', 170)),
                'weight_kg': float(user.get('weight_kg', 70)),
                'diet_type': user.get('diet_type', 'standard'),
                'activity_level': user.get('activity_level') or user.get('activity_lvl') or 'moderate',
                'equipment': user.get('equipment', 'full_gym'),
                'frequency': int(user.get('frequency') or user.get('workouts_pw') or 4),
                'region': user.get('region', 'indian'),
                'experience_level': exp,
                'active_injuries': user.get('active_injuries', [])
            }

            profile_data = build_profile(user_payload)
            
            workout_data = generate_workout(
                profile=profile_data,
                day_index=day_index,
                injuries=user_payload['active_injuries'],
                freshness_context={}
            )

            diet_data = generate_diet(
                profile=profile_data,
                fasting=None,
                freshness_context={}
            )

            coach_ctx = {
                'profile': profile_data,
                'injuries': user_payload['active_injuries'],
                'current_streak': new_streak,  # Passes the newly judged streak value
                'is_first_day': False
            }
            coach_tip_data = generate_coach_tip(coach_ctx)

            insert_payload = {
                "user_id": user_id,
                "date": today_str,
                "workout": workout_data,
                "diet": diet_data,
                "coach_tip": coach_tip_data,
                "trigger_source": "nightly_cron"
            }

            write_res = requests.post(f"{sb_url}/rest/v1/user_protocols", headers=headers, json=insert_payload)
            if not write_res.ok:
                errors.append(f"User {user_id} write error: {write_res.text}")
            else:
                processed_count += 1

        except Exception as inner_ex:
            errors.append(f"User {user_id} processing crash: {str(inner_ex)}")
            continue

    return _ok({
        "status": "batch_complete",
        "processed_records": processed_count,
        "target_date": today_str,
        "logged_anomalies": errors
    })


if __name__ == '__main__':
    print('Fitment Brain v2 (stateless) starting...')
    print('  POST /api/v2/protocol/generate')
    print('  POST /api/v2/workout/regenerate')
    print('  POST /api/v2/diet/generate')
    print('  POST /api/v2/cron/nightly')
    app.run(host='0.0.0.0', port=8000, debug=True)