"""Voxa Audio Lab payments: Direct Stripe Billing (primary) + legacy Paddle fallback.

Direct Stripe configuration (all on the server; see docs/STRIPE.md):
    STRIPE_SECRET_KEY              sk_live_... or sk_test_...
    STRIPE_WEBHOOK_SECRET          whsec_... from Stripe Webhooks
    STRIPE_PRICE_STUDIO_MONTHLY    price_... ($5/mo  -> 200 credits/mo, Studio tier)
    STRIPE_PRICE_STUDIO_ANNUAL     price_... ($45/yr -> 220 credits/mo, Studio tier)
    STRIPE_PRICE_PRODUCER_MONTHLY  price_... ($12/mo -> 600 credits/mo, Producer tier)
    STRIPE_PRICE_PACK_MICRO        price_... ($3 one-time -> 120 non-expiring credits)
    SUPABASE_SERVICE_ROLE_KEY      lets the webhook set an account's tier in app_metadata

Legacy Paddle configuration (kept for backward compatibility when Stripe is not configured):
    PADDLE_API_KEY, PADDLE_CLIENT_TOKEN, PADDLE_PRICE_ID, PADDLE_WEBHOOK_SECRET

Tiers live in Supabase app_metadata ("tier": "free" | "paid" | "studio" | "producer"),
which is inside every signed JWT and cannot be edited by users. Credit balances live in
credits_store.CreditLedger (/data/credits.db), updated idempotently by Stripe webhooks.
"""
import datetime
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from credits_store import PLAN_CREDITS

log = logging.getLogger('voxa.billing')

# --- Direct Stripe configuration ------------------------------------------------------------
STRIPE_SECRET_KEY = os.environ.get('STRIPE_SECRET_KEY', '')
STRIPE_WEBHOOK_SECRET = os.environ.get('STRIPE_WEBHOOK_SECRET', '')
STRIPE_PRICE_STUDIO_MONTHLY = os.environ.get('STRIPE_PRICE_STUDIO_MONTHLY', '')
STRIPE_PRICE_STUDIO_ANNUAL = os.environ.get('STRIPE_PRICE_STUDIO_ANNUAL', '')
STRIPE_PRICE_PRODUCER_MONTHLY = os.environ.get('STRIPE_PRICE_PRODUCER_MONTHLY', '')
STRIPE_PRICE_PACK_MICRO = os.environ.get('STRIPE_PRICE_PACK_MICRO', '')

# --- Legacy Paddle configuration ------------------------------------------------------------
PADDLE_API_KEY = os.environ.get('PADDLE_API_KEY', '')
PADDLE_CLIENT_TOKEN = os.environ.get('PADDLE_CLIENT_TOKEN', '')
PADDLE_PRICE_ID = os.environ.get('PADDLE_PRICE_ID', '')
PADDLE_WEBHOOK_SECRET = os.environ.get('PADDLE_WEBHOOK_SECRET', '')

SUPABASE_SERVICE_ROLE_KEY = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '')
PRICE_LABEL = os.environ.get('VOXA_PRICE_LABEL', '$5 / month')
SIGNATURE_TOLERANCE = 300

PAID_STATUSES = {'active', 'trialing', 'past_due'}
SUBSCRIPTION_EVENTS = {'subscription.created', 'subscription.activated', 'subscription.updated',
                       'subscription.canceled', 'subscription.past_due', 'subscription.paused',
                       'subscription.resumed', 'subscription.trialing'}
STRIPE_SUB_EVENTS = {'customer.subscription.created', 'customer.subscription.updated',
                     'customer.subscription.deleted'}


def stripe_price_map():
    """Map plan keys to configured Stripe price IDs."""
    return {
        'studio_monthly': STRIPE_PRICE_STUDIO_MONTHLY,
        'studio_annual': STRIPE_PRICE_STUDIO_ANNUAL,
        'producer_monthly': STRIPE_PRICE_PRODUCER_MONTHLY,
        'pack_micro': STRIPE_PRICE_PACK_MICRO,
    }


def plan_for_stripe_price(price_id):
    """Reverse-lookup a plan key from a Stripe price_id."""
    if not price_id:
        return None
    for plan_key, pid in stripe_price_map().items():
        if pid and pid == price_id:
            return plan_key
    return None


