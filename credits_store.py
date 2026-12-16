"""Voxa Audio Lab — SQLite credit ledger for music & studio GPU jobs.

Each user has two credit buckets:
  - monthly: recurring plan credits (reset each billing cycle on Stripe invoice.paid)
  - pack:    non-expiring credits (4 one-time Welcome Credits + $3 Micro Top-Up Packs)

Deductions consume monthly credits first, then pack credits. Every mutation is atomic
inside a SQLite transaction, and every grant/refund is idempotent by unique key so
Stripe webhook retries or duplicate refunds never double-credit an account.
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid

WELCOME_CREDITS = int(os.environ.get('VOXA_WELCOME_CREDITS', '4'))

def unlimited_tester(user_id):
    """One local account, selected by the SHA-256 of its immutable ID. Off by default."""
    expected = os.environ.get('VOXA_TESTER_ID_SHA256', '').strip().lower()
    if not re.fullmatch(r'[a-f0-9]{64}', expected) or not re.fullmatch(r'usr_[a-f0-9]{16}', user_id or ''):
        return False
    return hmac.compare_digest(hashlib.sha256(user_id.encode()).hexdigest(), expected)


PLAN_CREDITS = {
    'studio_monthly': 200,
    'studio_annual': 220,
    'producer_monthly': 600,
    'pack_micro': 120,
}

# Credit cost per ACE-Step operation (1 credit ≈ $0.005 fully-loaded Modal L4 cost)
TASK_CREDIT_COSTS = {
    'draft': 0,          # 5Hz LM lyric / blueprint writer
    'analyze': 0,        # understand_music BPM/key/lyrics detector
    'compile': 0,        # pre-flight prompt & Arabic normalizer
    'text2music': 1,     # xl-turbo up to 4 min (2 for 4–10 min or xl-sft HD)
    'soundtrack': 1,     # jingle / loop bed / chapter transition
    'cover': 1,          # remix / style transfer
    'repaint': 1,        # localized line repaint or extend
    'lego': 2,           # xl-base multi-track instrument layer overdub
    'extract': 2,        # xl-base single stem extraction
    'extract_pack': 4,   # xl-base multi-stem studio ZIP pack
    'complete': 2,       # xl-base Vocal->Band accompaniment
}


def compute_cost(task_type, quality='fast', duration=120, batch_size=1):
    """Return the exact credit cost for a music job."""
    task = (task_type or 'text2music').lower()
    base = TASK_CREDIT_COSTS.get(task, 1)
    if base == 0:
        return 0
    cost = base
    q = str(quality or 'fast').strip().lower()
    if task in ('text2music', 'soundtrack', 'cover') and q in ('pro', 'elevenlabs'):
        cost = max(cost, 3)
    elif task in ('text2music', 'soundtrack', 'cover') and q in ('hd', 'ace_xl', 'lyria4', 'lyria_4'):
        cost = max(cost, 2)
    if task in ('text2music', 'soundtrack') and (duration or 0) > 240:
        cost += 1
    if (batch_size or 1) >= 4:
        cost += 1
    return cost


class InsufficientCredits(Exception):
    def __init__(self, needed, available):
        super().__init__(f'Need {needed} credits, but only {available} available.')
        self.needed = needed
        self.available = available


class CreditLedger:
    """Thread-safe SQLite credit ledger."""

    def __init__(self, db_path):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('PRAGMA journal_mode=WAL')
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS wallets (
                        user_id TEXT PRIMARY KEY,
                        monthly INTEGER NOT NULL DEFAULT 0,
                        pack INTEGER NOT NULL DEFAULT 0,
                        welcome_claimed INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL DEFAULT 0
                    );
                    CREATE TABLE IF NOT EXISTS ledger (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id TEXT NOT NULL,
                        delta_monthly INTEGER NOT NULL DEFAULT 0,
                        delta_pack INTEGER NOT NULL DEFAULT 0,
                        kind TEXT NOT NULL,
                        idempotency_key TEXT UNIQUE,
                        note TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY,
                        email TEXT UNIQUE NOT NULL,
                        pw_salt TEXT NOT NULL,
                        pw_hash TEXT NOT NULL,
                        tier TEXT NOT NULL DEFAULT 'free',
                        stripe_customer TEXT,
                        stripe_subscription TEXT,
                        stripe_event_ts REAL NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger(user_id, created_at DESC);
                """)
            finally:
                conn.close()

    def _ensure_wallet(self, conn, user_id):
        conn.execute(
            'INSERT OR IGNORE INTO wallets (user_id, monthly, pack, welcome_claimed, updated_at) VALUES (?, 0, 0, 0, ?)',
            (user_id, time.time()),
        )

    def ensure_welcome(self, user_id, amount=WELCOME_CREDITS):
        """Grant one-time Welcome Credits on first verified sign-in. Returns True if newly granted."""
        if not user_id or amount <= 0:
            return False
        key = f'welcome:{user_id}'
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                self._ensure_wallet(conn, user_id)
                row = conn.execute('SELECT welcome_claimed FROM wallets WHERE user_id = ?', (user_id,)).fetchone()
                if row and row['welcome_claimed']:
                    conn.execute('COMMIT')
                    return False
                now = time.time()
                conn.execute(
                    'INSERT INTO ledger (user_id, delta_monthly, delta_pack, kind, idempotency_key, note, created_at) '
                    'VALUES (?, 0, ?, ?, ?, ?, ?)',
                    (user_id, amount, 'welcome', key, 'Welcome credits for Voxa Audio Lab', now),
                )
                conn.execute(
                    'UPDATE wallets SET pack = pack + ?, welcome_claimed = 1, updated_at = ? WHERE user_id = ?',
                    (amount, now, user_id),
                )
                conn.execute('COMMIT')
                return True
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                return False
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def balance(self, user_id, include_history=False):
        """Return the user's current credit balances."""
        if not user_id:
            return {'total': 0, 'monthly': 0, 'pack': 0, 'welcome_claimed': False}
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    'SELECT monthly, pack, welcome_claimed FROM wallets WHERE user_id = ?', (user_id,)
                ).fetchone()
                monthly = int(row['monthly']) if row else 0
                pack = int(row['pack']) if row else 0
                out = {
                    'total': monthly + pack,
                    'monthly': monthly,
                    'pack': pack,
                    'welcome_claimed': bool(row['welcome_claimed']) if row else False,
                }
                if unlimited_tester(user_id):
                    out['unlimited'] = True
                if include_history:
                    rows = conn.execute(
                        'SELECT delta_monthly, delta_pack, kind, note, created_at FROM ledger '
                        'WHERE user_id = ? ORDER BY id DESC LIMIT 25',
                        (user_id,),
                    ).fetchall()
                    out['history'] = [dict(r) for r in rows]
                return out
            finally:
                conn.close()

    def grant_pack(self, user_id, amount, idempotency_key, note='Credit pack purchase'):
        """Add non-expiring pack credits idempotently. Returns True if applied, False if duplicate."""
        if amount <= 0:
            return False
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                self._ensure_wallet(conn, user_id)
                now = time.time()
                conn.execute(
                    'INSERT INTO ledger (user_id, delta_monthly, delta_pack, kind, idempotency_key, note, created_at) '
                    'VALUES (?, 0, ?, ?, ?, ?, ?)',
                    (user_id, amount, 'pack_grant', idempotency_key, note, now),
                )
                conn.execute(
                    'UPDATE wallets SET pack = pack + ?, updated_at = ? WHERE user_id = ?',
                    (amount, now, user_id),
                )
                conn.execute('COMMIT')
                return True
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                return False
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def reset_monthly(self, user_id, amount, idempotency_key, note='Monthly plan credits'):
        """Reset monthly bucket to `amount` on subscription activation/renewal, keeping pack credits."""
        if amount < 0:
            return False
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                self._ensure_wallet(conn, user_id)
                row = conn.execute('SELECT monthly FROM wallets WHERE user_id = ?', (user_id,)).fetchone()
                old_monthly = int(row['monthly']) if row else 0
                delta = amount - old_monthly
                now = time.time()
                conn.execute(
                    'INSERT INTO ledger (user_id, delta_monthly, delta_pack, kind, idempotency_key, note, created_at) '
                    'VALUES (?, ?, 0, ?, ?, ?, ?)',
                    (user_id, delta, 'monthly_reset', idempotency_key, note, now),
                )
                conn.execute(
                    'UPDATE wallets SET monthly = ?, updated_at = ? WHERE user_id = ?',
                    (amount, now, user_id),
                )
                conn.execute('COMMIT')
                return True
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                return False
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def deduct(self, user_id, amount, job_id, note='Music generation'):
        """Atomically deduct credits (monthly first, then pack). Returns updated balance dict."""
        if amount <= 0:
            return self.balance(user_id)
        key = f'deduct:{job_id}'
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                self._ensure_wallet(conn, user_id)
                row = conn.execute('SELECT monthly, pack FROM wallets WHERE user_id = ?', (user_id,)).fetchone()
                monthly, pack = int(row['monthly']), int(row['pack'])
                total = monthly + pack
                if total < amount:
                    conn.execute('ROLLBACK')
                    raise InsufficientCredits(amount, total)
                from_monthly = min(monthly, amount)
                from_pack = amount - from_monthly
                now = time.time()
                conn.execute(
                    'INSERT INTO ledger (user_id, delta_monthly, delta_pack, kind, idempotency_key, note, created_at) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?)',
                    (user_id, -from_monthly, -from_pack, 'spend', key, note, now),
                )
                conn.execute(
                    'UPDATE wallets SET monthly = monthly - ?, pack = pack - ?, updated_at = ? WHERE user_id = ?',
                    (from_monthly, from_pack, now, user_id),
                )
                conn.execute('COMMIT')
                return {'total': total - amount, 'monthly': monthly - from_monthly, 'pack': pack - from_pack}
            except InsufficientCredits:
                raise
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                return self.balance(user_id)
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def refund(self, user_id, job_id, note='Automatic refund (GPU job failed)'):
        """Idempotently refund the exact monthly/pack split deducted for `job_id`."""
        spend_key = f'deduct:{job_id}'
        refund_key = f'refund:{job_id}'
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                orig = conn.execute(
                    'SELECT delta_monthly, delta_pack FROM ledger WHERE idempotency_key = ? AND user_id = ?',
                    (spend_key, user_id),
                ).fetchone()
                if not orig:
                    conn.execute('COMMIT')
                    return False
                rm = -int(orig['delta_monthly'])
                rp = -int(orig['delta_pack'])
                now = time.time()
                conn.execute(
                    'INSERT INTO ledger (user_id, delta_monthly, delta_pack, kind, idempotency_key, note, created_at) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?)',
                    (user_id, rm, rp, 'refund', refund_key, note, now),
                )
                conn.execute(
                    'UPDATE wallets SET monthly = monthly + ?, pack = pack + ?, updated_at = ? WHERE user_id = ?',
                    (rm, rp, now, user_id),
                )
                conn.execute('COMMIT')
                return True
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                return False
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    # --- Built-in SQLite Accounts (for paid Music Studio & Stripe; no Supabase required) ---

    @staticmethod
    def _hash_pw(password, salt_hex):
        return hashlib.scrypt(
            password.encode('utf-8'), salt=bytes.fromhex(salt_hex), n=16384, r=8, p=1, dklen=32
        ).hex()

    @staticmethod
    def _clean_email(email):
        e = str(email or '').strip().lower()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', e) or len(e) > 254:
            raise ValueError('Please enter a valid email address.')
        return e

    def register_user(self, email, password):
        """Create a new local account, grant Welcome Credits, and return public user dict."""
        e = self._clean_email(email)
        pw = str(password or '')
        if len(pw) < 6:
            raise ValueError('Password must be at least 6 characters.')
        uid = f'usr_{uuid.uuid4().hex[:16]}'
        salt = secrets.token_hex(16)
        pwh = self._hash_pw(pw, salt)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                conn.execute(
                    'INSERT INTO users (id, email, pw_salt, pw_hash, tier, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                    (uid, e, salt, pwh, 'free', now),
                )
                conn.execute('COMMIT')
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                raise ValueError('An account with that email already exists. Try signing in instead.')
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()
        self.ensure_welcome(uid)
        return self.get_user(uid)

    def authenticate_user(self, email, password):
        """Verify email + password and return public user dict, or raise ValueError."""
        e = self._clean_email(email)
        pw = str(password or '')
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute('SELECT * FROM users WHERE email = ?', (e,)).fetchone()
            finally:
                conn.close()
        if not row or not hmac.compare_digest(self._hash_pw(pw, row['pw_salt']), row['pw_hash']):
            raise ValueError('Incorrect email or password.')
        return {
            'id': row['id'],
            'email': row['email'],
            'tier': row['tier'],
            'stripe_customer': row['stripe_customer'],
            'stripe_subscription': row['stripe_subscription'],
        }

    def get_user(self, user_id):
        if not user_id:
            return None
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    'SELECT id, email, tier, stripe_customer, stripe_subscription FROM users WHERE id = ?',
                    (user_id,),
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def set_user_subscription(self, user_id, tier, customer_id=None, sub_id=None, event_ts=0):
        """Apply a Stripe subscription update locally in SQLite (monotonic by event_ts)."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute(
                    'SELECT tier, stripe_customer, stripe_subscription, stripe_event_ts FROM users WHERE id = ?',
                    (user_id,),
                ).fetchone()
                if not row:
                    conn.execute('COMMIT')
                    return None
                last_ts = float(row['stripe_event_ts'] or 0)
                if event_ts and last_ts and float(event_ts) < last_ts:
                    conn.execute('COMMIT')
                    return 'ignored: older than the last change'
                if tier == 'free' and row['stripe_subscription'] not in (None, sub_id):
                    conn.execute('COMMIT')
                    return 'ignored: not the current subscription'
                conn.execute(
                    'UPDATE users SET tier = ?, stripe_customer = ?, stripe_subscription = ?, stripe_event_ts = ? WHERE id = ?',
                    (
                        tier,
                        customer_id or row['stripe_customer'],
                        sub_id or row['stripe_subscription'],
                        float(event_ts or last_ts),
                        user_id,
                    ),
                )
                conn.execute('COMMIT')
                return tier
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()


SESSION_TTL = 30 * 24 * 3600  # 30 days


def sign_session(user_id, secret, now=None):
    """Create a compact HMAC-SHA256 signed session token: `<uid>.<exp>.<sig>`."""
    exp = int((time.time() if now is None else now) + SESSION_TTL)
    msg = f'{user_id}.{exp}'.encode('utf-8')
    sig = hmac.new(secret.encode('utf-8'), b'voxa-sess:' + msg, hashlib.sha256).hexdigest()[:32]
    return f'{user_id}.{exp}.{sig}'


def verify_session(token, secret, now=None):
    """Return user_id if token is valid and unexpired, else None."""
    if not token or not secret:
        return None
    parts = str(token).split('.')
    if len(parts) != 3:
        return None
    uid, exp_s, sig = parts
    if not exp_s.isdigit():
        return None
    if (time.time() if now is None else now) > int(exp_s):
        return None
    msg = f'{uid}.{exp_s}'.encode('utf-8')
    expected = hmac.new(secret.encode('utf-8'), b'voxa-sess:' + msg, hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(expected, sig):
        return None
    return uid

