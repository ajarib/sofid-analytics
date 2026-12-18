# SoFiUSD (SOFID) Institutional Analytics Dashboard

Interactive analytics dashboard and Python volatility/flow pipeline for tracking **SoFiUSD (SOFID)** across Solana, Ethereum, and Polygon—including usage attribution, volatility & flight-to-safety correlation, arbitrage vs. organic volume forensics, and Obchakevich-style bank-wallet counterparty analysis.

## Repository Contents

* `sofid_analytics_dashboard.html` — Self-contained interactive web dashboard (deployed automatically as `index.html`).
* `sofid_volatility_pipeline.py` — Live Python script & Dune SQL template for Deribit BTC DVOL, Kraken Taker CVD, and Ethereum primary mint/burn correlation.
* `.github/workflows/deploy-pages.yml` — Automated GitHub Pages deployment workflow.

---

## Publish Free on GitHub Pages (60-Second Setup)

### Option 1: Browser Upload (No Git CLI Required)

1. Go to [github.com/new](https://github.com/new), name your repo `sofid-analytics`, set visibility to **Public**, and click **Create repository**.
2. Click **uploading an existing file** and drag in:
   * `sofid_analytics_dashboard.html`
   * `sofid_volatility_pipeline.py`
   * `README.md`
3. Click **Add file → Create new file**, type `.github/workflows/deploy-pages.yml` as the filename, paste the workflow YAML, and click **Commit changes**.
4. Go to **Settings → Pages → Build and deployment → Source** and select **GitHub Actions**.
5. Wait \~60 seconds, then open your live shareable link: `https://<your-github-username>.github.io/sofid-analytics/`

### Option 2: Terminal / Git CLI

Place all files in a local folder (keeping `.github/workflows/deploy-pages.yml` in that subfolder) and run:

```bash
git init
git add .
git commit -m "Initial deploy: SoFiUSD (SOFID) Analytics Dashboard"
git branch -M main
git remote add origin https://github.com/<your-github-username>/sofid-analytics.git
git push -u origin main
```

Then enable **Settings → Pages → Source: GitHub Actions**.

---

## Running the Live Volatility Pipeline Locally

```bash
pip install requests pandas numpy scipy
python sofid_volatility_pipeline.py
```