def tier_for_plan(plan_key):
    """Return Supabase tier name for a subscription plan key."""
    if plan_key == 'producer_monthly':
        return 'producer'
    if plan_key in ('studio_monthly', 'studio_annual'):
        return 'paid'  # 'paid' == Voxa Studio (keeps full compatibility with TTS/podcast checks)
    return 'paid'


def is_paid_tier(tier):
    return tier in ('paid', 'studio', 'producer')


def sandbox():
    if stripe_enabled():
        return STRIPE_SECRET_KEY.startswith('sk_test_')
    return '_sdbx_' in PADDLE_API_KEY


def stripe_api_base():
    return (os.environ.get('STRIPE_API_BASE') or 'https://api.stripe.com').rstrip('/')


def api_base():
    return os.environ.get('PADDLE_API_BASE') or (
        'https://sandbox-api.paddle.com' if sandbox() else 'https://api.paddle.com')


class BillingError(Exception):
    """Something the user should be told, e.g. billing is not set up."""


class BadSignature(Exception):
    pass


def stripe_enabled(supabase_url=None):
    has_price = any(stripe_price_map().values())
    return bool(STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET and has_price)


def paddle_enabled(supabase_url):
    return bool(PADDLE_API_KEY and PADDLE_CLIENT_TOKEN and PADDLE_PRICE_ID and PADDLE_WEBHOOK_SECRET
                and SUPABASE_SERVICE_ROLE_KEY and supabase_url)


def provider(supabase_url):
    if stripe_enabled(supabase_url):
        return 'stripe'
    if paddle_enabled(supabase_url):
        return 'paddle'
    return None


def enabled(supabase_url):
    return provider(supabase_url) is not None


def _signing_secret():
    return STRIPE_WEBHOOK_SECRET or PADDLE_WEBHOOK_SECRET


def sign_user(user_id, secret=None):
    """A tag proving this server put the account id into the checkout."""
    secret = secret if secret is not None else _signing_secret()
    return hmac.new(secret.encode(), b'voxa-user:' + user_id.encode(), hashlib.sha256).hexdigest()[:32]


def checked_user(custom_data, secret=None):
    """The account id from checkout/subscription metadata, if this server signed it."""
    data = custom_data if isinstance(custom_data, dict) else {}
    user, tag = data.get('user_id'), data.get('user_sig')
    if isinstance(user, str) and isinstance(tag, str) and hmac.compare_digest(sign_user(user, secret), tag):
        return user
    return None


# --- Stripe HTTP client (stdlib only) -------------------------------------------------------

