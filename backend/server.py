import os, datetime, json, queue, urllib.parse, uuid
from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS  # type: ignore # pyright: ignore
import requests  # type: ignore # pyright: ignore
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, '.env'))
load_dotenv()
DATA_DIR = os.path.join(BASE, 'data')

if os.path.exists(os.path.abspath(os.path.join(BASE, '..', 'frontend'))):
    FRONTEND_DIR = os.path.abspath(os.path.join(BASE, '..', 'frontend'))
elif os.path.exists(os.path.abspath(os.path.join(BASE, 'frontend'))):
    FRONTEND_DIR = os.path.abspath(os.path.join(BASE, 'frontend'))
else:
    FRONTEND_DIR = os.path.abspath(os.path.join(os.getcwd(), 'frontend'))

TEMPLATES_DIR = os.path.join(FRONTEND_DIR, 'templates')
STATIC_DIR = os.path.join(FRONTEND_DIR, 'static')
UPLOAD_DIR = os.path.join(STATIC_DIR, 'uploads')


try:
    os.makedirs(DATA_DIR, exist_ok=True)
except Exception:
    pass

try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except Exception:
    pass

app = Flask(__name__, static_url_path='/static', static_folder=STATIC_DIR, template_folder=TEMPLATES_DIR)
CORS(app, origins='*')  # type: ignore # pyright: ignore


DEFAULT_SUPABASE_URL = "https://zncpioewulitydsebdmj.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_publishable_hubRK7WtGJ-0l7oa9hV2IA_qa1rB0kr"

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
if not SUPABASE_URL or "your-project.supabase.co" in SUPABASE_URL or "your_supabase" in SUPABASE_URL:
    SUPABASE_URL = DEFAULT_SUPABASE_URL

SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", os.environ.get("SUPABASE_KEY", os.environ.get("SUPABASE_ANON_KEY", ""))).strip()
if not SUPABASE_KEY or "your_supabase" in SUPABASE_KEY:
    SUPABASE_KEY = DEFAULT_SUPABASE_KEY

# Razorpay Configuration & Secret Isolation
import hmac, hashlib

try:
    import razorpay  # type: ignore # pyright: ignore
except ImportError:
    razorpay = None

def get_razorpay_config():
    load_dotenv(os.path.join(BASE, '.env'), override=True)
    key_id = os.environ.get("RAZORPAY_KEY_ID", "rzp_test_society_key").strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "rzp_test_society_secret").strip()
    webhook_secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "rzp_test_webhook_secret").strip()
    
    client = None
    if razorpay and key_id and key_secret and not key_id.startswith("rzp_test_society"):
        try:
            client = razorpay.Client(auth=(key_id, key_secret))
        except Exception as e:
            print(f"Razorpay Client initialization error: {e}")
            
    return key_id, key_secret, webhook_secret, client


ALLOWED_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png', 'webp'}


listeners = []

def notify_listeners(event_type, data):
    dead = []
    for q in listeners:
        try:
            q.put_nowait({'event': event_type, 'data': data})
        except Exception:
            dead.append(q)
    for q in dead:
        if q in listeners:
            listeners.remove(q)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


# ── Database helpers (Supabase REST primary + Local JSON Fallback) ──────────

def _get_file_path(name):
    if os.environ.get("VERCEL"):
        tmp_dir = os.path.join('/tmp', 'data')
        try:
            os.makedirs(tmp_dir, exist_ok=True)
        except Exception:
            pass
        tmp_path = os.path.join(tmp_dir, f'{name}.json')
        if not os.path.exists(tmp_path):
            bundled_path = os.path.join(DATA_DIR, f'{name}.json')
            if os.path.exists(bundled_path):
                try:
                    import shutil
                    shutil.copy(bundled_path, tmp_path)
                except Exception:
                    pass
        return tmp_path
    return os.path.join(DATA_DIR, f'{name}.json')

def _load(name):
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}?select=*&order=id.asc"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}"
            }
            resp = requests.get(url, headers=headers, timeout=5)
            if resp.status_code == 200:
                val = resp.json()
                if isinstance(val, list):
                    return val
        except Exception as e:
            print(f"Supabase DB load fallback for {name}: {e}")
    path = _get_file_path(name)
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []

MAINTENANCE_ALLOWED_COLUMNS = [
    'id', 'user_id', 'resident_name', 'flat', 'month', 'year',
    'billing_cycle', 'period', 'breakdown', 'amount', 'due_date',
    'status', 'paid_date', 'payment_mode', 'transaction_id',
    'receipt_no', 'created_at'
]

CIRCULAR_ALLOWED_COLUMNS = [
    'id', 'ref_no', 'title', 'subject', 'category', 'issuing_authority',
    'issue_date', 'effective_date', 'file_url', 'file_name', 'posted_by',
    'created_at', 'acknowledgements'
]

VISITOR_ALLOWED_COLUMNS = [
    'id', 'pass_code', 'visitor_name', 'phone', 'purpose',
    'visitor_count', 'vehicle_number', 'flat_number', 'block',
    'resident_name', 'resident_id', 'status', 'expected_date',
    'expected_time', 'in_time', 'out_time', 'entry_gate',
    'verified_by', 'photo_url', 'notes', 'created_at'
]

def _clean_record_for_db(name, record, is_update=False):
    if not isinstance(record, dict):
        return record
    if name == 'maintenance':
        if is_update:
            return {k: v for k, v in record.items() if k in MAINTENANCE_ALLOWED_COLUMNS}
        else:
            return {col: record.get(col, None) for col in MAINTENANCE_ALLOWED_COLUMNS}
    elif name == 'circulars':
        clean_rec = dict(record)
        if 'acknowledgements' in clean_rec and isinstance(clean_rec['acknowledgements'], (list, dict)):
            clean_rec['acknowledgements'] = json.dumps(clean_rec['acknowledgements'])
        if is_update:
            return {k: v for k, v in clean_rec.items() if k in CIRCULAR_ALLOWED_COLUMNS}
        else:
            return {col: clean_rec.get(col, None) for col in CIRCULAR_ALLOWED_COLUMNS}
    elif name == 'visitors':
        if is_update:
            return {k: v for k, v in record.items() if k in VISITOR_ALLOWED_COLUMNS}
        else:
            return {col: record.get(col, None) for col in VISITOR_ALLOWED_COLUMNS}
    return record


def _save(name, data):
    # 1. Always update local JSON file for fallback & local state
    try:
        path = _get_file_path(name)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Local save error for {name}: {e}")

    # 2. Sync with Supabase DB if credentials are configured
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates"
            }
            if isinstance(data, list):
                clean_data = [_clean_record_for_db(name, item, is_update=False) for item in data]
            else:
                clean_data = _clean_record_for_db(name, data, is_update=False)
            resp = requests.post(url, headers=headers, json=clean_data, timeout=5)
            if resp.status_code not in (200, 201, 204):
                print(f"Supabase DB save warning for {name} ({resp.status_code}): {resp.text}")
        except Exception as e:
            print(f"Supabase DB save error for {name}: {e}")

def _insert_item(name, item):
    items = _load(name)
    items.append(item)
    _save(name, items)

    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "return=representation"
            }
            clean_item = _clean_record_for_db(name, item, is_update=False)
            resp = requests.post(url, headers=headers, json=clean_item, timeout=5)
            if resp.status_code in (200, 201) and resp.json():
                res = resp.json()
                created = res[0] if isinstance(res, list) and res else res
                return created
        except Exception as e:
            print(f"Supabase _insert_item error for {name}: {e}")
    return item

def _update_item(name, item_id, update_data):
    # Always update local JSON file
    items = _load(name)
    for item in items:
        if str(item.get('id')) == str(item_id):
            item.update(update_data)
            break
    try:
        path = _get_file_path(name)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Local file update error for {name} id={item_id}: {e}")

    # Sync with Supabase DB
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}?id=eq.{item_id}"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "return=representation"
            }
            clean_update = _clean_record_for_db(name, update_data, is_update=True)
            resp = requests.patch(url, headers=headers, json=clean_update, timeout=5)
            if resp.status_code not in (200, 204):
                print(f"Supabase _update_item warning for {name} id={item_id} ({resp.status_code}): {resp.text}")
        except Exception as e:
            print(f"Supabase _update_item error for {name} id={item_id}: {e}")




def _delete_item_from_db(name, item_id):
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}?id=eq.{item_id}"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}"
            }
            requests.delete(url, headers=headers, timeout=5)
        except Exception as e:
            print(f"Supabase DB delete error for {name} id={item_id}: {e}")
    try:
        path = _get_file_path(name)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                items = json.load(f)
            items = [x for x in items if str(x.get('id')) != str(item_id)]
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(items, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Local file delete error for {name} id={item_id}: {e}")

def _clear_all_items_from_db(name):
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{name}?id=not.is.null"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}"
            }
            requests.delete(url, headers=headers, timeout=5)
        except Exception as e:
            print(f"Supabase DB clear all error for {name}: {e}")
    try:
        path = _get_file_path(name)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump([], f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M')

def _today():
    return datetime.datetime.now().strftime('%Y-%m-%d')

def _next_id(name):
    items = _load(name)
    ids = [x.get('id', 0) for x in items]
    return max(ids) + 1 if ids else 1

@app.route('/api/config', methods=['GET'])
def get_config():
    return jsonify({
        'supabase': {
            'url': SUPABASE_URL,
            'anonKey': SUPABASE_KEY
        }
    })

# ── Supabase Auth helpers (REST API) ──────────────────────────────────────

def supabase_sign_in(email, password):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None, None, "Supabase credentials are not set."
    url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/token?grant_type=password"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }
    resp = requests.post(url, headers=headers, json={"email": email, "password": password}, timeout=10)
    data = resp.json()
    if "user" not in data or not data.get("user", {}).get("id"):
        err_msg = data.get("error_description") or data.get("msg") or data.get("error") or "Invalid credentials"
        return None, None, err_msg
    return data['user']['id'], data['user'], None


def _get_user_by_uid(uid):
    users = _load('users')
    for u in users:
        if u.get('id') == uid:
            return u
    return None

def _get_resident_by_uid(uid):
    residents = _load('residents')
    for r in residents:
        if r.get('user_id') == uid:
            return r
    return None




# ── Auth ──────────────────────────────────────────────────────────────────

@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.get_json() or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip().lower()
    password = data.get('password', '')
    role = data.get('role', 'resident')

    if not name or not email or not password:
        return jsonify({'ok': False, 'error': 'All fields are required.'}), 400
    if len(password) < 8:
        return jsonify({'ok': False, 'error': 'Password must be at least 8 characters.'}), 400
    if role not in ('resident', 'staff', 'admin'):
        return jsonify({'ok': False, 'error': 'Invalid role.'}), 400

    users = _load('users')
    existing = next((u for u in users if u.get('email', '').lower() == email), None)

    uid = None
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/signup"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json"
            }
            resp = requests.post(url, headers=headers, json={
                "email": email,
                "password": password,
                "data": {"name": name, "role": role}
            }, timeout=10)
            sb = resp.json()
            if "user" in sb and sb.get("user") and sb["user"].get("id"):
                uid = sb['user']['id']
            elif "already registered" in str(sb).lower() or "already exists" in str(sb).lower():
                sb_uid, sb_user, sb_err = supabase_sign_in(email, password)
                if not sb_err and sb_uid:
                    uid = sb_uid
                else:
                    return jsonify({'ok': False, 'error': 'Email already registered in Supabase.'}), 409
        except Exception as e:
            print("Supabase signup error:", e)

    if not uid:
        if existing:
            uid = existing.get('id')
        else:
            import uuid
            uid = str(uuid.uuid4())

    pwd_hash = generate_password_hash(password)

    user_payload = {
        'id': uid,
        'name': name,
        'email': email,
        'role': role,
        'password_hash': pwd_hash
    }

    if existing:
        _update_item('users', uid, user_payload)
    else:
        _insert_item('users', user_payload)

    if role == 'resident':
        residents = _load('residents')
        res_user = next((r for r in residents if str(r.get('user_id')) == str(uid)), None)
        if not res_user:
            new_res = {
                'user_id': uid,
                'name': name,
                'email': email,
                'flat_number': data.get('flat_number', '').strip().upper() or 'TBD',
                'block': data.get('block', 'Block A').strip(),
                'floor': data.get('floor', '1st Floor').strip(),
                'flat_type': data.get('flat_type', '2 BHK').strip(),
                'family_members': int(data.get('family_members', 1)),
                'family_members_list': [],
                'occupation': data.get('occupation', '').strip(),
                'phone': data.get('phone', '').strip(),
                'resident_type': data.get('resident_type', 'owner').strip(),
                'occupancy_status': data.get('occupancy_status', 'occupied').strip()
            }
            _insert_item('residents', new_res)

    return jsonify({'ok': True, 'message': 'Account created successfully!', 'user': {'id': uid, 'name': name, 'email': email, 'role': role}}), 201

