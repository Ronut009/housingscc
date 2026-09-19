import os
import json
import requests
from dotenv import load_dotenv

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, '.env'))
load_dotenv()

DEFAULT_SUPABASE_URL = "https://zncpioewulitydsebdmj.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_publishable_hubRK7WtGJ-0l7oa9hV2IA_qa1rB0kr"

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
if not SUPABASE_URL or "your-project.supabase.co" in SUPABASE_URL or "your_supabase" in SUPABASE_URL:
    SUPABASE_URL = DEFAULT_SUPABASE_URL

SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", os.environ.get("SUPABASE_KEY", os.environ.get("SUPABASE_ANON_KEY", ""))).strip()
if not SUPABASE_KEY or "your_supabase" in SUPABASE_KEY:
    SUPABASE_KEY = DEFAULT_SUPABASE_KEY

if not SUPABASE_URL or not SUPABASE_KEY:
    print("ERROR: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_KEY) must be set in environment variables.")
    exit(1)

DATA_DIR = os.path.join(BASE, 'data')

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "resolution=merge-duplicates"
}

TABLES = [
    'users',
    'residents',
    'notices',
    'circulars',
    'events',
    'complaints',
    'maintenance',
    'emergency_alerts',
    'visitors'
]

def load_json(name):
    file_path = os.path.join(DATA_DIR, f"{name}.json")
    if not os.path.exists(file_path):
        print(f"Skipping {name}: file not found at {file_path}")
        return []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"Error reading {file_path}: {e}")
        return []

def sanitize_user(user):
    # Security requirement: strip plaintext password
    clean = dict(user)
    clean.pop('password', None)
    return clean

def migrate():
    print(f"Starting Supabase Data Migration using target: {SUPABASE_URL}")
    
    for table in TABLES:
        data = load_json(table)
        if not data:
            print(f"[{table}] No data to migrate.")
            continue
        
        if table == 'users':
            data = [sanitize_user(u) for u in data]
            
        print(f"[{table}] Migrating {len(data)} records...")
        url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{table}"
        
        success_count = 0
        for item in data:
            try:
                resp = requests.post(url, headers=HEADERS, json=item, timeout=10)
                if resp.status_code in (200, 201, 204):
                    success_count += 1
                else:
                    print(f"[{table}] Failed to insert id={item.get('id')}: {resp.status_code} - {resp.text}")
            except Exception as e:
                print(f"[{table}] Error inserting id={item.get('id')}: {e}")
        
        print(f"[{table}] Successfully migrated {success_count}/{len(data)} records.")

    print("\n--- Sequence Reset SQL Statements ---")
    print("If using PostgREST directly, run the following SQL statements in Supabase SQL Editor to align identity sequences:")
    for table in ['residents', 'notices', 'circulars', 'events', 'complaints', 'maintenance', 'emergency_alerts', 'visitors']:
        print(f"SELECT setval(pg_get_serial_sequence('public.{table}', 'id'), coalesce(max(id), 0) + 1, false) FROM public.{table};")
        
    print("\nMigration completed!")

if __name__ == '__main__':
    migrate()
