# Laptop Price Tracker

Checks Indian shops every 45 minutes for laptops that match exact specs, and emails you when one drops into budget. It runs free on GitHub Actions.

**Current rules:** RTX 5050 or above, 16 GB+ RAM, 1 TB+ SSD, new only. Budget: ₹1,40,000 for an RTX 5050, ₹1,50,000 for an RTX 5060 or above.
**CPU:** Intel Core 14th gen+, Core Ultra 7 255H/HX+, Ryzen 7 260+, Ryzen AI 7 350+, or Ryzen 7/9 HX (8000 series+). Ryzen 7 170 and 250 are rejected.

Shops: Croma, Reliance Digital, Vijay Sales, Flipkart, Amazon, the HP and ASUS online stores, and Lenovo India's "Build Your PC" pages for Legion laptops (Intel and AMD).

## How it works

```
config.yaml -> robots.txt check -> open page in Chromium -> check it is the right laptop
            -> read the selling price -> compare with last alert -> alert -> save history
```

- **New models:** scans allowed category pages for laptops that fit the rules, then confirms price and stock on the laptop's own page before alerting.
- **Spec filter** (`tracker/specs.py`): reads CPU, GPU, RAM and SSD from messy shop titles.
- **Price reader** (`tracker/prices.py`): picks the selling price and ignores MRP, EMI, savings and card-offer prices.
- **Page reader** (`tracker/pages.py`): waits for prices loaded by JavaScript, notices redirects, wrong models and stock-outs, and configures the Lenovo page without touching the cart.
- **Alerts** (`tracker/alerts.py`): one email per real change, not one every 45 minutes.
- **Failure warning:** emails you if a shop cannot be read for about a day, so silence never hides a broken check.

| Email | When |
|---|---|
| **BUY ALERT** | ₹1,50,000 or less (RTX 5050: ₹1,40,000 or less) |
| **Close to budget** | Up to ₹1,60,000 (RTX 5050: up to ₹1,45,000). A card, exchange or student offer may cover the gap |
| **Not being checked** | A shop failed 32 runs in a row |

Every price change is saved in `data/prices.csv`. The current table is in `data/latest.md`.

## Set up on GitHub

No email password or secrets are needed. When a price drops, the tracker opens an issue in your repository that mentions you, and GitHub emails you about it.

1. Create a new **public** repository on GitHub (public repositories get free Actions minutes).
2. On the new repository's page, click **uploading an existing file**. Drag in everything from **inside** the unzipped folder, including the `.github` folder, and commit.
3. Check that `.github/workflows/track.yml` is there. Without it nothing runs.
4. Open **Actions > Check prices > Run workflow**, tick **Only send a test alert**, and run it. You should get an email from GitHub.
5. Run it again without the tick. Open the log to see each shop's result. After that it runs by itself.

**To get the emails at a different address:** add and verify it in GitHub under **Settings > Emails**, then pick it in **Settings > Notifications** as the default notifications email.

**No email?** In **Settings > Notifications**, make sure Email is on for "Participating, @mentions and custom", and check your spam folder.

Issues and price history in a public repository can be seen by anyone. They contain only laptop prices and your GitHub username.

## Monthly price report

At the start of each month you get an email with a graph of last month's prices, one point per day. It shows the six cheapest laptops on your full budget and the two cheapest backups. The graphs are kept in `data/reports`, and the daily prices are in `data/daily.csv`.

To get this month's graph so far, run **Check prices** with "Also email this month's price graph so far" ticked. To draw one yourself: `python -m tracker.report --month 2026-12`

## Run on your own computer

```
pip install -r requirements.txt
playwright install chromium
python -m tracker --dry-run          # check prices, send nothing
python -m tracker --dry-run --only Croma --show
```

To send alerts from your computer, use your own Gmail: create an app password at https://myaccount.google.com/apppasswords, copy `.env.example` to `.env` and fill it in.

## Change what it tracks

Edit `config.yaml`. For a new product, paste its link, its exact model number and a title with CPU, GPU, RAM and SSD. The tracker refuses to start if a product breaks your own rules.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest -q
```

The page tests run the real browser code on small copies of shop pages, so they need no internet.

## Limits

- **Some shops may block GitHub's servers.** The tracker does not bypass CAPTCHAs or blocks. The log shows `blocked`, and you get a warning email. Running it on a home connection may work better.
- It follows each site's `robots.txt`. Shops do not allow bots on search pages, so it uses product and category pages.
- It does not check delivery to your pincode, so confirm that before getting excited.
- It is not instant. It checks every 45 minutes, and GitHub can start runs late.
- Bank, exchange and student discounts are not included in the price.
- On marketplaces such as Flipkart and Amazon, check the seller before paying.
- Shops change their pages. If one starts failing, its reader may need an update.
- Check each site's terms before increasing how often it runs.