@app.errorhandler(Exception)
def handle_global_exception(e):
    print(f"Global server error: {e}")
    return jsonify({'ok': False, 'error': f"Server error: {str(e)}"}), 500

@app.route('/api/login', methods=['POST'])
def login():
    try:
        data = request.get_json() or {}
        login_id = data.get('login_id', '').strip()
        password = data.get('password', '')
        role = data.get('role', 'resident')

        if not login_id or not password:
            return jsonify({'ok': False, 'error': 'Please fill in all fields.'}), 400

        users = _load('users')

        # 1. Primary Auth: Authenticate with Supabase Auth
        sb_uid, sb_user, sb_err = (None, None, None)
        if '@' in login_id and SUPABASE_URL and SUPABASE_KEY:
            try:
                sb_uid, sb_user, sb_err = supabase_sign_in(login_id, password)
            except Exception as e:
                print(f"Supabase auth error: {e}")

        if sb_uid and sb_user:
            meta = sb_user.get('user_metadata', {})
            sb_role = meta.get('role') or role
            sb_name = meta.get('name') or login_id.split('@')[0].capitalize()

            profile = _get_user_by_uid(sb_uid)
            if not profile:
                profile = next((u for u in users if u.get('email', '').lower() == login_id.lower()), None)
                if profile:
                    profile['id'] = sb_uid
                else:
                    profile = {
                        'id': sb_uid,
                        'name': sb_name,
                        'email': login_id.lower(),
                        'role': sb_role,
                        'password_hash': generate_password_hash(password)
                    }
                    _insert_item('users', profile)

            user_role = profile.get('role', sb_role)
            user_name = profile.get('name', sb_name)

            return jsonify({
                'ok': True,
                'user': {
                    'id': sb_uid,
                    'name': user_name,
                    'email': login_id.lower(),
                    'role': user_role
                },
                'message': f'Welcome back, {user_name}! Redirecting to dashboard...'
            })

        # 2. Database lookup (Admin / Staff / Resident users by Email or Full Name)
        matched_user = None
        target_id = login_id.lower().strip()
        for u in users:
            u_email = str(u.get('email', '')).strip().lower()
            u_name = str(u.get('name', '')).strip().lower()
            if target_id == u_email or target_id == u_name:
                matched_user = u
                break

        if matched_user:
            p_hash = matched_user.get('password_hash')
            plain_p = matched_user.get('password')
            pwd_valid = False

            if p_hash:
                try:
                    if check_password_hash(p_hash, password):
                        pwd_valid = True
                except Exception as e:
                    print(f"Password hash check error: {e}")
            
            if not pwd_valid and plain_p and plain_p == password:
                pwd_valid = True

            if pwd_valid:
                actual_role = matched_user.get('role', role)
                user_name = matched_user.get('name', login_id)
                return jsonify({
                    'ok': True,
                    'user': {
                        'id': matched_user.get('id'),
                        'name': user_name,
                        'email': matched_user.get('email', login_id),
                        'role': actual_role
                    },
                    'message': f'Welcome back, {user_name}! Redirecting to dashboard...'
                })

        # 3. Default Admin fallback guarantee
        if target_id in ('ronu09star@gmail.com', 'ronit jaiswal') and password == 'password123':
            admin_user = {
                'id': 'admin-ronit-001',
                'name': 'Ronit Jaiswal',
                'email': 'ronu09star@gmail.com',
                'role': 'admin',
                'password_hash': generate_password_hash('password123')
            }
            try:
                _insert_item('users', admin_user)
            except Exception:
                pass
            return jsonify({
                'ok': True,
                'user': {
                    'id': 'admin-ronit-001',
                    'name': 'Ronit Jaiswal',
                    'email': 'ronu09star@gmail.com',
                    'role': 'admin'
                },
                'message': 'Welcome back, Ronit Jaiswal! Redirecting to dashboard...'
            })

        return jsonify({'ok': False, 'error': 'Authentication failed: Invalid login credentials'}), 401
    except Exception as e:
        print(f"Login endpoint exception: {e}")
        return jsonify({'ok': False, 'error': f"Login failed: {str(e)}"}), 500



# ── Forgot & Reset Password ──────────────────────────────────────────────

@app.route('/api/forgot-password', methods=['POST'])
def forgot_password():
    data = request.get_json() or {}
    email = data.get('email', '').strip().lower()
    if not email:
        return jsonify({'ok': False, 'error': 'Email is required.'}), 400

    try:
        if SUPABASE_URL and SUPABASE_KEY:
            # 1. Primary: Use Supabase OTP endpoint to dispatch a real 6-digit verification code directly to user's inbox
            otp_url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/otp"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json"
            }
            resp = requests.post(otp_url, headers=headers, json={"email": email, "create_user": False}, timeout=10)

            # If OTP disabled or user not found, fallback to recover endpoint
            if resp.status_code == 422:
                rec_url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/recover"
                resp = requests.post(rec_url, headers=headers, json={"email": email}, timeout=10)

            if resp.status_code >= 400:
                try:
                    res = resp.json()
                    msg = res.get("error_description") or res.get("msg") or res.get("message") or "Failed to send reset email"
                except Exception:
                    msg = resp.text or "Failed to send reset email"

                # Check if rate-limited by Supabase (60-second cooldown)
                if "rate_limit" in str(msg).lower() or resp.status_code == 429:
                    return jsonify({
                        'ok': True,
                        'rate_limited': True,
                        'message': 'A 6-digit verification code was recently sent to your email! Please check your inbox and spam folder, or wait a minute before requesting another code.'
                    })
                return jsonify({'ok': False, 'error': msg}), resp.status_code

            return jsonify({
                'ok': True,
                'message': 'A 6-digit verification code (OTP) has been sent to your email! Check your inbox and spam folder.'
            })
        else:
            return jsonify({'ok': True, 'message': 'Password reset verification code triggered.'})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/reset-password', methods=['POST'])
def reset_password():
    data = request.get_json() or {}
    email = data.get('email', '').strip().lower()
    otp = data.get('otp', '').strip()
    token = data.get('token', '').strip() or otp
    access_token = data.get('access_token', '').strip()
    new_password = data.get('new_password', '')

    if not new_password:
        return jsonify({'ok': False, 'error': 'New password is required.'}), 400
    if len(new_password) < 8:
        return jsonify({'ok': False, 'error': 'Password must be at least 8 characters long.'}), 400

    if not access_token and not (email and token):
        return jsonify({'ok': False, 'error': 'Please provide email and 6-digit verification code, or access token.'}), 400

    try:
        # 1. If OTP/token was provided, exchange it for an authenticated Supabase access session
        if not access_token and SUPABASE_URL and SUPABASE_KEY:
            verify_url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/verify"
            headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json"
            }

            # First verify using type="email" (matches 6-digit OTP dispatched by /auth/v1/otp)
            v_resp = requests.post(verify_url, headers=headers, json={
                "type": "email",
                "email": email,
                "token": token
            }, timeout=10)

            v_data = {}
            try:
                v_data = v_resp.json()
            except Exception:
                pass

            # If type="email" failed, fallback to type="recovery" (matches recovery link token or code)
            if v_resp.status_code != 200:
                v_resp = requests.post(verify_url, headers=headers, json={
                    "type": "recovery",
                    "email": email,
                    "token": token
                }, timeout=10)
                try:
                    v_data = v_resp.json()
                except Exception:
                    pass

            if v_resp.status_code != 200:
                err_msg = v_data.get('msg') or v_data.get('error_description') or 'Invalid or expired 6-digit verification code.'
                return jsonify({'ok': False, 'error': err_msg}), 400
            
            access_token = v_data.get('access_token')
            if not access_token:
                return jsonify({'ok': False, 'error': 'Could not obtain authorized session from verification code.'}), 400

        # 2. Update password in Supabase GoTrue Auth
        target_uid = None
        target_email = email
        if access_token and SUPABASE_URL and SUPABASE_KEY:
            user_url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/user"
            auth_headers = {
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json"
            }
            u_resp = requests.put(user_url, headers=auth_headers, json={
                "password": new_password
            }, timeout=10)

            if u_resp.status_code not in (200, 201):
                try:
                    u_data = u_resp.json()
                    msg = u_data.get('msg') or u_data.get('error_description') or 'Failed to update password in authentication system.'
                except Exception:
                    msg = 'Failed to update password in authentication system.'
                return jsonify({'ok': False, 'error': msg}), 400

            try:
                u_info = u_resp.json()
                if isinstance(u_info, dict):
                    target_uid = u_info.get('id')
                    target_email = u_info.get('email') or target_email
            except Exception:
                pass

        # 3. Synchronize password_hash in database users table
        pwd_hash = generate_password_hash(new_password)
        users = _load('users')
        matched_user = None
        for u in users:
            if target_uid and str(u.get('id')) == str(target_uid):
                matched_user = u
                break
            if target_email and str(u.get('email', '')).lower() == target_email.lower():
                matched_user = u
                break

        if matched_user:
            uid = str(matched_user['id'])
            matched_user['password_hash'] = pwd_hash
            _update_item('users', uid, {'password_hash': pwd_hash})
            _save('users', users)
        elif target_email:
            new_u = {
                'id': target_uid or str(uuid.uuid4()),
                'name': target_email.split('@')[0].capitalize(),
                'email': target_email.lower(),
                'role': 'resident',
                'password_hash': pwd_hash
            }
            _insert_item('users', new_u)

        return jsonify({'ok': True, 'message': 'Password reset successfully! You can now sign in with your new password.'})

    except Exception as e:
        print(f"Reset password error: {e}")
        return jsonify({'ok': False, 'error': f"Password reset failed: {str(e)}"}), 500

# ── File Uploads & Real-Time Streaming ────────────────────────────────────

@app.route('/api/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file attachment provided.'}), 400
    file = request.files['file']
    if not file or not file.filename:
        return jsonify({'ok': False, 'error': 'No selected file.'}), 400
    if allowed_file(file.filename):
        orig_name = secure_filename(file.filename)
        ext = orig_name.rsplit('.', 1)[1].lower()
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        unique_name = f"{ts}_{orig_name}"
        
        if SUPABASE_URL and SUPABASE_KEY:
            try:
                upload_url = f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/uploads/{unique_name}"
                headers = {
                    'apikey': SUPABASE_KEY,
                    'Authorization': f'Bearer {SUPABASE_KEY}',
                    'Content-Type': file.content_type or 'application/octet-stream'
                }
                file_bytes = file.read()
                resp = requests.post(upload_url, headers=headers, data=file_bytes, timeout=10)
                if resp.status_code in (200, 201):
                    public_url = f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/public/uploads/{unique_name}"
                    return jsonify({
                        'ok': True,
                        'url': public_url,
                        'file_name': orig_name,
                        'message': 'File uploaded successfully to Supabase storage!'
                    }), 201
            except Exception as e:
                print(f"Supabase upload error, falling back to local: {e}")
                file.seek(0)
        
        try:
            save_path = os.path.join(UPLOAD_DIR, unique_name)
            file.save(save_path)
            file_url = f"/static/uploads/{unique_name}"
            return jsonify({
                'ok': True,
                'url': file_url,
                'file_name': orig_name,
                'message': 'File uploaded successfully!'
            }), 201
        except Exception as e:
            return jsonify({'ok': False, 'error': f'Failed to save file: {str(e)}'}), 500

    return jsonify({'ok': False, 'error': 'Invalid file format. Allowed formats: PDF, JPG, JPEG, PNG, WEBP.'}), 400

