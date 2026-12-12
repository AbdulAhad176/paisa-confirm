# Paisa Confirm

Flask and SQLite payment confirmation for Pakistani shops, with bill-specific receipts, voice alerts, a JazzCash sandbox adapter, and Safepay checkout.

## Run locally

Open the terminal in this folder. Install Python 3.12 and Git, then run:

    python -m pip install -r requirements.txt
    python -m unittest -v
    python app.py

Open http://127.0.0.1:5000 for the working counter or /preview for the interactive client demo. To test two screens, create two Rs 350 bills, open the second receipt in another window, enable voice in both windows and simulate that bill once.

## JazzCash mobile wallet sandbox
Use a fresh database/volume for this gateway. Register a JazzCash sandbox merchant and enable the mobile wallet API. In .env for Docker Compose, set PAISA_GATEWAY=jazzcash, PAISA_MODE=sandbox, SHOP_PASSWORD, PUBLIC_ORIGIN (your HTTPS origin), and the JazzCash merchant ID, password and integrity salt from the portal. When running without Compose, set the same values as process environment variables. Use provider-issued test wallet and test CNIC suffix only. The adapter sends requests exclusively to the JazzCash sandbox.

Launch the merchant app following the hosting instructions below. On the customer receipt, enable voice and submit one sandbox payment. The app accepts a signed successful response matching merchant, currency, amount and transaction reference. A timeout, unsigned response or mismatch leaves the bill waiting. An uncertain transaction stays locked against resubmission. Reconcile it manually in the sandbox portal using the tracker in the database. The implementation has been exercised with mocked gateway responses. Provider acceptance and real-money settlement have not been tested. No automatic JazzCash status inquiry or production JazzCash route is included.

## Shop workflow

Run one deployment per shop. Cashiers use the private register at /. Customers open individual receipt links without a cashier password. Prospective shops can request a pilot at /shop. The owner can view requests in the register. The form stores requests locally and sends no email.

## Start a demo
Install Python 3.12 and Git. In the extracted directory run:

    python -m venv .venv
    # Windows: .venv\Scripts\activate
    # Linux/macOS: source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m unittest -v
    python app.py

Open http://127.0.0.1:5000. Create two Rs 350 bills, open the newest bill's View bill link and leave it open. Simulate payment for that reference and replay it. Only that customer receipt and register entry should change to Paid. A second browser can follow the sales form at /shop. Demo simulation is for practice only.

## Deploy a merchant sandbox
1. Get a Safepay sandbox merchant account. Choose a public HTTPS domain for this shop.
2. Copy .env.example to .env. Set PAISA_MODE=sandbox, PUBLIC_ORIGIN to the exact HTTPS origin, SHOP_PASSWORD to a unique password of 16 or more characters, and fill the three Safepay variables. Register https://YOUR-DOMAIN/webhooks/safepay for payment.succeeded in your Safepay sandbox dashboard and use its webhook shared secret. Enter secrets only on your server or in your host's secrets manager.
3. Install Docker with Compose. Run docker compose up --build -d. Configure an HTTPS reverse proxy for the domain to 127.0.0.1:8000. Basic authentication requires HTTPS. The shopkeeper username is shop. The named volume holds bills, provider trackers and pilot requests; back up the volume. For another deployment use a distinct Compose project name, port and volume.
4. Visit /health, then /. Create two equal bills. Open the intended receipt and choose Pay with Safepay. Use the provider's sandbox payment details. Check the signed delivery in its dashboard, confirm the correct register entry, replay the event and refresh the customer receipt. Also cancel another checkout and confirm it stays Waiting. If delivery fails, fix the endpoint or secret and replay from the provider dashboard. The customer redirect alone cannot settle a bill.
5. For live onboarding, run a separate production deployment with a clean volume, approved production keys, production webhook and production origin. Retain the sandbox separately. Verify the first authorized sale against your provider dashboard before relying on the register. Refunds, disputes and settlement accounting remain in the provider dashboard.

Alternative host: use a persistent disk, set the same environment variables and PAISA_DATABASE to a path on that disk, and start gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 'app:create_app()'. Each shop needs its own instance and database. For local prototype data from the first ZIP, set PAISA_DATABASE to the existing SQLite path in demo mode.

## Presenting the pilot
Offer a single-counter pilot with a private register, customer bill links, hosted checkout and onboarding. Demonstrate the two identical bills and one confirmed payment. Agree price, support and hosting terms directly with the shop. The signup form records interest; it creates no subscription and charges no money.

## Verification
Automated tests cover field validation, matching, duplicate events, cashier access, public receipts, signed Safepay webhook processing, pilot requests and persistence. Checkout session and token creation are mocked in the merchant tests. Live merchant onboarding requires the separate provider sandbox test above.
