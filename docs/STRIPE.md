# Direct Stripe Billing (Voxa Audio Lab)

Voxa Audio Lab connects directly to your Stripe account for recurring plans (**Voxa Studio** and **Voxa Producer**) and one-time credit packs (**\$3 Micro Top-Up Pack**).

## 1. Create Products & Prices in Stripe Dashboard

In **Stripe Dashboard → Product catalog → Add product**:

1. **Voxa Studio (Monthly)** — `\$5.00 USD / month` (recurring) → copy `price_...` → `STRIPE_PRICE_STUDIO_MONTHLY`
2. **Voxa Studio (Annual)** — `\$45.00 USD / year` (recurring) → copy `price_...` → `STRIPE_PRICE_STUDIO_ANNUAL`
3. **Voxa Producer (Monthly)** — `\$12.00 USD / month` (recurring) → copy `price_...` → `STRIPE_PRICE_PRODUCER_MONTHLY`
4. **Voxa Micro Credit Pack (120 Credits)** — `\$3.00 USD` (one-time) → copy `price_...` → `STRIPE_PRICE_PACK_MICRO`

## 2. Configure Webhook

In **Developers → Webhooks → Add endpoint**:
- **URL:** `https://voxavocals.com/api/billing/webhook`
- **Events to listen to:**
  - `checkout.session.completed`
  - `invoice.paid`
  - `customer.subscription.created`
  - `customer.subscription.updated`
  - `customer.subscription.deleted`

Copy the endpoint's **Signing secret** (`whsec_...`).

## 3. Enable Stripe Customer Portal

In **Settings → Billing → Customer portal**, activate the portal so paid subscribers can update cards, switch plans, or cancel via **Manage plan**.

## 4. Set Secrets on Fly.io

```bash
fly secrets set -a voxa-zpukmw \
  STRIPE_SECRET_KEY=sk_live_... \
  STRIPE_WEBHOOK_SECRET=whsec_... \
  STRIPE_PRICE_STUDIO_MONTHLY=price_... \
  STRIPE_PRICE_STUDIO_ANNUAL=price_... \
  STRIPE_PRICE_PRODUCER_MONTHLY=price_... \
  STRIPE_PRICE_PACK_MICRO=price_... \
  SUPABASE_SERVICE_ROLE_KEY=... \
  VOXA_PUBLIC_URL=https://voxavocals.com
```

## How Credits & Tiers Sync

- **Verified Sign-in:** New accounts receive **4 one-time Welcome Credits** in `/data/credits.db`.
- **Subscriptions (`invoice.paid`):** Resets the user's monthly credit bucket (`200` Studio monthly, `220` Studio annual, `600` Producer) and updates Supabase `app_metadata.tier` (`paid` for Studio, `producer` for Producer).
- **One-Time Packs (`checkout.session.completed`):** Adds **120 non-expiring credits** to the `pack` bucket (idempotent by `session.id`).
- **Automatic Refund:** Any GPU job failure automatically refunds the exact monthly/pack credit split back to the user.