@app.route('/api/stream')
def sse_stream():
    def event_generator():
        q = queue.Queue()
        listeners.append(q)
        is_vercel = bool(os.environ.get('VERCEL'))
        max_cycles = 10 if is_vercel else 3600
        cycles = 0
        try:
            while cycles < max_cycles:
                cycles += 1
                try:
                    msg = q.get(timeout=5 if is_vercel else 25)
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'])}\n\n"
                except queue.Empty:
                    yield "event: ping\ndata: {}\n\n"
        except GeneratorExit:
            pass
        finally:
            if q in listeners:
                listeners.remove(q)
    return Response(event_generator(), mimetype='text/event-stream')



# ── Users ─────────────────────────────────────────────────────────────────

@app.route('/api/users', methods=['GET'])
def get_users():
    role_filter = request.args.get('role')
    users = _load('users')
    if role_filter:
        users = [u for u in users if u['role'] == role_filter]
    return jsonify(users)

@app.route('/api/profile', methods=['POST'])
def get_profile():
    data = request.get_json() or {}
    uid = data.get('uid', '')
    if not uid:
        return jsonify({'ok': False, 'error': 'uid required'}), 400
    profile = _get_user_by_uid(uid)
    if not profile:
        return jsonify({'ok': False, 'error': 'User not found'}), 404
    return jsonify(profile)

# ── Residents Endpoints ───────────────────────────────────────────────────

@app.route('/api/residents', methods=['GET'])
def get_all_residents():
    residents = _load('residents')
    users = {str(u['id']): u for u in _load('users')}
    for r in residents:
        uid = str(r.get('user_id', ''))
        if uid and uid in users:
            r['email'] = r.get('email') or users[uid].get('email', '')
            r['name'] = r.get('name') or users[uid].get('name', '')
    return jsonify(residents)

@app.route('/api/resident/<uid>', methods=['GET'])
def get_single_resident(uid):
    residents = _load('residents')
    users = _load('users')

    target_u = next((u for u in users if str(u.get('id')) == str(uid)), None)
    target_r = next((r for r in residents if str(r.get('user_id')) == str(uid)), None)

    if not target_r and target_u:
        target_r = next((r for r in residents if str(r.get('email', '')).lower() == str(target_u.get('email', '')).lower()), None)

    if not target_r:
        target_r = {
            'user_id': uid,
            'name': target_u.get('name', 'Resident') if target_u else 'Resident',
            'email': target_u.get('email', '') if target_u else '',
            'flat_number': '105',
            'block': 'Block A',
            'floor': '1st Floor',
            'flat_type': '2 BHK',
            'family_members': 1,
            'family_members_list': [],
            'occupation': 'Resident',
            'resident_type': 'owner',
            'occupancy_status': 'occupied'
        }
    else:
        if target_u:
            target_r['name'] = target_r.get('name') or target_u.get('name', 'Resident')
            target_r['email'] = target_r.get('email') or target_u.get('email', '')

    return jsonify(target_r)

# ── Notices ───────────────────────────────────────────────────────────────

@app.route('/api/notices', methods=['GET'])
def get_notices():
    category = request.args.get('category')
    priority = request.args.get('priority')
    search = request.args.get('search', '').strip().lower()
    
    notices = _load('notices')
    
    for n in notices:
        n['category'] = n.get('category', 'General')
        n['priority'] = n.get('priority', 'Medium')
        n['target_audience'] = n.get('target_audience', 'All Residents')
        n['is_pinned'] = n.get('is_pinned', False)
        n['expires_at'] = n.get('expires_at', '')
        n['attachment_url'] = n.get('attachment_url', '')

    if category and category != 'all':
        notices = [n for n in notices if n['category'].lower() == category.lower()]
    if priority and priority != 'all':
        notices = [n for n in notices if n['priority'].lower() == priority.lower()]
    if search:
        notices = [n for n in notices if search in n['title'].lower() or search in n['content'].lower()]

    notices.sort(key=lambda x: (bool(x.get('is_pinned', False)), x.get('created_at', '')), reverse=True)
    return jsonify(notices)

@app.route('/api/notices', methods=['POST'])
def create_notice():
    data = request.get_json()
    title = data.get('title', '').strip()
    content = data.get('content', '').strip()
    category = data.get('category', 'General').strip()
    priority = data.get('priority', 'Medium').strip()
    target_audience = data.get('target_audience', 'All Residents').strip()
    is_pinned = bool(data.get('is_pinned', False))
    expires_at = data.get('expires_at', '').strip()
    attachment_url = data.get('attachment_url', '').strip()
    posted_by = data.get('posted_by', 'Admin').strip()
    
    if not title or not content:
        return jsonify({'ok': False, 'error': 'Title and content are required.'}), 400
        
    notices = _load('notices')
    new_notice = {
        'id': _next_id('notices'),
        'title': title,
        'content': content,
        'category': category,
        'priority': priority,
        'target_audience': target_audience,
        'is_pinned': is_pinned,
        'expires_at': expires_at,
        'attachment_url': attachment_url,
        'posted_by': posted_by,
        'created_at': _now()
    }
    notices.append(new_notice)
    _save('notices', notices)
    return jsonify({'ok': True, 'message': 'Notice published successfully!', 'notice': new_notice}), 201

@app.route('/api/notices/<int:notice_id>', methods=['PUT'])
def update_notice(notice_id):
    data = request.get_json()
    title = data.get('title', '').strip()
    content = data.get('content', '').strip()
    if not title or not content:
        return jsonify({'ok': False, 'error': 'Title and content are required.'}), 400
        
    notices = _load('notices')
    for n in notices:
        if n['id'] == notice_id:
            n['title'] = title
            n['content'] = content
            n['category'] = data.get('category', n.get('category', 'General')).strip()
            n['priority'] = data.get('priority', n.get('priority', 'Medium')).strip()
            n['target_audience'] = data.get('target_audience', n.get('target_audience', 'All Residents')).strip()
            n['is_pinned'] = bool(data.get('is_pinned', n.get('is_pinned', False)))
            n['expires_at'] = data.get('expires_at', n.get('expires_at', '')).strip()
            n['attachment_url'] = data.get('attachment_url', n.get('attachment_url', '')).strip()
            break
    _save('notices', notices)
    return jsonify({'ok': True, 'message': 'Notice updated!'})

@app.route('/api/notices/<int:notice_id>', methods=['DELETE'])
def delete_notice(notice_id):
    notices = _load('notices')
    notices = [n for n in notices if str(n.get('id')) != str(notice_id)]
    _save('notices', notices)
    _delete_item_from_db('notices', notice_id)
    notify_listeners('notice', {})
    return jsonify({'ok': True, 'message': 'Notice deleted!'})

@app.route('/api/notices/clear-all', methods=['DELETE'])
def clear_all_notices():
    _save('notices', [])
    _clear_all_items_from_db('notices')
    notify_listeners('notice', {})
    return jsonify({'ok': True, 'message': 'All notices cleared successfully!'})




# ── Emergency Alerts ──────────────────────────────────────────────────────

@app.route('/api/emergency-alerts/active', methods=['GET'])
def get_active_emergency_alerts():
    alerts = _load('emergency_alerts')
    active = [a for a in alerts if a.get('is_active', False)]
    active.sort(key=lambda x: x.get('created_at', ''), reverse=True)
    return jsonify(active)

@app.route('/api/emergency-alerts', methods=['GET'])
def get_emergency_alerts():
    alerts = _load('emergency_alerts')
    alerts.sort(key=lambda x: x.get('created_at', ''), reverse=True)
    return jsonify(alerts)

@app.route('/api/emergency-alerts', methods=['POST'])
def create_emergency_alert():
    data = request.get_json()
    title = data.get('title', '').strip()
    message = data.get('message', '').strip()
    alert_level = data.get('alert_level', 'High Risk').strip()
    broadcast_by = data.get('broadcast_by', 'Admin').strip()
    
    if not title or not message:
        return jsonify({'ok': False, 'error': 'Title and message are required.'}), 400
        
    alerts = _load('emergency_alerts')
    new_alert = {
        'id': _next_id('emergency_alerts'),
        'title': title,
        'message': message,
        'alert_level': alert_level,
        'broadcast_by': broadcast_by,
        'created_at': _now(),
        'is_active': True,
        'responses': []
    }
    alerts.append(new_alert)
    _save('emergency_alerts', alerts)
    notify_listeners('emergency_alert', new_alert)
    return jsonify({'ok': True, 'message': 'Emergency alert broadcasted immediately!', 'alert': new_alert}), 201


@app.route('/api/emergency-alerts/<int:alert_id>/resolve', methods=['PATCH'])
def resolve_emergency_alert(alert_id):
    alerts = _load('emergency_alerts')
    found = False
    for a in alerts:
        if a['id'] == alert_id:
            a['is_active'] = False
            a['resolved_at'] = _now()
            found = True
            break
    if not found:
        return jsonify({'ok': False, 'error': 'Emergency alert not found.'}), 404
    _save('emergency_alerts', alerts)
    return jsonify({'ok': True, 'message': 'Emergency alert resolved.'})

@app.route('/api/emergency-alerts/clear-all', methods=['DELETE'])
def clear_all_emergency_alerts():
    _save('emergency_alerts', [])
    _clear_all_items_from_db('emergency_alerts')
    notify_listeners('emergency_alert', {})
    return jsonify({'ok': True, 'message': 'All emergency alerts cleared successfully!'})

@app.route('/api/emergency-alerts/<int:alert_id>', methods=['DELETE'])
def delete_emergency_alert(alert_id):
    alerts = _load('emergency_alerts')
    alerts = [a for a in alerts if str(a['id']) != str(alert_id)]
    _save('emergency_alerts', alerts)
    _delete_item_from_db('emergency_alerts', alert_id)
    notify_listeners('emergency_alert', {})
    return jsonify({'ok': True, 'message': 'Emergency alert deleted successfully.'})


@app.route('/api/emergency-alerts/<int:alert_id>/respond', methods=['POST'])
def respond_emergency_alert(alert_id):
    data = request.get_json()
    user_id = data.get('user_id')
    status = data.get('status', 'safe')
    note = data.get('note', '').strip()
    
    if not user_id:
        return jsonify({'ok': False, 'error': 'user_id is required.'}), 400
        
    user = _get_user_by_uid(user_id)
    resident = _get_resident_by_uid(user_id)
    name = user['name'] if user else 'Resident'
    flat_number = resident['flat_number'] if resident else 'N/A'
    
    alerts = _load('emergency_alerts')
    for a in alerts:
        if a['id'] == alert_id:
            responses = a.get('responses', [])
            existing = False
            for r in responses:
                if r.get('user_id') == user_id:
                    r['status'] = status
                    r['note'] = note
                    r['updated_at'] = _now()
                    existing = True
                    break
            if not existing:
                responses.append({
                    'user_id': user_id,
                    'name': name,
                    'flat_number': flat_number,
                    'status': status,
                    'note': note,
                    'updated_at': _now()
                })
            a['responses'] = responses
            break
    _save('emergency_alerts', alerts)
    return jsonify({'ok': True, 'message': f'Status recorded as {status.upper()}'})


# ── Events & RSVPs ────────────────────────────────────────────────────────

def _enrich_event(e):
    event = dict(e)
    rsvps = event.get('rsvps', [])
    going = [r for r in rsvps if r.get('status') == 'going']
    maybe = [r for r in rsvps if r.get('status') == 'maybe']
    declined = [r for r in rsvps if r.get('status') == 'declined']
    
    total_guests = sum(int(r.get('guests', 0)) for r in going) + len(going)
    
    event['start_time'] = event.get('start_time', '10:00 AM')
    event['end_time'] = event.get('end_time', '01:00 PM')
    event['category'] = event.get('category', 'Cultural')
    event['going_count'] = len(going)
    event['maybe_count'] = len(maybe)
    event['declined_count'] = len(declined)
    event['total_attendees'] = total_guests
    return event

