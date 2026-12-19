# CS2 Case Tracker — Steam Market ETL & Data Analytics App

[![CI Tests](https://github.com/Krystian137/SteamChestPrices/actions/workflows/tests.yml/badge.svg)](https://github.com/Krystian137/SteamChestPrices/actions/workflows/tests.yml)
[![Update Prices Daily](https://github.com/Krystian137/SteamChestPrices/actions/workflows/daily_price_update.yml/badge.svg)](https://github.com/Krystian137/SteamChestPrices/actions/workflows/daily_price_update.yml)

Aplikacja webowa i zautomatyzowany pipeline ETL do śledzenia, gromadzenia i analizy historycznych cen skrzynek CS2 ze **Steam Community Market**. Projekt łączy backend w **Python / Flask / SQLAlchemy**, automatyczną dzienną aktualizację bazy w **GitHub Actions** oraz rozbudowany moduł **Data Analytics (Pandas + NumPy + SQL + Chart.js)**.

## Kluczowe wnioski z analizy (128 056 obserwacji, 2013–2026)

Pełna eksploracja wraz z wygenerowanymi wykresami i tabelami znajduje się w notebooku **[notebooks/eda_cs2_cases.ipynb](notebooks/eda_cs2_cases.ipynb)**.

- **Silne rozwarstwienie rynku (podaż determinuje zwrot, ostatnie 365 dni):** równoważony indeks całego rynku zmienił się niemal płasko (**-1,17%**, poziom `98,83` pkt przy bazie 100), ale wycofane/rzadkie skrzynki kolekcjonerskie wygenerowały najwyższe zwroty i najlepszy wskaźnik Sharpe’a: **CS:GO Weapon Case 2** (**+93,07%**, Sharpe `1,11`, Max DD `-48,48%`), **Operation Bravo Case** (**+63,42%**, Sharpe `1,00`) i **CS:GO Weapon Case 3** (**+61,09%**, Sharpe `0,97`). W tym samym czasie nowsze skrzynki o wysokiej podaży z aktywnej puli/Armory silnie traciły: **Kilowatt Case** (**-69,83%**), **Gallery Case** (**-65,22%**) i **Revolution Case** (**-64,90%**).
- **Wyraźna sezonowość miesięczna (cała historia 2013–2026):** historycznie najlepszym miesiącem dla rynku skrzynek jest **lipiec** (średni zwrot **+15,45%**, mediana **+13,12%**, dodatni w **84,6%** lat — 11 z 13 obserwacji), a najsłabszym **październik** (średni zwrot **-11,19%**, mediana **-7,19%**, win-rate **28,6%**).
- **Efekt dywersyfikacji (niska korelacja krótkoterminowa):** średnia korelacja dziennych stóp zwrotu między 10 najdroższymi skrzynkami wynosi zaledwie **`0,12`** (zakres `-0,10` do `+0,23`). Dzięki temu równoważony koszyk skrzynek ma dzienne odchylenie standardowe **`1,82%`**, znacznie niższe niż pojedyncze skrzynki (`75–108%` zmienności rocznej).
- **Detekcja anomalii cenowych:** 30-dniowy kroczący Z-score (`|Z| ≥ 2,5`) automatycznie wyłapuje nietypowe skoki cenowe (np. **7 istotnych anomalii** w ostatnich 365 dniach dla *Gamma Case*).

### Przykładowe wizualizacje z analizy

| Indeks rynku (baza = 100) z MA7 i MA30 | Analiza Risk vs Return (365 dni) |
|---|---|
| ![Indeks rynku CS2](docs/market_index_365d.png) | ![Risk vs Return CS2](docs/risk_vs_return_365d.png) |

| Sezonowość miesięczna i rozkład dziennych zwrotów | Macierz korelacji (Top 10 skrzynek) |
|---|---|
| ![Sezonowość i rozkład zwrotów](docs/seasonality_and_returns.png) | ![Macierz korelacji](docs/correlation_heatmap_365d.png) |

## Architektura i przepływ danych (ETL)

```text
Steam Community Market API (priceoverview)
        │  (rate-limited, retry + exponential backoff dla HTTP 429)
        ▼
  update.py / prices_data.py  ◄── GitHub Actions (cron: codziennie 00:00 UTC)
        │  (idempotentny zapis dzienny per skrzynka)
        ▼
   SQLite (instance/app.db)   ──► 39 skrzynek, 128 000+ obserwacji od 2013 r.
        │
        ├──► analytics.py (SQL window functions, Pandas, NumPy)
        ├──► Flask Web App + Chart.js Dashboards (/, /data, /chest_info, /user_chests)
        ├──► REST API & Data Export (/api/cases, CSV, JSON)
        └──► Jupyter EDA Notebook (notebooks/eda_cs2_cases.ipynb)
```

## Kluczowe funkcje analityczne (Data Analysis)

- **Panel analityczny rynku (`/data`)**:
  - **Indeks rynku skrzynek (baza = 100)** ze średnimi kroczącymi **MA7** i **MA30** (równoważony indeks dziennych stóp zwrotu — odporny na dodawanie nowych skrzynek w czasie).
  - **Analiza Risk vs Return** (wykres rozrzutu: roczna zmienność vs stopa zwrotu) wraz ze wskaźnikiem efektywności ryzyka (**Sharpe-like ratio**) i **Max Drawdown**.
  - **Macierz korelacji Pearsona** (interaktywna heatmapa dziennych zwrotów dla oceny dywersyfikacji).
  - **Rozkład dziennych zwrotów** (histogram + średnia, mediana, odchylenie standardowe, % dni wzrostowych).
  - **Sezonowość miesięczna** (średnie zwroty i win-rate dla każdego miesiąca w całej historii).
  - **Eksport danych**: gotowe pliki **CSV** i **JSON** do dalszej pracy w Pandas, Power BI lub Tableau.
- **Analiza pojedynczej skrzynki (`/chest_info/<case_code>`)**:
  - Interaktywny wykres cen ze średnimi **MA7** i **MA30**.
  - **Detekcja anomalii cenowych** za pomocą 30-dniowego kroczącego **Z-score (|Z| ≥ 2.5)** zaznaczana bezpośrednio na wykresie i w tabeli.
  - KPI: zwrot w okresie, Max Drawdown, roczna zmienność, ATH / ATL.
- **Analityka portfela użytkownika (`/user_chests`)**:
  - Historyczna krzywa wartości portfela (brutto oraz netto po prowizji Steam 5% + 10% gry).
  - **Benchmarking**: porównanie portfela z indeksem rynku CS2 (Alpha i Beta portfela).
  - Wskaźniki ryzyka i dywersyfikacji: roczna zmienność, Sharpe, Max Drawdown, indeks koncentracji **HHI** oraz macierz korelacji posiadanych skrzynek.
  - Rozbicie na pozycje (wkład w wynik w PLN/pp, % dystansu od ATH) + eksport portfela do CSV (`/user_chests/export.csv`).
- **Notebook EDA** ([notebooks/eda_cs2_cases.ipynb](notebooks/eda_cs2_cases.ipynb)) z pełną eksploracją danych historycznych.

## Automatyczne aktualizacje i CI (GitHub Actions)

1. **[.github/workflows/daily_price_update.yml](.github/workflows/daily_price_update.yml)** — codziennie o 04:23 UTC (z zapasowym przebiegiem o 16:23 UTC oraz ręcznie przez `workflow_dispatch`) uruchamia `python update.py --delay 6.0`, pobiera najnowsze ceny dla brakujących w danym dniu skrzynek i commituje zaktualizowaną bazę `instance/app.db`.
   - Ochrona przed blokadą Steam API: opóźnienie + losowy jitter między zapytaniami, respektowanie `Retry-After` i exponential backoff przy `429 Too Many Requests`, wczesne zatrzymanie przy trwałym rate-limicie oraz commit per skrzynka (brak utraty postępu).
   - *Uwaga:* GitHub Actions uruchamia harmonogram `cron` wyłącznie na domyślnej gałęzi repozytorium (np. `main`).
2. **[.github/workflows/tests.yml](.github/workflows/tests.yml)** — automatycznie uruchamia zestaw testów `pytest` przy każdym `push` i `pull_request`.

## Endpointy REST API i eksport

| Endpoint | Opis |
|---|---|
| `GET /api/cases` | Lista wszystkich śledzonych skrzynek (nazwa, kod, grafika) |
| `GET /api/cases/<market_code>/prices?period=year` | Historia cen (`week`, `month`, `quarter`, `year`, `all`) |
| `GET /api/cases/<market_code>/analysis?period=year` | Szereg czasowy z MA7, MA30, anomaliami Z-score i KPI |
| `GET /data/export.csv` | Eksport pełnej historii cen do pliku CSV |
| `GET /data/export.json` | Eksport pełnej historii cen do JSON |

## Uruchomienie lokalne

```bash
python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
python run.py
```

### Ręczna aktualizacja cen

```bash
python update.py              # pobiera tylko skrzynki niezaktualizowane dziś (UTC)
python update.py --force      # wymusza nadpisanie dzisiejszych cen
```

### Uruchomienie testów

```bash
pytest -v
```

## Stack technologiczny

- **Backend:** Python 3.12, Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF (CSRF), Flask-Limiter, SQLite, Gunicorn
- **Data Analysis:** Pandas, NumPy, SQL (window functions), Matplotlib, Jupyter
- **Frontend & SEO:** Jinja2, Bootstrap 5, Chart.js, dynamiczny `sitemap.xml`, `robots.txt`, JSON-LD (`WebSite`, `Dataset`, `BreadcrumbList`, `FAQPage`), Open Graph
- **Security, GDPR & Monetization:** CSRF, nagłówki CSP / HSTS / XFO / Referrer-Policy, rate limiting, baner zgody cookies (RODO), `/polityka-prywatnosci`, `/regulamin`, `/o-projekcie`, `/poradnik`, `/ads.txt` oraz opcjonalne sloty Google AdSense / GA4
- **Automation & Deploy:** GitHub Actions (cron ETL + CI), `pytest`, `Dockerfile`, `Procfile`

## Wdrożenie produkcyjne i monetyzacja (SEO / AdSense)

1. Ustaw zmienne środowiskowe na hostingu (Render / Railway / VPS z Docker + Nginx) na podstawie `.env.example`:
   - `SECRET_KEY` (długi losowy ciąg), `IS_PRODUCTION=true`, `SITE_URL=https://twojadomena.pl`, `CONTACT_EMAIL=...`
2. Aby włączyć reklamy Google AdSense lub Google Analytics 4 (ładowane warunkowo **dopiero po zgodzie w banerze cookies**):
   - ustaw `ADSENSE_CLIENT_ID=ca-pub-...`, opcjonalnie `ADSENSE_SLOT_MID=...` oraz `GA_MEASUREMENT_ID=G-...`.
   - Plik `/ads.txt` wygeneruje się automatycznie z `ADSENSE_CLIENT_ID`.
3. Zgłoś mapę strony `https://twojadomena.pl/sitemap.xml` w **Google Search Console**.
