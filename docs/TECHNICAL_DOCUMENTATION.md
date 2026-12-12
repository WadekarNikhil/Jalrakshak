# JALRAKSHAK (जलरक्षक): Technical Documentation

JALRAKSHAK is a web dashboard that estimates urban flood risk for cities in Maharashtra, India. It compares how much rain runs off the ground with how much the storm-water drains can carry, then shows the risk for each area and suggests actions.

To get it running, go straight to [section 3](#3-run-the-project-on-your-computer).

> **This is a decision-support estimate, not an official warning.** Always follow IMD, municipal corporation and SACHET alerts.

## Contents

1. [What the project does](#1-what-the-project-does)
2. [Tech stack](#2-tech-stack)
3. [Run the project on your computer](#3-run-the-project-on-your-computer)
4. [Project structure](#4-project-structure)
5. [How it works](#5-how-it-works)
6. [The flood model](#6-the-flood-model)
7. [Data sources and data quality](#7-data-sources-and-data-quality)
8. [API reference](#8-api-reference)
9. [Configuration](#9-configuration)
10. [Tests](#10-tests)
11. [Deploy to Vercel](#11-deploy-to-vercel)
12. [Troubleshooting](#12-troubleshooting)
13. [Limitations](#13-limitations)
14. [Possible next steps](#14-possible-next-steps)

## 1. What the project does

| Feature | Description |
|---|---|
| Cities | Mumbai (24 wards), Thane, Navi Mumbai, Pune, Nashik, Nagpur, Kolhapur and Chhatrapati Sambhajinagar |
| City search | Finds other towns in Maharashtra, in English or Marathi, including some old names such as Ahmednagar |
| City comparison | Worst risk level and highest rain in each of the 8 main cities |
| Live mode | Hourly rain from yesterday to the day after tomorrow, plus sea tide for coastal cities |
| Demo storm | A simulated cloudburst, for presentations when there is no rain |
| Replay date | Past rainfall for a chosen date, for example 26 July 2005 |
| What-if sliders | Drain blockage, concrete turned green, simulated rain, and tide (coastal cities) |
| Time slider | Moves through the forecast hour by hour, with a play button |
| Area details | Rain, runoff, drain capacity, load, a chart and suggested actions |
| Data flag | Says whether the data is live, stale, demo, from the past, or simulated with the slider |
| API calls left | Estimate of how much of the free daily weather quota remains |
| Language and theme | English or Marathi; dark or light |

## 2. Tech stack

| Layer | Technology | Purpose |
|---|---|---|
| Backend language | Python 3.10 or newer | Flood model, data fetching and API |
| Web framework | FastAPI | API routes, input checks and automatic API docs |
| Server | Uvicorn | Runs the FastAPI app locally |
| HTTP client | HTTPX | Calls the Open-Meteo APIs |
| Frontend | HTML, CSS and plain JavaScript | The dashboard. No framework and no build step |
| Map | Leaflet 1.9.4 | Interactive map (included in the project) |
| Charts | Chart.js 4.4.1 | Rain and drain-limit chart (included in the project) |
| Map images | OpenStreetMap | Background map, loaded from the internet |
| Font | Mukta, from Google Fonts | English and Marathi text, loaded from the internet |
| Weather, tide and place search | Open-Meteo | Free for non-commercial use, no API key |
| Tests | Python `unittest` | Model, data handling, search and usage counter |
| Hosting | Vercel | Serves the website and runs the backend |

There is **no database**. City data is stored in JSON files, weather data is kept in memory, and each visitor's preferences are saved in their own browser.

The project has been run with Python 3.12 and 3.13, FastAPI 0.168.0, Uvicorn 0.56.0 and HTTPX 0.29.0.

## 3. Run the project on your computer

You need:

- **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** during installation.
- **An internet connection**, for the packages, weather data and map.
- **A modern browser**, such as Chrome, Edge, Firefox or Safari.
- **The project folder**. If someone sent you a ZIP file, unzip it first.

No API key, account, database or Node.js is needed to run it locally.

### Step 1: Open a terminal in the project folder

Use the folder that contains `backend`, `public` and `requirements.txt`. In VS Code, choose **File > Open Folder**, then **Terminal > New Terminal**.

Check your Python version:

```bash
python3 --version     # macOS / Linux
python --version      # Windows
```

### Step 2: Create a virtual environment and install the packages

You only do this once. If the folder you received already has a `.venv` folder, delete it first: virtual environments don't work when copied between computers.

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The terminal prompt should now start with `(.venv)`.

### Step 3: Start the server

```bash
python3 -m uvicorn backend.main:app --reload     # macOS / Linux
python -m uvicorn backend.main:app --reload      # Windows
```

Wait for `Uvicorn running on http://127.0.0.1:8000`, and keep this terminal open.

### Step 4: Open the website

Go to **http://127.0.0.1:8000**. To check that it works:

1. The flag at the top right says **LIVE DATA**.
2. Click **Demo storm**. Areas on the map turn yellow and red.
3. Click an area to see its details and chart.

### Stop and start again

Press **Ctrl + C** in the terminal to stop the server. Next time, you only need to activate the environment and start the server:

**macOS / Linux**

```bash
source .venv/bin/activate
python3 -m uvicorn backend.main:app --reload
```

**Windows (PowerShell)**

```powershell
.venv\Scripts\Activate.ps1
python -m uvicorn backend.main:app --reload
```

With `--reload`, the server restarts when you save a `.py` file. After editing a file in `public`, refresh the browser. After editing a `.json` data file, restart the server yourself.

## 4. Project structure

```
project folder
├── backend/
│   ├── main.py                     API routes, error codes and cache headers
│   ├── service.py                  Combines city data, weather and the model
│   ├── model.py                    Flood model: runoff, capacity, risk, actions
│   ├── data_sources.py             Live, demo and replay data, with caching
│   ├── places.py                   City search
│   ├── usage.py                    Counts Open-Meteo calls made today
│   └── data/
│       ├── mumbai_wards.json       Mumbai's 24 wards
│       ├── maharashtra_cities.json The other 7 cities
│       └── places.json             54 major towns for the search box
├── public/
│   ├── index.html                  Page structure
│   ├── style.css                   Layout, light theme and dark theme
│   ├── app.js                      Dashboard logic
│   ├── i18n.js                     All English and Marathi text
│   └── vendor/                     Leaflet and Chart.js
├── tests/test_model.py             Automated tests
├── docs/                           This document
├── requirements.txt                Python packages
├── pyproject.toml                  Project details and Vercel start point
└── .vercelignore                   Files not uploaded to Vercel
```

## 5. How it works

```
Browser (public/)
   │  asks for risk, chart data, city comparison, search, usage
   ▼
FastAPI (main.py)
   ▼
service.py ──► data_sources.py ──► Open-Meteo (rain, tide, history)
   │       └─► places.py ────────► Open-Meteo (place search)
   ▼
model.py: runoff, drain capacity, load, risk level, actions
   ▼
JSON answer ──► the browser draws the map, chart and lists
```

The browser never contacts Open-Meteo itself. All weather requests go through the backend.

### How often data is fetched

| Action | Timing |
|---|---|
| Backend fetches live data | At most every 30 minutes, and only when someone uses the site |
| Open page asks the backend for an update | Every 10 minutes, and after any change the visitor makes |
| Page retries when live data has failed | Every minute |
| Backend retries Open-Meteo after a failure | After 2 minutes |
| Browser tab in the background | Pauses until the visitor returns |

Rain for all 8 main cities is fetched in one request and tide in another. Open-Meteo counts one call per location, so a full refresh costs **86 calls**: 85 areas and 1 tide point. Running non-stop, that is about 4,130 calls a day for one server, out of a free limit of 10,000. Each searched town adds 1 call per refresh.

### What happens when something fails

| Failure | What visitors see |
|---|---|
| Open-Meteo is down | The last good forecast, marked **STALE DATA**, while it still covers the current hour |
| The backend is down (on Vercel) | The page still opens. Vercel's cache is set to keep serving a saved answer for up to 6 hours |
| No connection to the backend | The copy saved in the visitor's browser, if it is under 24 hours old and the sliders are at their defaults |
| Nothing has been saved | **NO LIVE DATA**, with automatic retries |

Live mode never shows simulated data. The page also marks live data as stale once it is more than an hour old.

### Saved in the visitor's browser

Language, theme, selected city, up to 8 searched towns, and the last good live result for each city viewed. The project has no user accounts and sets no cookies.

## 6. The flood model

The model is in `backend/model.py`. It runs for each area and each hour.

**1. Runoff**, using the Rational Method:

```
Q_runoff = C × i × A / 360
```

`Q` is the flow in m³/s, `C` the runoff coefficient (share of rain that runs off), `i` the rain in mm/hr and `A` the area in hectares (1 km² = 100 ha).

**2. Drain capacity**

```
Q_design    = C × design intensity × A / 360
Q_effective = Q_design × (1 − blockage) × tide factor
```

In coastal cities, the tide factor lowers capacity by up to 35% for areas that drain to the sea or a creek, and up to 15% for other areas. Inland cities have no tide effect.

**3. Load and risk level**

```
load = Q_runoff × low-lying factor / Q_effective
```

The low-lying factor is 1.2 for low-lying areas and 1 for the rest.

| Load | Risk |
|---|---|
| Below 0.7 | Low |
| 0.7 to below 1.0 | Medium |
| 1.0 or more | High: the drains overflow |

**4. Green surfaces.** The "Concrete turned green" slider moves `C` towards 0.20, the value used for parks and soil. Drain capacity doesn't change.

**5. Suggested actions** are chosen by fixed rules, such as desilting when blockage is 15% or more and the load is at least 0.7.

### Worked example

Pune's Old City in the demo storm: `C` = 0.92, area = 7 km² (700 ha), design intensity = 25 mm/hr, blockage = 20%, rain = 42.2 mm/hr, no tide, not low-lying.

```
Q_runoff    = 0.92 × 42.2 × 700 / 360 = 75.49 m³/s
Q_design    = 0.92 × 25 × 700 / 360   = 44.72 m³/s
Q_effective = 44.72 × (1 − 0.20)      = 35.78 m³/s
load        = 75.49 / 35.78           = 2.11, so the risk is High
```

## 7. Data sources and data quality

| Data | Source | Real or assumed |
|---|---|---|
| Live rain | Open-Meteo Forecast API | Weather model output, not rain-gauge readings |
| Live tide | Open-Meteo Marine API | Model data. An estimated pattern is used if it is unavailable |
| Past rain | Open-Meteo Historical API (ERA5) | Coarse (about 25 km), so short bursts look weaker than they were. Tide is estimated |
| Demo storm | Generated in `data_sources.py` | Simulated |
| Mumbai wards | `mumbai_wards.json` | Approximate locations, areas and surface values. Drain limits: 25 mm/hr (island city) and 50 mm/hr (suburbs) |
| The other 7 cities | `maharashtra_cities.json` | **Assumed values** for localities, not official wards. Flooding spots have not been verified |
| Searched towns | `places.py` | One city-wide estimate per km², assuming `C` = 0.75 and 25 mm/hr drains. No tide |

Each area in the city files looks like this:

```json
{"id": "PET", "name": "Old City (Peths)", "zone": "Central",
 "lat": 18.514, "lon": 73.856, "area_km2": 7, "runoff_c": 0.92,
 "design_mmhr": 25, "low_lying": false, "coastal": false, "hotspots": []}
```

To add a city, copy an existing city in `maharashtra_cities.json` and change its values. Give it a unique `id`, and unique area ids within the city. For an inland city, set `"tidal": false` and `"tide_point": null`. Then restart the server and run the tests.

**Licences:** Open-Meteo data is CC BY 4.0 and must be credited; its free API is for non-commercial use only. OpenStreetMap must also be credited. Both credits are shown on the map.

## 8. API reference

Interactive documentation is available at **http://127.0.0.1:8000/docs** while the server is running.

| Endpoint | Returns |
|---|---|
| `GET /api/risk` | Risk, flows and suggested actions for every area of a city |
| `GET /api/timeseries` | Hourly rain, drain limit and risk for one area (`id` is required) |
| `GET /api/overview` | Worst level, counts and highest rain for the 8 main cities |
| `GET /api/cities` | The 8 main cities and their ids |
| `GET /api/search?q=satara` | Matching towns. Use the returned `id` as `city` |
| `GET /api/wards` | Fixed data for a city's areas |
| `GET /api/usage` | Open-Meteo calls used and left today, as counted by this server |
| `GET /api/health` | `{"status": "ok"}` if the backend is running |

### Parameters for `/api/risk`

| Parameter | Default | Allowed values |
|---|---|---|
| `city` | `mumbai` | An id from `/api/cities` or `/api/search`, such as `pune` or `at:17.69,74.00` |
| `mode` | `live` | `live`, `demo`, `replay` |
| `date` | 2005-07-26 | `YYYY-MM-DD`, at least 6 days ago. Used only in replay mode |
| `horizon` | `3h` | `now`, `3h`, `24h`. Uses the worst hour in that period |
| `blockage` | 20 | 0 to 90 (%) |
| `green` | 0 | 0 to 100 (%) |
| `tide` | `auto` | `auto`, `high`, `low`. Ignored for inland cities |
| `rain` | 0 | 0 to 300 mm/hr. 0 means use the weather data |
| `offset` | 0 | -72 to 72 hours from now |

`/api/overview` takes the same parameters except `city`. `/api/timeseries` takes `id`, `city`, `mode`, `date`, `blockage`, `green` and `tide`.

### Example

```
GET /api/risk?city=pune&mode=demo
```

Shortened answer:

```json
{
  "meta": {"city_id": "pune", "mode": "demo", "status": "demo", "warning": null},
  "summary": {"counts": {"low": 0, "medium": 1, "high": 9}, "max_intensity_mmhr": 42.2, "worst_ward": "PET"},
  "wards": [
    {"id": "PET", "intensity_mmhr": 42.2, "runoff_m3s": 75.49,
     "effective_capacity_m3s": 35.78, "ratio": 2.11, "level": "high", "limit_mmhr": 20.0}
  ]
}
```

`ratio` is the load, and `limit_mmhr` is the rain at which the drains start to overflow.

### Error codes

| Code | Meaning |
|---|---|
| 400 | Unknown city, a place outside Maharashtra, or an invalid replay date |
| 404 | Unknown area id |
| 422 | A parameter is missing or out of range |
| 502 | The historical weather service failed |
| 503 | No live data, or the online place search is unavailable |

## 9. Configuration

There are no environment variables or secret keys. Settings are constants in the code:

| Setting | File | Value |
|---|---|---|
| `LIVE_TTL_S` | `backend/data_sources.py` | 30 minutes between live fetches |
| `RETRY_AFTER_S` | `backend/data_sources.py` | 2 minutes before retrying after a failure |
| `FORECAST_DAYS` | `backend/data_sources.py` | 3 days, including today |
| `HTTP_TIMEOUT_S`, `HTTP_ATTEMPTS` | `backend/data_sources.py` | 8 seconds, 2 attempts |
| `MEDIUM_AT`, `HIGH_AT` | `backend/model.py` | Load of 0.7 and 1.0 |
| `LOW_LYING_FACTOR` | `backend/model.py` | 1.2 |
| `TIDE_IMPACT_COASTAL`, `TIDE_IMPACT_INLAND` | `backend/model.py` | 35% and 15% |
| `GREEN_RUNOFF_C` | `backend/model.py` | 0.20 |
| `ASSUMED` | `backend/places.py` | Values used for searched towns |
| `DAILY_LIMIT` | `backend/usage.py` | 10,000 calls |
| `REFRESH_MS` | `public/app.js` | 10 minutes between page updates |

Fetching live data more often uses more of the free quota. At every 10 minutes, one server running non-stop would need about 12,400 calls a day, which is over the limit.

All text on the dashboard is in `public/i18n.js`, apart from the steps under "How it works" in `index.html`. Add each new text in both English and Marathi.

If you add a Python package, list it in both `requirements.txt` and `pyproject.toml`.

## 10. Tests

With the virtual environment active, run:

```bash
python3 -m unittest discover tests -v     # macOS / Linux
python -m unittest discover tests -v      # Windows
```

The 28 tests cover the model formulas, all cities, tide rules, outage handling, city search and the usage counter. They use fake weather responses, so they work offline and don't use any quota.

## 11. Deploy to Vercel

Deployment needs [Node.js](https://nodejs.org/) and a free Vercel account. From the project folder:

```bash
npx vercel@latest login
npx vercel@latest --prod
```

Choose to create a new project and accept the default settings. Run the second command again to publish later changes.

- Vercel finds the backend through `entrypoint = "backend.main:app"` in `pyproject.toml`.
- It serves the `public` folder directly from its content network, so **don't rename that folder**.
- The free Hobby plan is for non-commercial use. If the site exceeds the plan's limits, it can be paused.
- To get an alert when live data is down, point an uptime monitor at `/api/risk?mode=live`.

The usage counter is less accurate on Vercel, because several copies of the backend may run, each with its own count.

## 12. Troubleshooting

| Problem | Solution |
|---|---|
| `python3` or `python` not found | Install Python. On Windows, tick **Add python.exe to PATH**, then open a new terminal |
| PowerShell says running scripts is disabled | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again |
| `No module named uvicorn`, `fastapi` or `httpx` | Activate the virtual environment, then repeat the install command from [step 2](#step-2-create-a-virtual-environment-and-install-the-packages) |
| On a Mac, `python` uses the wrong version even with `(.venv)` showing | Your shell may have an alias for `python`. Use `python3`, as shown in this document |
| `No module named backend` | Start the server from the main project folder, not from inside `backend` |
| `Address already in use` | The site may already be running, so open http://127.0.0.1:8000. Otherwise, add `--port 8001` to the start command and open that port |
| The flag says **NO LIVE DATA** or **STALE DATA** | Check your internet connection and the "API calls left" flag. The page retries by itself |
| Live mode shows no risk anywhere | This is normal when no rain is forecast. Use **Demo storm** or **Replay date** |
| The map background is empty | OpenStreetMap can't be reached. The risk circles still work |
| Changes don't appear | Press Ctrl + Shift + R (Cmd + Shift + R on a Mac). After changing a `.json` file, restart the server |

## 13. Limitations

- **River flooding and dam releases are not modelled.** The dashboard can show Low risk during a river flood. This matters most in Kolhapur, Pune and Nashik.
- **Only Mumbai uses official ward divisions**, and even its ward values are approximate. See [section 7](#7-data-sources-and-data-quality).
- **There is no drain network model.** Each area is calculated separately, and water doesn't flow between areas.
- **The results have not been checked against recorded floods.**
- **Rain is model data**, and can differ from what falls on a particular street.
- **Tide is not included for searched towns**, even on the coast.

## 14. Possible next steps

- Replace the assumed values with ward maps, land cover and drain data from each municipal corporation.
- Compare the results with past flood records.
- Add river levels and dam release information.
- Draw real ward boundaries instead of circles.
- Show official SACHET alerts on the map.
- Connect physical rain gauges.