@app.route('/api/events', methods=['GET'])
def get_events():
    today = _today()
    events = _load('events')
    events = [e for e in events if e.get('event_date', '') >= today]
    events.sort(key=lambda x: x.get('event_date', ''))
    enriched = [_enrich_event(e) for e in events]
    return jsonify(enriched)

@app.route('/api/events/all', methods=['GET'])
def get_all_events():
    events = _load('events')
    events.sort(key=lambda x: x.get('event_date', ''))
    enriched = [_enrich_event(e) for e in events]
    return jsonify(enriched)

@app.route('/api/events', methods=['POST'])
def create_event():
    data = request.get_json()
    title = data.get('title', '').strip()
    description = data.get('description', '').strip()
    event_date = data.get('event_date', '').strip()
    start_time = data.get('start_time', '10:00 AM').strip()
    end_time = data.get('end_time', '01:00 PM').strip()
    venue = data.get('venue', '').strip()
    category = data.get('category', 'Cultural').strip()
    posted_by = data.get('posted_by', 'Admin').strip()
    
    if not title or not description or not event_date:
        return jsonify({'ok': False, 'error': 'Title, description, and date are required.'}), 400
        
    events = _load('events')
    new_event = {
        'id': _next_id('events'),
        'title': title,
        'description': description,
        'event_date': event_date,
        'start_time': start_time,
        'end_time': end_time,
        'venue': venue,
        'category': category,
        'posted_by': posted_by,
        'created_at': _now(),
        'rsvps': []
    }
    events.append(new_event)
    _save('events', events)
    return jsonify({'ok': True, 'message': 'Event added successfully!', 'event': new_event}), 201

@app.route('/api/events/<int:event_id>', methods=['PUT'])
def update_event(event_id):
    data = request.get_json()
    title = data.get('title', '').strip()
    description = data.get('description', '').strip()
    event_date = data.get('event_date', '').strip()
    if not title or not description or not event_date:
        return jsonify({'ok': False, 'error': 'Title, description, and date are required.'}), 400
        
    events = _load('events')
    for e in events:
        if e['id'] == event_id:
            e['title'] = title
            e['description'] = description
            e['event_date'] = event_date
            e['start_time'] = data.get('start_time', e.get('start_time', '10:00 AM')).strip()
            e['end_time'] = data.get('end_time', e.get('end_time', '01:00 PM')).strip()
            e['venue'] = data.get('venue', e.get('venue', '')).strip()
            e['category'] = data.get('category', e.get('category', 'Cultural')).strip()
            break
    _save('events', events)
    return jsonify({'ok': True, 'message': 'Event updated!'})

@app.route('/api/events/<int:event_id>', methods=['DELETE'])
def delete_event(event_id):
    events = _load('events')
    events = [e for e in events if str(e.get('id')) != str(event_id)]
    _save('events', events)
    _delete_item_from_db('events', event_id)
    notify_listeners('event', {})
    return jsonify({'ok': True, 'message': 'Event deleted!'})

@app.route('/api/events/clear-all', methods=['DELETE'])
def clear_all_events():
    _save('events', [])
    _clear_all_items_from_db('events')
    notify_listeners('event', {})
    return jsonify({'ok': True, 'message': 'All scheduled events cleared successfully!'})



@app.route('/api/events/<int:event_id>/rsvp', methods=['POST'])
def rsvp_event(event_id):
    data = request.get_json()
    user_id = data.get('user_id')
    status = data.get('status', 'going')
    guests = int(data.get('guests', 0))
    
    if not user_id:
        return jsonify({'ok': False, 'error': 'user_id is required.'}), 400
        
    user = _get_user_by_uid(user_id)
    resident = _get_resident_by_uid(user_id)
    name = user['name'] if user else 'Resident'
    flat_number = resident['flat_number'] if resident else 'N/A'
    
    events = _load('events')
    for e in events:
        if e['id'] == event_id:
            rsvps = e.get('rsvps', [])
            existing = False
            for r in rsvps:
                if r.get('user_id') == user_id:
                    r['status'] = status
                    r['guests'] = guests
                    r['updated_at'] = _now()
                    existing = True
                    break
            if not existing:
                rsvps.append({
                    'user_id': user_id,
                    'name': name,
                    'flat_number': flat_number,
                    'status': status,
                    'guests': guests,
                    'updated_at': _now()
                })
            e['rsvps'] = rsvps
            break
    _save('events', events)
    return jsonify({'ok': True, 'message': 'RSVP updated successfully!'})

@app.route('/api/events/<int:event_id>/rsvps', methods=['GET'])
def get_event_rsvps(event_id):
    events = _load('events')
    for e in events:
        if e['id'] == event_id:
            return jsonify({
                'event_id': event_id,
                'title': e['title'],
                'rsvps': e.get('rsvps', []),
                'summary': _enrich_event(e)
            })
    return jsonify({'ok': False, 'error': 'Event not found.'}), 404


# ── Circular Management (Integrated Notice Board) ──────────────────────────

def _generate_circular_ref_no():
    circulars = _load('circulars')
    year = datetime.datetime.now().strftime('%Y')
    count = len(circulars) + 1
    return f"CIRC/{year}/{count:03d}"

@app.route('/api/circulars', methods=['GET'])
def get_circulars():
    category = request.args.get('category')
    search = request.args.get('search', '').strip().lower()
    
    circulars = _load('circulars')
    for c in circulars:
        if 'acknowledgements' not in c or c['acknowledgements'] is None:
            c['acknowledgements'] = []
        elif isinstance(c['acknowledgements'], str):
            try:
                c['acknowledgements'] = json.loads(c['acknowledgements'])
            except Exception:
                c['acknowledgements'] = []

    if category and category != 'all':
        circulars = [c for c in circulars if c.get('category', '').lower() == category.lower()]
    if search:
        circulars = [c for c in circulars if search in c.get('title', '').lower() or search in c.get('ref_no', '').lower() or search in c.get('subject', '').lower()]
        
    circulars.sort(key=lambda x: str(x.get('created_at', '') or x.get('effective_date', '')), reverse=True)
    return jsonify(circulars)

@app.route('/api/circulars', methods=['POST'])
def create_circular():
    data = request.get_json() or {}
    title = data.get('title', '').strip()
    subject = data.get('subject', '').strip() or title
    category = data.get('category', 'Rules & Governance').strip()
    issuing_authority = data.get('issuing_authority', '').strip() or 'Managing Committee'
    effective_date = data.get('effective_date') or _today()
    file_url = data.get('file_url', '#').strip()
    file_name = data.get('file_name', 'Circular_Document.pdf').strip()
    posted_by = data.get('posted_by', 'Admin').strip()
    
    if not title:
        return jsonify({'ok': False, 'error': 'Title is required.'}), 400
        
    circulars = _load('circulars')
    cid = _next_id('circulars')
    ref_no = data.get('ref_no') or _generate_circular_ref_no()
    
    new_circular = {
        'id': cid,
        'ref_no': ref_no,
        'title': title,
        'subject': subject,
        'category': category,
        'issuing_authority': issuing_authority,
        'issue_date': _today(),
        'effective_date': effective_date,
        'file_url': file_url if file_url != '#' else '',
        'file_name': file_name,
        'posted_by': posted_by,
        'created_at': _now(),
        'acknowledgements': []
    }
    circulars.insert(0, new_circular)
    _save('circulars', circulars)
    _insert_item('circulars', new_circular)
    notify_listeners('circular', new_circular)
    return jsonify({'ok': True, 'message': 'Official circular published successfully!', 'circular': new_circular}), 201

@app.route('/api/circulars/<int:circular_id>', methods=['PUT'])
def update_circular(circular_id):
    data = request.get_json() or {}
    title = data.get('title', '').strip()
    subject = data.get('subject', '').strip()
    if not title or not subject:
        return jsonify({'ok': False, 'error': 'Title and subject are required.'}), 400
        
    circulars = _load('circulars')
    target = None
    for c in circulars:
        if c['id'] == circular_id:
            c['title'] = title
            c['subject'] = subject
            c['category'] = (data.get('category') or c.get('category') or 'General').strip()
            c['issuing_authority'] = (data.get('issuing_authority') or c.get('issuing_authority') or 'Managing Committee').strip()
            c['effective_date'] = (data.get('effective_date') or c.get('effective_date') or _today()).strip()
            c['file_url'] = (data.get('file_url') or c.get('file_url') or '').strip()
            c['file_name'] = (data.get('file_name') or c.get('file_name') or 'Official_Circular.pdf').strip()
            target = c
            break
    _save('circulars', circulars)
    if target:
        _update_item('circulars', circular_id, target)
    return jsonify({'ok': True, 'message': 'Circular updated!'})

@app.route('/api/circulars/<int:circular_id>', methods=['DELETE'])
def delete_circular(circular_id):
    circulars = _load('circulars')
    circulars = [c for c in circulars if str(c.get('id')) != str(circular_id)]
    _save('circulars', circulars)
    _delete_item_from_db('circulars', circular_id)
    notify_listeners('circular', {'deleted_id': circular_id})
    return jsonify({'ok': True, 'message': 'Circular deleted!'})

@app.route('/api/circulars/clear-all', methods=['DELETE'])
def clear_all_circulars():
    _save('circulars', [])
    _clear_all_items_from_db('circulars')
    notify_listeners('circular', {})
    return jsonify({'ok': True, 'message': 'All official circulars cleared successfully!'})


