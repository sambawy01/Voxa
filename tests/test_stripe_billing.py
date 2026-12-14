"""Tests for Direct Stripe Billing and SQLite CreditLedger (Voxa Audio Lab)."""
import hashlib
import hmac
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import billing
import credits_store
import server
from test_server import Keys, ServerTestCase, URL

STRIPE_SECRET = 'whsec_test_voxa_audio_lab_secret'


def sign_stripe(payload, secret=STRIPE_SECRET, ts=None):
    ts = str(int(time.time()) if ts is None else ts)
    sig = hmac.new(secret.encode(), ts.encode() + b'.' + payload, hashlib.sha256).hexdigest()
    return f't={ts},v1={sig}'


class FakeStripeAndSupabase:
    """In-memory mock for Stripe REST API and Supabase Admin API."""

    def __init__(self):
        self.users = {'alice': {'id': 'alice', 'app_metadata': {'role': 'creator'}}}
        self.checkout_calls = []
        self.portal_calls = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, data):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path.startswith('/auth/v1/admin/users/'):
                    uid = self.path.rsplit('/', 1)[-1]
                    return self._send(200, outer.users[uid])
                self._send(404, {})

            def do_PUT(self):
                if self.path.startswith('/auth/v1/admin/users/'):
                    uid = self.path.rsplit('/', 1)[-1]
                    body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                    outer.users[uid]['app_metadata'] = body['app_metadata']
                    return self._send(200, outer.users[uid])
                self._send(404, {})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode()
                if self.path == '/v1/checkout/sessions':
                    outer.checkout_calls.append(raw)
                    return self._send(200, {'id': 'cs_test_123', 'url': 'https://checkout.stripe.com/c/pay/cs_test_123'})
                if self.path == '/v1/billing_portal/sessions':
                    outer.portal_calls.append(raw)
                    return self._send(200, {'url': 'https://billing.stripe.com/p/session/test_123'})
                self._send(404, {})

        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = f'http://127.0.0.1:{self.srv.server_address[1]}'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class CreditLedgerUnitTest(unittest.TestCase):
    def test_welcome_deduct_refund_and_idempotent_grants(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = credits_store.CreditLedger(os.path.join(td, 'credits.db'))
            self.assertTrue(ledger.ensure_welcome('u1'))
            self.assertFalse(ledger.ensure_welcome('u1'))  # one-time only
            self.assertEqual(ledger.balance('u1')['total'], 4)

            # Monthly credits reset, pack preserved
            self.assertTrue(ledger.reset_monthly('u1', 200, 'inv_1'))
            self.assertFalse(ledger.reset_monthly('u1', 200, 'inv_1'))  # idempotent
            self.assertEqual(ledger.balance('u1')['total'], 204)

            # Pack grant idempotent
            self.assertTrue(ledger.grant_pack('u1', 120, 'cs_1'))
            self.assertFalse(ledger.grant_pack('u1', 120, 'cs_1'))
            self.assertEqual(ledger.balance('u1'), {'total': 324, 'monthly': 200, 'pack': 124, 'welcome_claimed': True})

            # Deduct consumes monthly first, then pack
            bal = ledger.deduct('u1', 205, 'job_a')
            self.assertEqual(bal, {'total': 119, 'monthly': 0, 'pack': 119})

            # Refund restores exact monthly/pack split idempotently
            self.assertTrue(ledger.refund('u1', 'job_a'))
            self.assertFalse(ledger.refund('u1', 'job_a'))
            self.assertEqual(ledger.balance('u1')['monthly'], 200)
            self.assertEqual(ledger.balance('u1')['pack'], 124)

            # Insufficient credits raises
            with self.assertRaises(credits_store.InsufficientCredits):
                ledger.deduct('u1', 999, 'job_too_big')


class StripeBillingHTTPTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeStripeAndSupabase()
        self.td = tempfile.TemporaryDirectory()
        self.saved_credits = server._credits
        server._credits = credits_store.CreditLedger(os.path.join(self.td.name, 'credits.db'))
        names = (
            'STRIPE_SECRET_KEY', 'STRIPE_WEBHOOK_SECRET',
            'STRIPE_PRICE_STUDIO_MONTHLY', 'STRIPE_PRICE_STUDIO_ANNUAL',
            'STRIPE_PRICE_PRODUCER_MONTHLY', 'STRIPE_PRICE_PACK_MICRO',
            'SUPABASE_SERVICE_ROLE_KEY',
        )
        self.saved = {k: getattr(billing, k) for k in names}
        self.saved_base = os.environ.get('STRIPE_API_BASE')
        os.environ['STRIPE_API_BASE'] = self.fake.url
        billing.STRIPE_SECRET_KEY = 'sk_test_123'
        billing.STRIPE_WEBHOOK_SECRET = STRIPE_SECRET
        billing.STRIPE_PRICE_STUDIO_MONTHLY = 'price_studio_m'
        billing.STRIPE_PRICE_STUDIO_ANNUAL = 'price_studio_y'
        billing.STRIPE_PRICE_PRODUCER_MONTHLY = 'price_producer_m'
        billing.STRIPE_PRICE_PACK_MICRO = 'price_pack_3'
        billing.SUPABASE_SERVICE_ROLE_KEY = 'svc_key'
        self.old = (server.SUPABASE_URL, server._auth)
        server.SUPABASE_URL = self.fake.url
        self.keys = Keys()
        server._auth = server.TokenVerifier(URL, fetch_jwks=lambda: self.keys.jwks)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(billing, k, v)
        if self.saved_base is None:
            os.environ.pop('STRIPE_API_BASE', None)
        else:
            os.environ['STRIPE_API_BASE'] = self.saved_base
        server.SUPABASE_URL, server._auth = self.old
        server._credits = self.saved_credits
        self.td.cleanup()
        self.fake.close()
        super().tearDown()

    def _req(self, method, path, body=None, headers=None):
        raw = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
        hdrs = {'Content-Type': 'application/json', **(headers or {})}
        req = urllib.request.Request(f'{self.base}{path}', data=raw, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def test_stripe_checkout_pack_and_subscription_webhooks(self):
        tok = self.keys.token(sub='alice', email='alice@example.com', app_metadata={'tier': 'free'})

        # 1. Config advertises Stripe
        code, cfg = self._req('GET', '/api/config')
        self.assertEqual(code, 200)
        self.assertEqual(cfg['billing']['provider'], 'stripe')
        self.assertIn('pack_micro', cfg['billing']['plans'])

        # 2. Checkout creates Stripe session URL for $3 micro pack
        code, resp = self._req('POST', '/api/billing/checkout', {'plan': 'pack_micro'}, {'Authorization': f'Bearer {tok}'})
        self.assertEqual(code, 200)
        self.assertEqual(resp['checkout']['provider'], 'stripe')
        self.assertIn('checkout.stripe.com', resp['checkout']['url'])
        self.assertIn('mode=payment', self.fake.checkout_calls[-1])

        # 3. Webhook for $3 micro pack grants 120 non-expiring credits idempotently
        sig_tag = billing.sign_user('alice', STRIPE_SECRET)
        pack_evt = json.dumps({
            'id': 'evt_pack_1', 'type': 'checkout.session.completed', 'created': int(time.time()),
            'data': {'object': {
                'id': 'cs_pack_1', 'mode': 'payment', 'payment_status': 'paid',
                'metadata': {'user_id': 'alice', 'user_sig': sig_tag, 'plan_key': 'pack_micro'},
            }},
        }).encode()
        code, res = self._req('POST', '/api/billing/webhook', pack_evt, {'Stripe-Signature': sign_stripe(pack_evt)})
        self.assertEqual(code, 200)
        self.assertEqual(res['result'], 'pack:120')
        self.assertEqual(server._credits.balance('alice')['pack'], 120)

        # Duplicate delivery does not double-credit
        code, res = self._req('POST', '/api/billing/webhook', pack_evt, {'Stripe-Signature': sign_stripe(pack_evt)})
        self.assertEqual(code, 200)
        self.assertEqual(server._credits.balance('alice')['pack'], 120)

        # 4. Invoice paid for Producer monthly upgrades tier & grants 600 monthly credits
        inv_evt = json.dumps({
            'id': 'evt_inv_1', 'type': 'invoice.paid', 'created': int(time.time()),
            'data': {'object': {
                'id': 'in_prod_1', 'customer': 'cus_alice', 'subscription': 'sub_prod_1',
                'subscription_details': {'metadata': {'user_id': 'alice', 'user_sig': sig_tag, 'plan_key': 'producer_monthly'}},
            }},
        }).encode()
        code, res = self._req('POST', '/api/billing/webhook', inv_evt, {'Stripe-Signature': sign_stripe(inv_evt)})
        self.assertEqual(code, 200)
        self.assertEqual(self.fake.users['alice']['app_metadata']['tier'], 'producer')
        self.assertEqual(server._credits.balance('alice')['monthly'], 600)
        self.assertEqual(server._credits.balance('alice')['total'], 720)

        # 5. Forged Stripe signature rejected
        code, _ = self._req('POST', '/api/billing/webhook', inv_evt, {'Stripe-Signature': 't=123,v1=deadbeef'})
        self.assertEqual(code, 400)

    def test_local_sqlite_auth_and_stripe_without_supabase(self):
        # Turn off Supabase completely — Stripe + local SQLite accounts must still work end-to-end
        server.SUPABASE_URL = ''
        server._auth = None
        billing.SUPABASE_SERVICE_ROLE_KEY = ''

        # Register local account (no Supabase!) -> grants 4 Welcome Credits + HttpOnly session cookie
        req = urllib.request.Request(
            f'{self.base}/api/auth/register',
            data=json.dumps({'email': 'creator@example.com', 'password': 'secret123'}).encode(),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.status, 200)
            cookie = r.headers.get('Set-Cookie').split(';', 1)[0]
            reg = json.load(r)
        self.assertTrue(reg['signed_in'])
        self.assertEqual(reg['credits']['total'], 4)
        uid = reg['user']

        # Checkout works with local session cookie
        code, co = self._req('POST', '/api/billing/checkout', {'plan': 'studio_monthly'}, {'Cookie': cookie})
        self.assertEqual(code, 200)
        self.assertIn('checkout.stripe.com', co['checkout']['url'])

        # Stripe invoice.paid webhook updates SQLite user tier + monthly credits directly
        sig_tag = billing.sign_user(uid, STRIPE_SECRET)
        evt = json.dumps({
            'id': 'evt_local_1', 'type': 'invoice.paid', 'created': int(time.time()),
            'data': {'object': {
                'id': 'in_local_1', 'customer': 'cus_local', 'subscription': 'sub_local',
                'subscription_details': {'metadata': {'user_id': uid, 'user_sig': sig_tag, 'plan_key': 'studio_monthly'}},
            }},
        }).encode()
        code, res = self._req('POST', '/api/billing/webhook', evt, {'Stripe-Signature': sign_stripe(evt)})
        self.assertEqual(code, 200)
        self.assertEqual(res['result'], 'paid:paid')
        code, me = self._req('GET', '/api/auth/me', headers={'Cookie': cookie})
        self.assertEqual(code, 200)
        self.assertEqual(me['tier'], 'paid')
        self.assertTrue(me['has_portal'])
        self.assertEqual(me['credits']['total'], 204)


if __name__ == '__main__':
    unittest.main()