def _stripe_post(path, form_fields):
    """POST form-encoded data to Stripe REST API and return JSON."""
    encoded = urllib.parse.urlencode(form_fields).encode('utf-8')
    req = urllib.request.Request(
        f'{stripe_api_base()}{path}',
        method='POST',
        data=encoded,
        headers={
            'Authorization': f'Bearer {STRIPE_SECRET_KEY}',
            'Content-Type': 'application/x-www-form-urlencoded',
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        log.error('Stripe POST %s failed: %s %s', path, e.code, e.read()[:500])
        raise BillingError('The payment service is not available right now. Please try again.')
    except (urllib.error.URLError, TimeoutError) as e:
        log.error('Stripe POST %s failed: %s', path, e)
        raise BillingError('The payment service is not available right now. Please try again.')


def stripe_checkout(who, return_to, plan_key='studio_monthly'):
    """Create a Stripe Hosted Checkout Session for a subscription or $3 micro credit pack."""
    prices = stripe_price_map()
    price_id = prices.get(plan_key)
    if not price_id:
        raise BillingError(f'Plan {plan_key!r} is not configured yet.')
    is_pack = (plan_key == 'pack_micro')
    mode = 'payment' if is_pack else 'subscription'
    sig = sign_user(who.user, STRIPE_WEBHOOK_SECRET)
    fields = [
        ('mode', mode),
        ('line_items[0][price]', price_id),
        ('line_items[0][quantity]', '1'),
        ('success_url', f'{return_to}?upgraded=1&plan={urllib.parse.quote(plan_key)}'),
        ('cancel_url', f'{return_to}?canceled=1'),
        ('client_reference_id', who.user),
        ('metadata[user_id]', who.user),
        ('metadata[user_sig]', sig),
        ('metadata[plan_key]', plan_key),
    ]
    if not is_pack:
        fields.extend([
            ('subscription_data[metadata][user_id]', who.user),
            ('subscription_data[metadata][user_sig]', sig),
            ('subscription_data[metadata][plan_key]', plan_key),
        ])
    if getattr(who, 'stripe_customer', None):
        fields.append(('customer', who.stripe_customer))
    elif getattr(who, 'email', None):
        fields.append(('customer_email', who.email))

    session = _stripe_post('/v1/checkout/sessions', fields)
    url = session.get('url')
    if not url:
        raise BillingError('Stripe did not return a checkout URL.')
    return {'provider': 'stripe', 'url': url, 'session_id': session.get('id', ''), 'plan': plan_key}


def stripe_portal_url(who, return_to):
    """Create a Stripe Billing Portal session for managing cards/subscriptions."""
    customer = getattr(who, 'stripe_customer', None) or getattr(who, 'customer', None)
    if not customer:
        raise BillingError('There is no subscription on this account yet.')
    reply = _stripe_post('/v1/billing_portal/sessions', [
        ('customer', customer),
        ('return_url', return_to),
    ])
    url = reply.get('url')
    if not url:
        raise BillingError('The payment service is not available right now. Please try again.')
    return url


def verify_stripe(payload, header, secret=None, now=None):
    """Verify a Stripe-Signature header (t=...,v1=...) against the raw body. Returns event dict."""
    secret = secret if secret is not None else STRIPE_WEBHOOK_SECRET
    now = time.time() if now is None else now
    items = [part.strip().split('=', 1) for part in (header or '').split(',') if '=' in part]
    timestamps = [v for k, v in items if k == 't']
    signatures = [v for k, v in items if k == 'v1']
    if not secret or len(timestamps) != 1 or not signatures or not timestamps[0].isdigit():
        raise BadSignature('missing or malformed Stripe signature')
    if abs(now - int(timestamps[0])) > SIGNATURE_TOLERANCE:
        raise BadSignature('Stripe signature too old')
    signed = timestamps[0].encode('utf-8') + b'.' + payload
    expected = hmac.new(secret.encode('utf-8'), signed, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise BadSignature('Stripe signature does not match')
    return json.loads(payload)


def _apply_stripe_tier(supabase_url, user_id, tier, customer_id, sub_id, event_ts, credit_ledger=None):
    """Update local SQLite account (and Supabase app_metadata if configured) with Stripe tier & ids."""
    local_res = None
    if credit_ledger is not None:
        local_res = credit_ledger.set_user_subscription(user_id, tier, customer_id, sub_id, event_ts)
    if supabase_url and SUPABASE_SERVICE_ROLE_KEY:
        user = _supabase(supabase_url, 'GET', f'/admin/users/{urllib.parse.quote(user_id)}')
        meta = dict(user.get('app_metadata') or {})
        last_ts = float(meta.get('stripe_event_ts') or 0)
        if event_ts and last_ts and event_ts < last_ts:
            return 'ignored: older than the last change'
        if tier == 'free' and meta.get('stripe_subscription') not in (None, sub_id):
            return 'ignored: not the current subscription'
        meta['tier'] = tier
        if customer_id:
            meta['stripe_customer'] = customer_id
            meta['paddle_customer'] = meta.get('paddle_customer') or customer_id
        if sub_id:
            meta['stripe_subscription'] = sub_id
        if event_ts:
            meta['stripe_event_ts'] = event_ts
        _supabase(supabase_url, 'PUT', f'/admin/users/{urllib.parse.quote(user_id)}', {'app_metadata': meta})
    log.info('Stripe account %s is now %s', user_id, tier)
    return local_res if local_res is not None else tier


def handle_stripe_event(event, supabase_url, credit_ledger=None):
    """Apply a verified Stripe webhook event (subscriptions + one-time credit packs)."""
    etype = event.get('type', '')
    obj = (event.get('data') or {}).get('object') or {}
    event_ts = float(event.get('created') or 0)

    # 1. One-time $3 Micro Credit Pack purchase
    if etype == 'checkout.session.completed':
        meta = obj.get('metadata') or {}
        user = checked_user(meta, STRIPE_WEBHOOK_SECRET)
        if not user:
            return 'ignored: no signed account id'
        if obj.get('mode') == 'payment' and obj.get('payment_status') == 'paid':
            plan_key = meta.get('plan_key') or 'pack_micro'
            amount = PLAN_CREDITS.get(plan_key, 120)
            if credit_ledger is not None:
                granted = credit_ledger.grant_pack(
                    user, amount, f'stripe_session:{obj.get("id")}',
                    note=f'Stripe credit pack ({plan_key})',
                )
                return f'pack:{amount}' if granted else 'ignored: duplicate pack'
            return f'pack:{amount}'
        return 'ignored: subscription handled by invoice/sub events'

    # 2. Recurring subscription payment (activation & monthly/annual renewal)
    if etype == 'invoice.paid':
        sub_details = (obj.get('subscription_details') or {}).get('metadata') or {}
        parent_meta = ((obj.get('parent') or {}).get('subscription_details') or {}).get('metadata') or {}
        meta = sub_details or parent_meta or (obj.get('metadata') or {})
        user = checked_user(meta, STRIPE_WEBHOOK_SECRET)
        if not user:
            return 'ignored: no signed account id'
        plan_key = meta.get('plan_key')
        if not plan_key:
            lines = (obj.get('lines') or {}).get('data') or []
            price_id = ((lines[0].get('price') or {}).get('id')) if lines else None
            plan_key = plan_for_stripe_price(price_id) or 'studio_monthly'
        tier = tier_for_plan(plan_key)
        _apply_stripe_tier(supabase_url, user, tier, obj.get('customer'), obj.get('subscription'),
                           event_ts, credit_ledger=credit_ledger)
        if credit_ledger is not None:
            amount = PLAN_CREDITS.get(plan_key, 200)
            credit_ledger.reset_monthly(
                user, amount, f'stripe_invoice:{obj.get("id")}',
                note=f'Stripe {plan_key} credits',
            )
        return f'paid:{tier}'

    # 3. Subscription lifecycle changes (active / past_due / canceled / deleted)
    if etype in STRIPE_SUB_EVENTS:
        meta = obj.get('metadata') or {}
        user = checked_user(meta, STRIPE_WEBHOOK_SECRET)
        if not user:
            return 'ignored: no signed account id'
        plan_key = meta.get('plan_key')
        if not plan_key:
            items = ((obj.get('items') or {}).get('data') or [])
            price_id = ((items[0].get('price') or {}).get('id')) if items else None
            plan_key = plan_for_stripe_price(price_id) or 'studio_monthly'
        active = (etype != 'customer.subscription.deleted') and (obj.get('status') in PAID_STATUSES)
        tier = tier_for_plan(plan_key) if active else 'free'
        return _apply_stripe_tier(supabase_url, user, tier, obj.get('customer'), obj.get('id'),
                                  event_ts, credit_ledger=credit_ledger)

    return 'ignored'


# --- Legacy Paddle client (kept intact for backward compatibility) --------------------------

def _paddle(method, path, body=None):
    """Call the Paddle API; returns the JSON object."""
    req = urllib.request.Request(f'{api_base()}{path}', method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': f'Bearer {PADDLE_API_KEY}',
                                          'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        log.error('Paddle %s %s failed: %s %s', method, path, e.code, e.read()[:500])
        raise BillingError('The payment service is not available right now. Please try again.')
    except (urllib.error.URLError, TimeoutError) as e:
        log.error('Paddle %s %s failed: %s', method, path, e)
        raise BillingError('The payment service is not available right now. Please try again.')


def checkout(who, return_to, plan_key='studio_monthly'):
    """Open checkout on the active provider (Stripe preferred, Paddle fallback)."""
    if STRIPE_SECRET_KEY and any(stripe_price_map().values()):
        return stripe_checkout(who, return_to, plan_key=plan_key)
    customer = {'id': who.customer} if who.customer else ({'email': who.email} if who.email else {})
    return {'environment': 'sandbox' if sandbox() else 'production', 'token': PADDLE_CLIENT_TOKEN,
            'price_id': PADDLE_PRICE_ID, 'customer': customer,
            'custom_data': {'user_id': who.user, 'user_sig': sign_user(who.user, PADDLE_WEBHOOK_SECRET)},
            'success_url': f'{return_to}?upgraded=1'}


def portal_url(who, return_to='/'):
    """Customer portal, where a subscriber changes card or cancels."""
    if STRIPE_SECRET_KEY and (getattr(who, 'stripe_customer', None) or not PADDLE_API_KEY):
        return stripe_portal_url(who, return_to)
    if not who.customer:
        raise BillingError('There is no subscription on this account yet.')
    body = {'subscription_ids': [who.subscription]} if who.subscription else {}
    reply = _paddle('POST', f'/customers/{urllib.parse.quote(who.customer)}/portal-sessions', body)
    try:
        return reply['data']['urls']['general']['overview']
    except (KeyError, TypeError):
        raise BillingError('The payment service is not available right now. Please try again.')


def verify(payload, header, secret=None, now=None):
    """Check a Paddle-Signature header (ts=...;h1=...) against the raw body. Returns the event."""
    secret = secret if secret is not None else PADDLE_WEBHOOK_SECRET
    now = time.time() if now is None else now
    items = [part.split('=', 1) for part in (header or '').split(';') if '=' in part]
    timestamps = [v for k, v in items if k == 'ts']
    signatures = [v for k, v in items if k == 'h1']
    if not secret or len(timestamps) != 1 or not signatures or not timestamps[0].isdigit():
        raise BadSignature('missing or malformed signature')
    if abs(now - int(timestamps[0])) > SIGNATURE_TOLERANCE:
        raise BadSignature('signature too old')
    expected = hmac.new(secret.encode(), timestamps[0].encode() + b':' + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise BadSignature('signature does not match')
    return json.loads(payload)


def _supabase(supabase_url, method, path, body=None):
    req = urllib.request.Request(f'{supabase_url}/auth/v1{path}', method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'apikey': SUPABASE_SERVICE_ROLE_KEY,
                                          'Authorization': f'Bearer {SUPABASE_SERVICE_ROLE_KEY}',
                                          'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _when(stamp):
    """An RFC 3339 time from Paddle as a datetime, or None."""
    try:
        return datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except (AttributeError, ValueError):
        return None


def apply_subscription(supabase_url, user_id, sub, occurred_at):
    """Set the account's tier from a Paddle subscription, keeping other app_metadata keys."""
    user = _supabase(supabase_url, 'GET', f'/admin/users/{urllib.parse.quote(user_id)}')
    meta = dict(user.get('app_metadata') or {})
    if _when(occurred_at) and _when(meta.get('paddle_event_at')) and _when(occurred_at) < _when(meta['paddle_event_at']):
        return 'ignored: older than the last change'
    paid = sub.get('status') in PAID_STATUSES
    if not paid and meta.get('paddle_subscription') not in (None, sub.get('id')):
        return 'ignored: not the current subscription'
    meta['tier'] = 'paid' if paid else 'free'
    meta['paddle_customer'] = sub.get('customer_id') or meta.get('paddle_customer')
    meta['paddle_subscription'] = sub.get('id')
    if occurred_at:
        meta['paddle_event_at'] = occurred_at
    _supabase(supabase_url, 'PUT', f'/admin/users/{urllib.parse.quote(user_id)}', {'app_metadata': meta})
    log.info('account %s is now %s (%s)', user_id, meta['tier'], sub.get('status'))
    return meta['tier']


def handle_event(event, supabase_url):
    """Apply a verified Paddle event. Returns what it did, for the log and the tests."""
    if event.get('event_type') not in SUBSCRIPTION_EVENTS:
        return 'ignored'
    sub = event.get('data') or {}
    user = checked_user(sub.get('custom_data'), PADDLE_WEBHOOK_SECRET)
    if not user:
        log.warning('Paddle %s for %s has no signed account id', event.get('event_type'), sub.get('id'))
        return 'ignored: no signed account id'
    return apply_subscription(supabase_url, user, sub, event.get('occurred_at'))