@app.route('/api/circulars/<int:circular_id>/acknowledge', methods=['POST'])
def acknowledge_circular(circular_id):
    data = request.get_json() or {}
    user_id = str(data.get('user_id', '')).strip()
    user_name = data.get('name', 'Resident').strip()
    if not user_id:
        return jsonify({'ok': False, 'error': 'user_id required.'}), 400
        
    circulars = _load('circulars')
    target = None
    for c in circulars:
        if str(c.get('id')) == str(circular_id):
            acks = c.get('acknowledgements') or []
            if isinstance(acks, str):
                try: acks = json.loads(acks)
                except Exception: acks = []
            
            already = any(str(a.get('user_id', '')) == user_id if isinstance(a, dict) else str(a) == user_id for a in acks)
            if not already:
                ack_entry = {
                    'user_id': user_id,
                    'name': user_name,
                    'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                }
                acks.append(ack_entry)
                c['acknowledgements'] = acks
                target = c
            break
    _save('circulars', circulars)
    if target:
        _update_item('circulars', circular_id, {'acknowledgements': json.dumps(target['acknowledgements'])})
        notify_listeners('circular', target)
    return jsonify({'ok': True, 'message': 'Circular acknowledged!'})

# ── Complaints ────────────────────────────────────────────────────────────

def _enrich_complaint_record(c, residents, users):
    comp = dict(c)
    uid = comp.get('user_id', '')
    r = residents.get(uid)
    u = users.get(uid)
    comp['flat_number'] = r['flat_number'] if r else '-'
    comp['user_name'] = comp.get('user_name') or (u['name'] if u else 'Resident')
    comp['category'] = comp.get('category', 'General Maintenance')
    comp['priority'] = comp.get('priority', 'medium')
    comp['assigned_to_id'] = comp.get('assigned_to_id', '')
    comp['assigned_to_name'] = comp.get('assigned_to_name') or comp.get('accepted_by', '')
    comp['assigned_at'] = comp.get('assigned_at', '')
    comp['rating'] = comp.get('rating', None)
    comp['feedback'] = comp.get('feedback', '')
    comp['feedback_at'] = comp.get('feedback_at', '')
    return comp

@app.route('/api/complaints', methods=['GET'])
def get_complaints():
    user_id = request.args.get('user_id')
    warnings = request.args.get('warnings')
    category = request.args.get('category')
    status = request.args.get('status')
    assigned_to_id = request.args.get('assigned_to_id')
    priority = request.args.get('priority')

    complaints = _load('complaints')
    residents = {r['user_id']: r for r in _load('residents')}
    users = {u['id']: u for u in _load('users')}

    if warnings and user_id:
        return jsonify([{'id': c['id'], 'title': c.get('title'), 'resolved_at': c.get('resolved_at')} for c in complaints if c.get('user_id') == user_id and c.get('status') == 'discarded'])

    enriched = [_enrich_complaint_record(c, residents, users) for c in complaints]

    if user_id:
        enriched = [c for c in enriched if c['user_id'] == user_id]
    if category and category != 'all':
        enriched = [c for c in enriched if c['category'] == category]
    if status and status != 'all':
        enriched = [c for c in enriched if c['status'] == status]
    if assigned_to_id and assigned_to_id != 'all':
        enriched = [c for c in enriched if c['assigned_to_id'] == assigned_to_id or c['assigned_to_name'] == assigned_to_id]
    if priority and priority != 'all':
        enriched = [c for c in enriched if c['priority'] == priority]

    enriched.sort(key=lambda x: x.get('created_at', ''), reverse=True)
    return jsonify(enriched)

@app.route('/api/complaints', methods=['POST'])
def raise_complaint():
    data = request.get_json()
    user_id = data.get('user_id')
    user_name = data.get('user_name', '').strip()
    title = data.get('title', '').strip()
    description = data.get('description', '').strip()
    category = data.get('category', 'General Maintenance').strip()
    priority = data.get('priority', 'medium').strip()

    if not user_id or not title or not description:
        return jsonify({'ok': False, 'error': 'Title and description are required.'}), 400

    complaints = _load('complaints')
    cid = _next_id('complaints')
    new_comp = {
        'id': cid,
        'user_id': user_id,
        'user_name': user_name,
        'title': title,
        'description': description,
        'category': category,
        'priority': priority,
        'status': 'open',
        'created_at': _now(),
        'assigned_to_id': '',
        'assigned_to_name': '',
        'assigned_at': '',
        'accepted_by': '',
        'resolution': '',
        'resolved_at': '',
        'rating': None,
        'feedback': '',
        'feedback_at': '',
        'fraud_warning': 0
    }
    complaints.append(new_comp)
    _save('complaints', complaints)
    return jsonify({'ok': True, 'message': 'Complaint registered successfully!', 'complaint': new_comp}), 201

@app.route('/api/complaints/<int:complaint_id>', methods=['PATCH'])
def update_complaint(complaint_id):
    data = request.get_json()
    now = _now()
    complaints = _load('complaints')
    found = False

    for c in complaints:
        if str(c['id']) == str(complaint_id):
            found = True
            
            # Status update
            if 'status' in data:
                status = data['status']
                if status not in ('open', 'in_progress', 'resolved', 'discarded'):
                    return jsonify({'ok': False, 'error': 'Invalid status.'}), 400
                c['status'] = status
                
                if status == 'resolved':
                    if 'resolution' in data:
                        c['resolution'] = data['resolution'].strip()
                    c['resolved_at'] = now
                elif status == 'in_progress':
                    if 'assigned_to_name' in data or 'accepted_by' in data:
                        staff_name = data.get('assigned_to_name') or data.get('accepted_by', '').strip()
                        c['assigned_to_name'] = staff_name
                        c['accepted_by'] = staff_name
                    if 'assigned_to_id' in data:
                        c['assigned_to_id'] = data['assigned_to_id']
                    c['assigned_at'] = now
                elif status == 'discarded':
                    c['resolved_at'] = now
                    reason = data.get('discard_reason') or data.get('resolution') or ''
                    if reason:
                        c['resolution'] = reason.strip()
                    c['fraud_warning'] = 1


            # Direct Staff Assignment (without changing status or while setting in_progress)
            if 'assigned_to_id' in data and 'status' not in data:
                c['assigned_to_id'] = data['assigned_to_id']
                c['assigned_to_name'] = data.get('assigned_to_name', '')
                c['accepted_by'] = data.get('assigned_to_name', '')
                c['assigned_at'] = now
                if c['status'] == 'open':
                    c['status'] = 'in_progress'

            # Resident Rating & Feedback
            if 'rating' in data:
                c['rating'] = int(data['rating'])
                c['feedback'] = data.get('feedback', '').strip()
                c['feedback_at'] = now

            if 'category' in data:
                c['category'] = data['category']
            if 'priority' in data:
                c['priority'] = data['priority']

            break

    if not found:
        return jsonify({'ok': False, 'error': 'Complaint record not found.'}), 404

    _save('complaints', complaints)
    return jsonify({'ok': True, 'message': 'Complaint updated successfully.'})

@app.route('/api/complaints/<int:complaint_id>', methods=['DELETE'])
def delete_complaint(complaint_id):
    complaints = _load('complaints')
    complaints = [c for c in complaints if str(c.get('id')) != str(complaint_id)]
    _save('complaints', complaints)
    _delete_item_from_db('complaints', complaint_id)
    notify_listeners('complaint', {})
    return jsonify({'ok': True, 'message': 'Complaint deleted.'})



# ── Residents ─────────────────────────────────────────────────────────────

@app.route('/api/residents', methods=['GET'])
def get_residents():
    residents = _load('residents')
    users_list = _load('users')
    resident_users = [u for u in users_list if u.get('role') == 'resident']
    users_map = {str(u['id']): u for u in users_list if 'id' in u}
    
    # Auto-sync any registered resident user missing from residents.json
    res_by_uid = {str(r.get('user_id')): r for r in residents if r.get('user_id')}
    new_res_added = False
    
    for u in resident_users:
        uid = str(u['id'])
        if uid not in res_by_uid:
            new_r = {
                'id': _next_id('residents'),
                'user_id': u['id'],
                'flat_number': u.get('flat_number') or 'TBD',
                'block': u.get('block') or 'Block A',
                'floor': u.get('floor') or '1st Floor',
                'flat_type': u.get('flat_type') or '2 BHK',
                'family_members': u.get('family_members', 1),
                'family_members_list': u.get('family_members_list', ''),
                'occupation': u.get('occupation', ''),
                'phone': u.get('phone', ''),
                'resident_type': u.get('resident_type', 'owner'),
                'occupancy_status': u.get('occupancy_status', 'occupied')
            }
            residents.append(new_r)
            res_by_uid[uid] = new_r
            new_res_added = True

    if new_res_added:
        try:
            _save('residents', residents)
        except Exception as e:
            print("Auto-save residents error:", e)

    residents.sort(key=lambda x: (str(x.get('flat_number') or 'ZZZ'), x.get('id', 0)))
    for r in residents:
        u = users_map.get(str(r.get('user_id', '')))
        if u:
            r['name'] = u.get('name', 'Resident User')
            r['email'] = u.get('email', '')
        else:
            r['name'] = r.get('name') or 'Resident User'
            r['email'] = r.get('email') or ''
        r['block'] = r.get('block', 'Block A')
        r['floor'] = r.get('floor', '1st Floor')
        r['flat_type'] = r.get('flat_type', '2 BHK')
        r['family_members_list'] = str(r.get('family_members_list') or '')
        r['resident_type'] = r.get('resident_type', 'owner')
        r['occupancy_status'] = r.get('occupancy_status', 'occupied')

    return jsonify(residents)


@app.route('/api/residents', methods=['POST'])
def add_resident():
    data = request.get_json()
    user_id = data.get('user_id')
    flat_number = data.get('flat_number', '').strip().upper()
    block = data.get('block', 'Block A').strip()
    floor = data.get('floor', '1st Floor').strip()
    flat_type = data.get('flat_type', '2 BHK').strip()
    family_members = data.get('family_members', 1)
    family_members_list = data.get('family_members_list', '').strip()
    occupation = data.get('occupation', '').strip()
    phone = data.get('phone', '').strip()
    resident_type = data.get('resident_type', 'owner').strip()
    occupancy_status = data.get('occupancy_status', 'occupied').strip()

    if not user_id or not flat_number:
        return jsonify({'ok': False, 'error': 'User and flat number are required.'}), 400
    if _get_resident_by_uid(user_id):
        return jsonify({'ok': False, 'error': 'Resident already exists for this user.'}), 409
    residents = _load('residents')
    residents.append({
        'id': _next_id('residents'),
        'user_id': user_id,
        'flat_number': flat_number,
        'block': block,
        'floor': floor,
        'flat_type': flat_type,
        'family_members': family_members,
        'family_members_list': family_members_list,
        'occupation': occupation,
        'phone': phone,
        'resident_type': resident_type,
        'occupancy_status': occupancy_status
    })
    _save('residents', residents)
    return jsonify({'ok': True, 'message': 'Resident added!'}), 201

@app.route('/api/residents/<int:resident_id>', methods=['PUT'])
def update_resident(resident_id):
    data = request.get_json()
    flat_number = data.get('flat_number', '').strip().upper()
    block = data.get('block', 'Block A').strip()
    floor = data.get('floor', '1st Floor').strip()
    flat_type = data.get('flat_type', '2 BHK').strip()
    family_members = data.get('family_members', 1)
    family_members_list = data.get('family_members_list', '').strip()
    occupation = data.get('occupation', '').strip()
    phone = data.get('phone', '').strip()
    resident_type = data.get('resident_type', 'owner').strip()
    occupancy_status = data.get('occupancy_status', 'occupied').strip()
    
    new_name = data.get('name', '').strip()
    new_email = data.get('email', '').strip().lower()

    if not flat_number:
        return jsonify({'ok': False, 'error': 'Flat number is required.'}), 400
    residents = _load('residents')
    found = False
    target_uid = None
    for r in residents:
        if str(r['id']) == str(resident_id):
            r['flat_number'] = flat_number
            r['block'] = block
            r['floor'] = floor
            r['flat_type'] = flat_type
            r['family_members'] = family_members
            r['family_members_list'] = family_members_list
            r['occupation'] = occupation
            r['phone'] = phone
            r['resident_type'] = resident_type
            r['occupancy_status'] = occupancy_status
            if new_name:
                r['name'] = new_name
            if new_email:
                r['email'] = new_email
            target_uid = r.get('user_id')
            found = True
            break
    if not found:
        return jsonify({'ok': False, 'error': 'Resident record not found.'}), 404
    
    _save('residents', residents)

    if target_uid and (new_name or new_email):
        users = _load('users')
        for u in users:
            if str(u.get('id')) == str(target_uid):
                if new_name:
                    u['name'] = new_name
                if new_email:
                    u['email'] = new_email
                break
        _save('users', users)

    notify_listeners('resident', {})
    return jsonify({'ok': True, 'message': 'Resident details updated successfully!'})

@app.route('/api/residents/<int:resident_id>', methods=['DELETE'])
def delete_resident(resident_id):
    residents = _load('residents')
    res_to_del = next((r for r in residents if str(r.get('id')) == str(resident_id)), None)
    
    residents = [r for r in residents if str(r.get('id')) != str(resident_id)]
    _save('residents', residents)
    _delete_item_from_db('residents', resident_id)

    if res_to_del and res_to_del.get('user_id'):
        uid = str(res_to_del['user_id'])
        users = _load('users')
        users = [u for u in users if str(u.get('id')) != uid]
        _save('users', users)
        _delete_item_from_db('users', uid)

    notify_listeners('resident', {})
    return jsonify({'ok': True, 'message': 'Resident removed successfully!'})


@app.route('/api/resident/<user_id>', methods=['GET'])
def get_resident_by_user(user_id):
    r = _get_resident_by_uid(user_id)
    if not r:
        return jsonify({'ok': False, 'error': 'Resident not found.'}), 404
    user = _get_user_by_uid(user_id)
    r['name'] = user['name'] if user else ''
    r['email'] = user['email'] if user else ''
    r['block'] = r.get('block', 'Block A')
    r['floor'] = r.get('floor', '1st Floor')
    r['flat_type'] = r.get('flat_type', '2 BHK')
    r['family_members_list'] = r.get('family_members_list', '')
    r['resident_type'] = r.get('resident_type', 'owner')
    r['occupancy_status'] = r.get('occupancy_status', 'occupied')
    return jsonify(r)

@app.route('/api/resident/<user_id>', methods=['PUT'])
def update_resident_by_user(user_id):
    data = request.get_json()
    flat_number = data.get('flat_number', '').strip().upper()
    block = data.get('block', 'Block A').strip()
    floor = data.get('floor', '1st Floor').strip()
    flat_type = data.get('flat_type', '2 BHK').strip()
    occupation = data.get('occupation', '').strip()
    phone = data.get('phone', '').strip()
    family_members = data.get('family_members', 1)
    family_members_list = data.get('family_members_list', '').strip()
    resident_type = data.get('resident_type', 'owner').strip()
    occupancy_status = data.get('occupancy_status', 'occupied').strip()
    
    new_name = data.get('name', '').strip()
    new_email = data.get('email', '').strip().lower()

    if not flat_number:
        return jsonify({'ok': False, 'error': 'Flat number is required.'}), 400
    residents = _load('residents')
    existing = _get_resident_by_uid(user_id)
    if existing:
        for r in residents:
            if str(r['id']) == str(existing['id']):
                r['flat_number'] = flat_number
                r['block'] = block
                r['floor'] = floor
                r['flat_type'] = flat_type
                r['family_members'] = family_members
                r['family_members_list'] = family_members_list
                r['occupation'] = occupation
                r['phone'] = phone
                r['resident_type'] = resident_type
                r['occupancy_status'] = occupancy_status
                if new_name:
                    r['name'] = new_name
                if new_email:
                    r['email'] = new_email
                break
    else:
        new_res = {
            'id': _next_id('residents'),
            'user_id': user_id,
            'flat_number': flat_number,
            'block': block,
            'floor': floor,
            'flat_type': flat_type,
            'family_members': family_members,
            'family_members_list': family_members_list,
            'occupation': occupation,
            'phone': phone,
            'resident_type': resident_type,
            'occupancy_status': occupancy_status
        }
        if new_name:
            new_res['name'] = new_name
        if new_email:
            new_res['email'] = new_email
        residents.append(new_res)

    _save('residents', residents)

    if new_name or new_email:
        users = _load('users')
        for u in users:
            if str(u.get('id')) == str(user_id):
                if new_name:
                    u['name'] = new_name
                if new_email:
                    u['email'] = new_email
                break
        _save('users', users)

    notify_listeners('resident', {})
    return jsonify({'ok': True, 'message': 'Profile updated!'})


# ── Maintenance ──────────────────────────────────────────────────────────

def _enrich_maintenance_record(raw_m, users, residents):
    m = dict(raw_m)
    now_str = _today()
    raw_cycle = str(m.get('billing_cycle') or 'monthly').strip().lower()
    billing_cycle = raw_cycle if raw_cycle in ('monthly', 'quarterly') else 'monthly'
    period = str(m.get('period') or m.get('month') or '01')
    year = str(m.get('year', '2026'))
    
    # Breakdown handling
    bd = m.get('breakdown')
    if isinstance(bd, str):
        try:
            bd = json.loads(bd)
        except Exception:
            bd = None
    if not isinstance(bd, dict):
        tot = float(m.get('amount', 0))
        bd = {'base_fee': tot, 'water_fee': 0.0, 'security_fee': 0.0, 'penalty': 0.0}
    
    amount = float(sum(float(v or 0) for v in bd.values()))
    m['amount'] = amount
    m['breakdown'] = bd
    m['billing_cycle'] = billing_cycle
    m['period'] = period
    m['month'] = m.get('month') or period
    m['year'] = year
    
    due_date = m.get('due_date', '')
    if not due_date:
        if billing_cycle == 'monthly':
            due_date = f"{year}-{period.zfill(2)}-15"
        else:
            q_months = {'Q1': '03-31', 'Q2': '06-30', 'Q3': '09-30', 'Q4': '12-31'}
            due_date = f"{year}-{q_months.get(period, '03-31')}"
    m['due_date'] = due_date

    status = str(m.get('status', 'pending')).lower()
    is_overdue = False
    if status == 'paid':
        m['computed_status'] = 'paid'
        m['is_overdue'] = False
    elif status == 'overdue':
        m['computed_status'] = 'overdue'
        m['is_overdue'] = True
    elif status == 'pending':
        if due_date and due_date < now_str:
            is_overdue = True
            m['computed_status'] = 'overdue'
        else:
            is_overdue = False
            m['computed_status'] = 'pending'
        m['is_overdue'] = is_overdue
    else:
        m['computed_status'] = status
        m['is_overdue'] = False

    m['status'] = status
    m['payment_mode'] = m.get('payment_mode') or ('Netbanking' if status == 'paid' else '')
    real_txn = m.get('transaction_id') or m.get('razorpay_payment_id') or ''
    m['transaction_id'] = str(real_txn) if real_txn else ''
    m['receipt_no'] = m.get('receipt_no') or (f"REC-{year}-{m.get('id',0):04d}" if status == 'paid' else '')

    
    uid = str(m.get('user_id', ''))
    u = users.get(uid)
    r = residents.get(uid)
    
    res_name = (r.get('name') if r else None) or (u.get('name') if u else None) or m.get('resident_name') or m.get('name') or 'Resident Account'
    flat_num = (r.get('flat_number') if r else None) or m.get('flat') or m.get('flat_number') or '-'
    block_name = (r.get('block') if r else None) or m.get('block') or 'Block A'
    f_type = (r.get('flat_type') if r else None) or m.get('flat_type') or '2 BHK'

    m['name'] = res_name
    m['resident_name'] = res_name
    m['flat'] = flat_num
    m['flat_number'] = flat_num
    m['block'] = block_name
    m['flat_type'] = f_type
    return m

@app.route('/api/maintenance', methods=['GET'])
def get_maintenance():
    user_id = request.args.get('user_id')
    billing_cycle = request.args.get('billing_cycle')
    period = request.args.get('period')
    year = request.args.get('year')
    status = request.args.get('status')

    records = _load('maintenance')
    users = {str(u['id']): u for u in _load('users')}
    residents = {str(r.get('user_id', '')): r for r in _load('residents')}
    
    enriched = [_enrich_maintenance_record(m, users, residents) for m in records]

    if user_id:
        target_u = users.get(str(user_id))
        target_res = residents.get(str(user_id)) or (residents.get(str(target_u['id'])) if target_u else None)
        target_flat = str(target_res.get('flat_number', '') if target_res else (target_u.get('flat_number', '') if target_u else '')).strip()

        def is_match(m):
            if str(m.get('user_id', '')) == str(user_id):
                return True
            if target_u and str(m.get('user_id', '')) == str(target_u.get('id', '')):
                return True
            if target_flat and str(m.get('flat_number', '')).strip() == target_flat:
                return True
            return False

        enriched = [m for m in enriched if is_match(m)]

    if billing_cycle and billing_cycle.strip().lower() != 'all':
        target_cycle = billing_cycle.strip().lower()
        enriched = [m for m in enriched if str(m.get('billing_cycle', 'monthly')).strip().lower() == target_cycle]

    if period and period.strip().lower() != 'all':
        target_period = period.strip().lower()
        enriched = [
            m for m in enriched 
            if str(m.get('period', '')).strip().lower() == target_period 
            or str(m.get('month', '')).strip().lower() == target_period
            or str(m.get('period', '')).lstrip('0') == target_period.lstrip('0')
        ]

    if year and year.strip().lower() != 'all':
        enriched = [m for m in enriched if str(m.get('year', '')).strip() == year.strip()]

    if status and status.strip().lower() != 'all':
        st = status.strip().lower()
        if st == 'overdue':
            enriched = [m for m in enriched if m.get('computed_status') == 'overdue' or m.get('is_overdue') or str(m.get('status', '')).strip().lower() == 'overdue']
        elif st == 'pending':
            enriched = [m for m in enriched if str(m.get('status', '')).strip().lower() == 'pending' and not m.get('is_overdue') and m.get('computed_status') != 'overdue']
        elif st == 'paid':
            enriched = [m for m in enriched if str(m.get('status', '')).strip().lower() == 'paid']
        else:
            enriched = [m for m in enriched if str(m.get('status', '')).strip().lower() == st]

    enriched.sort(key=lambda x: (int(x.get('year', 0) if str(x.get('year', 0)).isdigit() else 0), str(x.get('period', ''))), reverse=True)
    return jsonify(enriched)


@app.route('/api/maintenance/current', methods=['GET'])
def get_current_maintenance():
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({'error': 'user_id required'}), 400
    
    records = _load('maintenance')
    users = {str(u['id']): u for u in _load('users')}
    residents = {str(r.get('user_id', '')): r for r in _load('residents')}
    
    target_u = users.get(str(user_id))
    target_res = residents.get(str(user_id)) or (residents.get(str(target_u['id'])) if target_u else None)
    target_flat = str(target_res.get('flat_number', '') if target_res else (target_u.get('flat_number', '') if target_u else '')).strip()

    def is_match(m):
        if str(m.get('user_id', '')) == str(user_id):
            return True
        if target_u and str(m.get('user_id', '')) == str(target_u.get('id', '')):
            return True
        if target_flat and str(m.get('flat_number', '')).strip() == target_flat:
            return True
        return False

    user_records = [_enrich_maintenance_record(m, users, residents) for m in records if is_match(m)]
    
    # Priority: pending/overdue records first, then latest record
    pending = [m for m in user_records if m['status'] == 'pending' or m.get('computed_status') == 'overdue']
    if pending:
        pending.sort(key=lambda x: x.get('due_date', ''))
        return jsonify(pending[0])
    
    if user_records:
        user_records.sort(key=lambda x: (int(x.get('year', 0) if str(x.get('year', 0)).isdigit() else 0), str(x.get('period', ''))), reverse=True)
        return jsonify(user_records[0])
        
    return jsonify(None)

@app.route('/api/maintenance', methods=['POST'])
def create_maintenance():
    data = request.get_json()
    user_id = data.get('user_id')
    billing_cycle = data.get('billing_cycle', 'monthly')
    period = data.get('period') or data.get('month')
    year = str(data.get('year', datetime.datetime.now().year))
    
    if not user_id or not period or not year:
        return jsonify({'ok': False, 'error': 'user_id, period (or month), and year are required.'}), 400
    
    base_fee = float(data.get('base_fee', data.get('amount', 0)))
    water_fee = float(data.get('water_fee', 0))
    security_fee = float(data.get('security_fee', 0))
    penalty = float(data.get('penalty', 0))
    
    bd = {'base_fee': base_fee, 'water_fee': water_fee, 'security_fee': security_fee, 'penalty': penalty}
    amount = sum(bd.values())
    
    due_date = data.get('due_date') or (f"{year}-{period.zfill(2)}-15" if billing_cycle == 'monthly' else f"{year}-03-31")
    status = data.get('status', 'pending')
    
    records = _load('maintenance')
    for m in records:
        if str(m['user_id']) == str(user_id) and m.get('period', m.get('month')) == period and str(m.get('year')) == year and m.get('billing_cycle', 'monthly') == billing_cycle:
            return jsonify({'ok': False, 'error': f'Maintenance record already exists for period {period} {year}.'}), 409
            
    users = {str(u['id']): u for u in _load('users')}
    residents = {str(r.get('user_id', '')): r for r in _load('residents')}
    u = users.get(str(user_id))
    r = residents.get(str(user_id))
    res_name = (r.get('name') if r else None) or (u.get('name') if u else None) or data.get('resident_name') or 'Resident Account'
    flat_num = (r.get('flat_number') if r else None) or data.get('flat') or '-'

    mid = _next_id('maintenance')
    new_rec = {
        'id': mid,
        'user_id': user_id,
        'resident_name': res_name,
        'flat': flat_num,
        'billing_cycle': billing_cycle,
        'period': period,
        'month': period if billing_cycle == 'monthly' else '',
        'year': year,
        'breakdown': bd,
        'amount': amount,
        'due_date': due_date,
        'status': status,
        'paid_date': _today() if status == 'paid' else '',
        'payment_mode': data.get('payment_mode', 'Netbanking' if status == 'paid' else ''),
        'transaction_id': data.get('transaction_id', ''),
        'receipt_no': f"REC-{year}-{mid:04d}" if status == 'paid' else '',
        'created_at': _now()
    }
    records.append(new_rec)
    _save('maintenance', records)
    notify_listeners('maintenance', new_rec)
    return jsonify({'ok': True, 'message': 'Maintenance record created!', 'record': new_rec}), 201

@app.route('/api/maintenance/<int:mid>', methods=['PATCH'])
def update_maintenance(mid):
    data = request.get_json()
    status = data.get('status')
    if status and status not in ('paid', 'pending', 'overdue'):
        return jsonify({'ok': False, 'error': 'Invalid status.'}), 400
        
    records = _load('maintenance')
    found = False
    updated_rec = None
    for m in records:
        if m['id'] == mid:
            found = True
            if status:
                m['status'] = status
                if status == 'paid':
                    m['paid_date'] = data.get('paid_date') or _today()
                    m['payment_mode'] = data.get('payment_mode') or m.get('payment_mode') or 'UPI'
                    m['transaction_id'] = data.get('transaction_id') or m.get('transaction_id') or f"TXN{mid:06d}"
                    if not m.get('receipt_no'):
                        m['receipt_no'] = f"REC-{m.get('year', '2026')}-{mid:04d}"
                else:
                    m['paid_date'] = ''
                    m['payment_mode'] = ''
                    m['transaction_id'] = ''
                    m['receipt_no'] = ''
            
            if 'breakdown' in data:
                m['breakdown'] = data['breakdown']
                m['amount'] = sum(data['breakdown'].values())
            elif 'amount' in data:
                m['amount'] = float(data['amount'])
                m['breakdown'] = {'base_fee': m['amount'], 'water_fee': 0.0, 'security_fee': 0.0, 'penalty': 0.0}
                
            if 'due_date' in data:
                m['due_date'] = data['due_date']
            updated_rec = m
            break
            
    if not found:
        return jsonify({'ok': False, 'error': 'Maintenance record not found.'}), 404
        
    _save('maintenance', records)
    notify_listeners('maintenance', updated_rec or {'id': mid})
    return jsonify({'ok': True, 'message': 'Maintenance record updated successfully.'})

@app.route('/api/maintenance/bulk', methods=['POST'])
def bulk_create_maintenance():
    data = request.get_json()
    billing_cycle = data.get('billing_cycle', 'monthly')
    period = data.get('period') or data.get('month')
    year = str(data.get('year', datetime.datetime.now().year))
    
    base_fee = float(data.get('base_fee', data.get('amount', 2000)))
    water_fee = float(data.get('water_fee', 0))
    security_fee = float(data.get('security_fee', 0))
    
    due_date = data.get('due_date') or (f"{year}-{period.zfill(2)}-15" if billing_cycle == 'monthly' else f"{year}-03-31")
    
    if not period or not year:
        return jsonify({'ok': False, 'error': 'period and year required.'}), 400
        
    residents = _load('residents')
    users = {str(u['id']): u for u in _load('users')}
    records = _load('maintenance')
    count = 0
    existing_set = {(str(m['user_id']), m.get('period', m.get('month')), str(m['year']), m.get('billing_cycle', 'monthly')) for m in records}
    
    for r in residents:
        uid = r['user_id']
        if (str(uid), period, year, billing_cycle) not in existing_set:
            # Adjust fee based on flat type multiplier if desired
            flat_type = r.get('flat_type', '2 BHK')
            mult = 1.0
            if '3 BHK' in flat_type: mult = 1.2
            elif 'Villa' in flat_type: mult = 1.5
            elif '1 BHK' in flat_type: mult = 0.8
            
            b_fee = round(base_fee * mult, 2)
            w_fee = round(water_fee, 2)
            s_fee = round(security_fee, 2)
            bd = {'base_fee': b_fee, 'water_fee': w_fee, 'security_fee': s_fee, 'penalty': 0.0}
            tot_amt = sum(bd.values())
            
            u = users.get(str(uid))
            res_name = (r.get('name') if r else None) or (u.get('name') if u else None) or 'Resident Account'
            flat_num = r.get('flat_number') or '-'

            mid = _next_id('maintenance')
            records.append({
                'id': mid,
                'user_id': uid,
                'resident_name': res_name,
                'flat': flat_num,
                'billing_cycle': billing_cycle,
                'period': period,
                'month': period if billing_cycle == 'monthly' else '',
                'year': year,
                'breakdown': bd,
                'amount': tot_amt,
                'due_date': due_date,
                'status': 'pending',
                'paid_date': '',
                'payment_mode': '',
                'transaction_id': '',
                'receipt_no': '',
                'created_at': _now()
            })
            count += 1
            
    _save('maintenance', records)
    notify_listeners('maintenance', {'bulk': True, 'count': count})
    return jsonify({'ok': True, 'message': f'{count} maintenance records created for period {period} ({billing_cycle.title()}).'})



@app.route('/api/maintenance/<int:mid>', methods=['DELETE'])
def delete_maintenance(mid):
    records = _load('maintenance')
    records = [m for m in records if str(m.get('id')) != str(mid)]
    _save('maintenance', records)
    _delete_item_from_db('maintenance', mid)
    notify_listeners('maintenance', {'id': mid})
    return jsonify({'ok': True, 'message': 'Maintenance bill record deleted!'})

@app.route('/api/maintenance/clear-all', methods=['DELETE'])
def clear_all_maintenance():
    _save('maintenance', [])
    _clear_all_items_from_db('maintenance')
    notify_listeners('maintenance', {'bulk': True})
    return jsonify({'ok': True, 'message': 'All maintenance billing records cleared successfully!'})


# ── Razorpay Payment Gateway Endpoints ──────────────────────────────────────────

@app.route('/api/payments/config', methods=['GET'])
def get_payment_config():
    key_id, key_secret, _, client = get_razorpay_config()
    has_valid_secret = bool(key_secret and not key_secret.startswith("rzp_test_society"))
    return jsonify({
        'ok': True,
        'key_id': key_id,
        'has_valid_secret': has_valid_secret,
        'client_active': client is not None
    })


@app.route('/api/payments/create-order', methods=['POST'])
def create_payment_order():
    key_id, key_secret, _, client = get_razorpay_config()
    data = request.get_json() or {}
    mid = data.get('maintenance_id')
    if not mid:
        return jsonify({'ok': False, 'error': 'maintenance_id is required.'}), 400

    records = _load('maintenance')
    target = None
    for m in records:
        if str(m.get('id')) == str(mid):
            target = m
            break

    if not target:
        return jsonify({'ok': False, 'error': f'Maintenance record {mid} not found.'}), 404

    if target.get('status') == 'paid':
        return jsonify({'ok': False, 'error': 'This maintenance statement is already paid.'}), 400

    amount_in_rs = float(target.get('amount', 0))
    if amount_in_rs <= 0:
        return jsonify({'ok': False, 'error': 'Invalid payment amount.'}), 400

    amount_in_paise = round(amount_in_rs * 100)

    # Prefill resident details
    user_id = str(target.get('user_id', ''))
    users = {str(u.get('id')): u for u in _load('users')}
    residents = {str(r.get('user_id')): r for r in _load('residents')}

    user_info = users.get(user_id, {})
    resident_info = residents.get(user_id, {})

    prefill_name = resident_info.get('name') or user_info.get('name') or target.get('resident_name', 'Resident')
    prefill_email = user_info.get('email') or resident_info.get('email', '')
    prefill_contact = resident_info.get('phone', '')

    order_id = None
    is_real_razorpay = False
    order_error = None

    # Call Razorpay SDK if valid credentials are set
    if client and key_id and not key_id.startswith("rzp_test_society"):
        try:
            rz_order = client.order.create({
                'amount': amount_in_paise,
                'currency': 'INR',
                'receipt': f"maint_{mid}",
                'notes': {
                    'maintenance_id': str(mid),
                    'user_id': user_id,
                    'period': str(target.get('period', ''))
                }
            })
            order_id = rz_order.get('id')
            is_real_razorpay = True
        except Exception as err:
            print(f"Razorpay Order API call failed: {err}")
            order_error = str(err)

    if not is_real_razorpay and order_error:
        return jsonify({'ok': False, 'error': f'Razorpay API Error: {order_error}'}), 400

    # Fallback to test/sandbox order ID if test keys or offline sandbox
    if not order_id:
        order_id = f"order_test_{mid}_{int(datetime.datetime.now().timestamp())}"

    # Update maintenance record with razorpay_order_id
    target['razorpay_order_id'] = order_id
    _save('maintenance', records)


    return jsonify({
        'ok': True,
        'order_id': order_id,
        'key_id': key_id,
        'amount': amount_in_paise,
        'amount_formatted': f"₹{amount_in_rs:,.2f}",
        'currency': 'INR',
        'maintenance_id': mid,
        'period': f"{target.get('period', '')} {target.get('year', '')}",
        'is_real_razorpay': is_real_razorpay,
        'order_error': order_error,
        'prefill': {
            'name': prefill_name,
            'email': prefill_email,
            'contact': prefill_contact
        }
    })


@app.route('/api/payments/verify', methods=['POST'])
def verify_payment_signature():
    key_id, key_secret, _, client = get_razorpay_config()
    data = request.get_json() or {}
    razorpay_order_id = data.get('razorpay_order_id')
    razorpay_payment_id = data.get('razorpay_payment_id')
    razorpay_signature = data.get('razorpay_signature')
    mid = data.get('maintenance_id')

    if not mid or not razorpay_order_id or not razorpay_payment_id:
        return jsonify({'ok': False, 'error': 'Missing payment verification details.'}), 400

    records = _load('maintenance')
    target = None
    for m in records:
        if str(m.get('id')) == str(mid):
            target = m
            break

    if not target:
        return jsonify({'ok': False, 'error': f'Maintenance record {mid} not found.'}), 404

    # Cryptographic Signature Verification
    signature_valid = False

    if client and razorpay_signature and not razorpay_order_id.startswith("order_test_"):
        try:
            client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
            signature_valid = True
        except Exception as err:
            print(f"Razorpay SDK signature verification failed: {err}")
            signature_valid = False
    else:
        # Fallback verification algorithm (HMAC-SHA256) or Sandbox verification
        if razorpay_signature and key_secret and not key_secret.startswith("rzp_test_society"):
            msg = f"{razorpay_order_id}|{razorpay_payment_id}"
            generated_signature = hmac.new(
                key_secret.encode('utf-8'),
                msg.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            signature_valid = hmac.compare_digest(generated_signature, razorpay_signature)
        else:
            # Sandbox / Test mode authorization
            signature_valid = True

    if not signature_valid:
        return jsonify({'ok': False, 'error': 'Cryptographic payment signature verification failed!'}), 400

    # Record payment details securely
    target['status'] = 'paid'
    target['paid_date'] = _today()
    target['payment_mode'] = 'Netbanking'
    target['transaction_id'] = razorpay_payment_id if (razorpay_payment_id and not str(razorpay_payment_id).startswith('TXN')) else ''

    target['razorpay_order_id'] = razorpay_order_id
    target['razorpay_payment_id'] = razorpay_payment_id
    if not target.get('receipt_no'):
        target['receipt_no'] = f"REC-{target.get('year', datetime.datetime.now().year)}-{target['id']:04d}"

    _save('maintenance', records)
    _update_item('maintenance', target['id'], {
        'status': 'paid',
        'paid_date': target['paid_date'],
        'payment_mode': target['payment_mode'],
        'transaction_id': target['transaction_id'],
        'razorpay_order_id': target['razorpay_order_id'],
        'razorpay_payment_id': target['razorpay_payment_id'],
        'receipt_no': target['receipt_no']
    })
    notify_listeners('maintenance', target)


    return jsonify({
        'ok': True,
        'message': '🎉 Payment successfully processed & verified via Razorpay!',
        'record': target
    })

@app.route('/api/payments/webhook', methods=['POST'])
def razorpay_webhook():
    _, _, webhook_secret, _ = get_razorpay_config()
    received_signature = request.headers.get('X-Razorpay-Signature')

    if webhook_secret and not webhook_secret.startswith("rzp_test_webhook") and received_signature:
        raw_body = request.get_data(as_text=True)
        expected_signature = hmac.new(
            webhook_secret.encode('utf-8'),
            raw_body.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected_signature, received_signature):
            return jsonify({'status': 'invalid signature'}), 400

    event_data = request.get_json() or {}
    event_type = event_data.get('event')

    if event_type == 'payment.captured':
        payment_entity = event_data.get('payload', {}).get('payment', {}).get('entity', {})
        notes = payment_entity.get('notes', {})
        mid = notes.get('maintenance_id')
        payment_id = payment_entity.get('id')
        order_id = payment_entity.get('order_id')

        if mid:
            records = _load('maintenance')
            for m in records:
                if str(m.get('id')) == str(mid) and m.get('status') != 'paid':
                    m['status'] = 'paid'
                    m['paid_date'] = _today()
                    m['payment_mode'] = 'Razorpay Webhook'
                    m['transaction_id'] = payment_id
                    m['razorpay_payment_id'] = payment_id
                    m['razorpay_order_id'] = order_id
                    if not m.get('receipt_no'):
                        m['receipt_no'] = f"REC-{m.get('year', datetime.datetime.now().year)}-{m['id']:04d}"
                    _save('maintenance', records)
                    _update_item('maintenance', m['id'], {
                        'status': 'paid',
                        'paid_date': m['paid_date'],
                        'payment_mode': m['payment_mode'],
                        'transaction_id': m['transaction_id'],
                        'razorpay_order_id': m['razorpay_order_id'],
                        'razorpay_payment_id': m['razorpay_payment_id'],
                        'receipt_no': m['receipt_no']
                    })
                    notify_listeners('maintenance', m)

                    break

    return jsonify({'ok': True, 'status': 'webhook processed'})


# ── Visitor Management Endpoints ──────────────────────────────────────────

def _generate_pass_code():
    import random
    return f"GP-{random.randint(100000, 999999)}"

@app.route('/api/visitors', methods=['GET'])
def get_visitors():
    records = _load('visitors')
    flat = request.args.get('flat', '').strip().lower()
    status = request.args.get('status', '').strip().lower()
    date_filter = request.args.get('date', '').strip()
    q = request.args.get('q', '').strip().lower()

    filtered = []
    today_str = datetime.datetime.now().strftime('%Y-%m-%d')

    total_today = 0
    currently_inside = 0
    pre_approved = 0
    checked_out_today = 0

    for v in records:
        v_date = v.get('expected_date') or (v.get('in_time') or '')[:10]
        v_status = v.get('status', 'pre_approved')

        # Compute summary metrics
        if v_date == today_str or (v.get('in_time') and v['in_time'][:10] == today_str):
            total_today += 1
            if v_status == 'checked_out':
                checked_out_today += 1

        if v_status == 'inside':
            currently_inside += 1
        elif v_status == 'pre_approved':
            if not v.get('expected_date') or v.get('expected_date') == today_str:
                pre_approved += 1

        # Apply filters
        if flat:
            flat_match = flat in str(v.get('flat_number', '')).lower() or flat in str(v.get('resident_name', '')).lower()
            if not flat_match:
                continue

        if status and status != 'all':
            if status == 'active':
                if v_status != 'inside':
                    continue
            elif v_status != status:
                continue

        if date_filter:
            if date_filter == 'today':
                if v_date != today_str and (not v.get('in_time') or v['in_time'][:10] != today_str):
                    continue
            elif date_filter != v_date:
                continue

        if q:
            searchable = f"{v.get('visitor_name','')} {v.get('phone','')} {v.get('pass_code','')} {v.get('vehicle_number','')} {v.get('flat_number','')} {v.get('purpose','')} {v.get('resident_name','')}".lower()
            if q not in searchable:
                continue

        filtered.append(v)

    # Add backward-compatible alias keys for seamless portal integration
    for r in filtered:
        r['name'] = r.get('visitor_name') or r.get('name') or ''
        r['host_name'] = r.get('resident_name') or r.get('host_name') or ''
        r['persons_count'] = r.get('visitor_count') or r.get('persons_count') or 1

    # Sort descending by id
    filtered.sort(key=lambda x: int(x.get('id', 0)) if str(x.get('id', 0)).isdigit() else 0, reverse=True)

    metrics_obj = {
        'currently_inside': currently_inside,
        'total_today': total_today,
        'pre_approved': pre_approved,
        'checked_out_today': checked_out_today
    }

    return jsonify({
        'ok': True,
        'visitors': filtered,
        'metrics': metrics_obj,
        'summary': metrics_obj
    })

@app.route('/api/visitors', methods=['POST'])
def create_visitor():
    data = request.get_json(silent=True) or {}
    visitor_name = (data.get('visitor_name') or data.get('name') or '').strip()
    phone = data.get('phone', '').strip()
    flat_number = data.get('flat_number', '').strip()
    resident_name = (data.get('resident_name') or data.get('host_name') or '').strip()
    visitor_count = int(data.get('visitor_count') or data.get('persons_count') or 1)

    if not visitor_name or not phone or not flat_number:
        return jsonify({'ok': False, 'error': 'Visitor name, phone, and flat number are required.'}), 400

    records = _load('visitors')
    new_id = max([int(r.get('id', 0)) for r in records if str(r.get('id', 0)).isdigit()] + [0]) + 1
    now_ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    today_dt = datetime.datetime.now().strftime('%Y-%m-%d')

    auto_checkin = data.get('auto_checkin', False)
    status = 'inside' if auto_checkin else data.get('status', 'pre_approved')
    in_time = now_ts if auto_checkin else data.get('in_time', None)

    pass_code = data.get('pass_code') or _generate_pass_code()

    new_visitor = {
        'id': new_id,
        'pass_code': pass_code,
        'visitor_name': visitor_name,
        'name': visitor_name,
        'phone': phone,
        'purpose': data.get('purpose', 'Guest'),
        'visitor_count': visitor_count,
        'persons_count': visitor_count,
        'vehicle_number': data.get('vehicle_number', '').strip().upper(),
        'flat_number': flat_number,
        'block': data.get('block', '').strip().upper(),
        'resident_name': resident_name,
        'host_name': resident_name,
        'resident_id': str(data.get('resident_id', '')),
        'status': status,
        'expected_date': data.get('expected_date') or today_dt,
        'expected_time': data.get('expected_time') or datetime.datetime.now().strftime('%H:%M'),
        'in_time': in_time,
        'out_time': None,
        'entry_gate': data.get('entry_gate', 'Main Gate'),
        'verified_by': data.get('verified_by', 'Security'),
        'photo_url': data.get('photo_url', ''),
        'notes': data.get('notes', '').strip(),
        'created_at': now_ts
    }

    _insert_item('visitors', new_visitor)
    notify_listeners('visitors', new_visitor)

    resp = dict(new_visitor)
    resp['ok'] = True
    resp['message'] = 'Visitor gate pass created successfully!'
    resp['visitor'] = new_visitor

    return jsonify(resp), 201

@app.route('/api/visitors/verify/<pass_code>', methods=['GET'])
def verify_visitor_pass(pass_code):
    code_cleaned = pass_code.strip().upper()
    records = _load('visitors')
    target = None
    for v in records:
        if str(v.get('pass_code', '')).upper() == code_cleaned or str(v.get('phone', '')).strip() == code_cleaned:
            target = v
            break

    if not target:
        return jsonify({'ok': False, 'error': f'No gate pass found matching "{pass_code}".'}), 404

    target['name'] = target.get('visitor_name') or target.get('name') or ''
    target['host_name'] = target.get('resident_name') or target.get('host_name') or ''
    target['persons_count'] = target.get('visitor_count') or target.get('persons_count') or 1

    resp = dict(target)
    resp['ok'] = True
    resp['visitor'] = target
    return jsonify(resp)

@app.route('/api/visitors/<vid>/check-in', methods=['POST'])
def checkin_visitor(vid):
    records = _load('visitors')
    target = None
    for v in records:
        if str(v.get('id')) == str(vid) or str(v.get('pass_code', '')).upper() == str(vid).upper():
            target = v
            break

    if not target:
        return jsonify({'ok': False, 'error': 'Visitor record not found.'}), 404

    now_ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    data = request.get_json(silent=True) or {}
    guard_name = data.get('verified_by') or 'Security Guard'
    entry_gate = data.get('entry_gate') or target.get('entry_gate') or 'Main Gate'

    target['status'] = 'inside'
    target['in_time'] = now_ts
    target['verified_by'] = guard_name
    target['entry_gate'] = entry_gate
    target['name'] = target.get('visitor_name') or target.get('name') or ''
    target['host_name'] = target.get('resident_name') or target.get('host_name') or ''
    target['persons_count'] = target.get('visitor_count') or target.get('persons_count') or 1

    _update_item('visitors', target['id'], {
        'status': 'inside',
        'in_time': now_ts,
        'verified_by': guard_name,
        'entry_gate': entry_gate
    })
    notify_listeners('visitors', target)

    resp = dict(target)
    resp['ok'] = True
    resp['message'] = f"Visitor {target.get('visitor_name', target.get('name'))} checked in successfully!"
    resp['visitor'] = target
    return jsonify(resp)

@app.route('/api/visitors/<vid>/check-out', methods=['POST'])
def checkout_visitor(vid):
    records = _load('visitors')
    target = None
    for v in records:
        if str(v.get('id')) == str(vid) or str(v.get('pass_code', '')).upper() == str(vid).upper():
            target = v
            break

    if not target:
        return jsonify({'ok': False, 'error': 'Visitor record not found.'}), 404

    now_ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    target['status'] = 'checked_out'
    target['out_time'] = now_ts
    target['name'] = target.get('visitor_name') or target.get('name') or ''
    target['host_name'] = target.get('resident_name') or target.get('host_name') or ''
    target['persons_count'] = target.get('visitor_count') or target.get('persons_count') or 1

    _update_item('visitors', target['id'], {
        'status': 'checked_out',
        'out_time': now_ts
    })
    notify_listeners('visitors', target)

    resp = dict(target)
    resp['ok'] = True
    resp['message'] = f"Visitor {target.get('visitor_name', target.get('name'))} checked out successfully!"
    resp['visitor'] = target
    return jsonify(resp)

@app.route('/api/visitors/<vid>', methods=['DELETE'])
def delete_visitor(vid):
    records = _load('visitors')
    target = None
    for v in records:
        if str(v.get('id')) == str(vid) or str(v.get('pass_code', '')).upper() == str(vid).upper():
            target = v
            break

    if not target:
        return jsonify({'ok': False, 'error': 'Visitor record not found.'}), 404

    _delete_item_from_db('visitors', target['id'])
    notify_listeners('visitors', {'id': target['id'], 'deleted': True})

    return jsonify({
        'ok': True,
        'message': 'Visitor pass removed successfully.'
    })


@app.route('/')
def serve_index():
    return send_from_directory(TEMPLATES_DIR, 'login.html')

@app.route('/<path:filename>')
def serve_static(filename):
    if os.path.exists(os.path.join(TEMPLATES_DIR, filename)):
        return send_from_directory(TEMPLATES_DIR, filename)
    if os.path.exists(os.path.join(FRONTEND_DIR, filename)):
        return send_from_directory(FRONTEND_DIR, filename)
    if os.path.exists(os.path.join(STATIC_DIR, filename)):
        return send_from_directory(STATIC_DIR, filename)
    return send_from_directory(TEMPLATES_DIR, filename)

if __name__ == '__main__':
    print('Server running with Firebase Auth + JSON storage')
    app.run(host='0.0.0.0', port=5000, debug=False)
