# CS2 Case Tracker — Steam Market ETL & Data Analytics App

Aplikacja webowa i zautomatyzowany pipeline ETL do śledzenia, gromadzenia i analizy historycznych cen skrzynek CS2 ze **Steam Community Market**. Projekt łączy backend w **Python / Flask / SQLAlchemy**, automatyczną dzienną aktualizację bazy w **GitHub Actions** oraz rozbudowany moduł **Data Analytics (Pandas + NumPy + SQL + Chart.js)**.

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

1. **[.github/workflows/main.yml](.github/workflows/main.yml)** — codziennie o północy UTC (oraz ręcznie przez `workflow_dispatch`) uruchamia `python update.py --delay 5.0`, pobiera najnowsze ceny dla brakujących w danym dniu skrzynek i commituje zaktualizowaną bazę `instance/app.db`.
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

- **Backend:** Python 3.12, Flask, Flask-SQLAlchemy, Flask-Login, SQLite
- **Data Analysis:** Pandas, NumPy, SQL (window functions), Matplotlib, Jupyter
- **Frontend:** Jinja2, Bootstrap 5, Chart.js
- **Automation & Quality:** GitHub Actions (cron ETL + CI), pytest
