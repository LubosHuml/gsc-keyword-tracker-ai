# GSC Keyword Tracker, Alerts & AI Analyst

This Apify Actor connects to your Google Search Console (GSC) API, fetches search analytics data, calculates week-over-week (WoW) performance changes, monitors custom keyword position drops/improvements, sends email alerts via SMTP, and uses AI (OpenAI GPT-4o / Anthropic Claude 3.5 Sonnet) to cluster your keywords or find opportunities.

Tento Apify Actor se připojí k API vaší Google Search Console (GSC), stáhne statistiky vyhledávání, vypočítá mezitýdenní (WoW) změny výkonu, sleduje propady/zlepšení pozic u vybraných klíčových slov, odesílá e-mailová upozornění přes SMTP a využívá AI k analýze a shlukování klíčových slov.

---

## Features / Funkce

- **Week-over-Week Comparison**: Automatically aggregates and compares the last 7 days of search query data against the previous 7 days.
- **Mezitýdenní porovnání**: Automaticky sčítá a porovnává posledních 7 dní s předchozími 7 dny.
- **Position Change Alerts**: Monitors a user-defined list of keywords. If a keyword position changes by `+3` (improvement) or `-3` (decline), it logs the alert and sends an HTML email via your SMTP server.
- **E-mailová upozornění**: Sleduje zadaná klíčová slova. Při změně pozice o `+/- 3` odešle přehledný HTML e-mail přes váš SMTP server.
- **AI Recommendations**: Clusters keywords, extracts question queries (great for blog/FAQ), and identifies low-hanging fruits using OpenAI or Anthropic.
- **AI Doporučení**: Seskupuje klíčová slova do tematických skupin, vyhledává otázky pro tvorbu obsahu a vytipuje příležitosti (low-hanging fruits).
- **Multiple Output Formats**: Data is saved to Apify Dataset, ready to be exported as Excel (XLSX), CSV, JSON, HTML table, etc.
- **Exporty**: Data se ukládají do Apify Datasetu a lze je snadno exportovat do Excelu, CSV, JSONu atd.

---

## How to Set Up / Jak nastavit vstupní data

### 1. Google Search Console Service Account
1. Create a service account in your Google Cloud Console.
2. Generate and download the private key in JSON format.
3. In your Google Search Console, go to **Settings** -> **Users and permissions** -> **Add user**.
4. Add the service account email (e.g., `your-name@your-project.iam.gserviceaccount.com`) as a **Full** or **Restricted** user.
5. Copy the entire contents of the downloaded JSON key file and paste it into the **GSC Service Account JSON Content** input field in the Actor.

### 2. SMTP Settings (Optional - for Email Alerts)
If you want to receive email notifications when tracked keywords change positions by +/- 3:
- Enter your SMTP Server address, Port, Username, and Password (or Gmail App Password).
- Specify sender and recipient email addresses.

### 3. AI Keys (Optional)
If you want to generate list recommendations and clustering:
- Provide your **OpenAI API Key** or **Anthropic API Key**.
- Choose the analysis type (Clustering, Performance, Questions).

---

## Outputs / Výstupy

### Dataset Records (Tabular Export)
Each row in the dataset corresponds to a keyword with calculated metrics:
- `keyword`: The search query.
- `clicks_this_week` / `clicks_last_week` / `clicks_change`.
- `impressions_this_week` / `impressions_last_week` / `impressions_change`.
- `ctr_this_week_pct` / `ctr_last_week_pct` / `ctr_change_pct`.
- `position_this_week` / `position_last_week` / `position_change`.
- `is_tracked`: Boolean showing if it was in your tracked list.
- `alert_triggered`: Boolean showing if position changed by +/- 3.
- `ai_clusters`: Group names suggested by AI for this keyword.

### Key-Value Store files
- `AI_RECOMMENDATIONS`: Standing JSON of AI recommended lists.
- `TRIGGERED_ALERTS`: Standing JSON of keywords that met the +/- 3 change threshold in the current run.
