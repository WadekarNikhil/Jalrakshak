# JALRAKSHAK (जलरक्षक): urban flood & drainage risk for Maharashtra

A dynamic website that estimates flood risk for Mumbai's 24 wards and for areas of seven other cities: Thane, Navi Mumbai, Pune, Nashik, Nagpur, Kolhapur and Chhatrapati Sambhajinagar. It compares how much rain runs off the ground with how much the storm-water drains can carry, and it suggests actions.

```
Rain Gauge  →  Runoff Model  →  Drainage Capacity  →  Risk Indicator  →  Action Solutions
(Open-Meteo)   Q = C·i·A/360    design mm/hr,          load = runoff ÷      rule-based,
                                 minus blockage & tide  capacity             English + मराठी
```

**Full technical documentation:** [docs/TECHNICAL_DOCUMENTATION.md](docs/TECHNICAL_DOCUMENTATION.md)

## Features
- **City picker and comparison**: switch city in the header, or compare the worst area and highest rain in every city.
- **API calls left today**: an estimate, counted by the server from the cost Open-Meteo reports for each request (one call per area). Free limit: 10,000 a day.
- **City search**: find any town in Maharashtra, in English or Marathi. Searched towns show one city-wide estimate with typical values.
- **Data flag** (top right): LIVE, STALE (last received data, because a refresh failed), DEMO, PAST or SIMULATED RAIN.
- **Live data**: hourly rainfall for every area (yesterday + next 3 days, refreshed every 30 minutes) from Open-Meteo, in one free request with no API key. Tide data comes from the Open-Meteo Marine API.
- **Demo storm**: a simulated monsoon cloudburst. Use it for presentations in the dry season, when live data shows no rain.
- **Replay date**: replay a past day, for example the 26 July 2005 Mumbai flood, using ERA5 historical data.
- **Time slider and ▶ play**: watch the storm move across the city hour by hour.
- **What-if sliders**: drain blockage %, concrete converted to green %, simulated rain intensity, and high/low tide.
- **Ward detail**: rain, runoff (m³/s), drain capacity, load ratio, the rain intensity at which the drains overflow, a chart of rain against the drain limit, known flooding spots, and suggested actions.
- **Marathi / English** toggle.
- **Dark / light theme**: follows the device until the visitor picks one; the choice is remembered.

## Project structure
```
jalrakshak/
├── backend/
│   ├── main.py            FastAPI app: API routes + serves the website
│   ├── service.py         joins data + model for the API
│   ├── model.py           the flood model (runoff, capacity, risk, solutions)
│   ├── places.py          city search (built-in list + Open-Meteo Geocoding)
│   ├── usage.py           counts Open-Meteo calls for the "API calls left" flag
│   ├── data_sources.py    Open-Meteo live / demo / replay data
│   └── data/
│       ├── mumbai_wards.json         ward locations, areas, runoff C, drain design
│       ├── places.json               major towns for the search box
│       └── maharashtra_cities.json   the same for the other cities (assumed values)
├── public/                the website (Vercel serves this folder from its CDN)
│   ├── index.html  style.css  app.js  i18n.js
│   └── vendor/            Leaflet and Chart.js, bundled so no outside script server is needed
├── tests/test_model.py
├── docs/                  technical documentation
└── requirements.txt
```

## Run it in Visual Studio Code

### 1. Install once
- **Python 3.10 or newer**: https://www.python.org/downloads/ (on Windows, tick **"Add python.exe to PATH"** during install).
- **Visual Studio Code**: https://code.visualstudio.com/
- In VS Code, open Extensions (Ctrl+Shift+X) and install **Python** (by Microsoft).

### 2. Open the project
Unzip `jalrakshak.zip`. In VS Code choose **File → Open Folder…** and select the `jalrakshak` folder (the one that contains `backend` and `public`).

### 3. Create a virtual environment and install packages
Open the terminal with **Terminal → New Terminal** (Ctrl+`) and run:

**Windows (PowerShell)**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
If PowerShell says *"running scripts is disabled"*, run this once and then activate again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**macOS / Linux**
```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```
Your prompt should now start with `(.venv)`.

### 4. Select the interpreter
Press **Ctrl+Shift+P**, choose **Python: Select Interpreter**, then pick the one that shows `.venv`.

### 5. Start the server
In the terminal:
```bash
python3 -m uvicorn backend.main:app --reload     # macOS / Linux
python -m uvicorn backend.main:app --reload      # Windows
```

You should see `Uvicorn running on http://127.0.0.1:8000`.

### 6. Open the website
Open **http://127.0.0.1:8000** in your browser.
- Click **Demo storm**, then press **▶** to watch a storm pass.
- Click any ward circle to see its details.
- Move the **Drain blockage** and **Concrete turned green** sliders to see the risk change.

The API documentation is generated automatically at **http://127.0.0.1:8000/docs**.

Press **Ctrl+C** in the terminal to stop the server.

### Run the tests (optional)
```bash
python3 -m unittest discover tests -v     # Windows: python
```

## Staying online
| If this fails | Visitors see |
|---|---|
| Open-Meteo, for a short time | The last good forecast, flagged STALE (it covers up to 3 days) |
| The backend | The page still opens; Vercel's CDN serves the last good answer for up to 6 hours |
| Both, or the visitor's connection | The copy saved in their browser (up to 24 hours), flagged STALE |
| Everything, with nothing saved | "NO LIVE DATA", with a retry every minute. Never a simulated storm |

Live data is fetched at most every 30 minutes per server, for all cities in one request.
To get an alert when live data is down, point a free uptime monitor at `/api/risk?mode=live`: it returns 503 if there is none.

## API
| Endpoint | What it returns |
|---|---|
| `GET /api/cities` | city ids to use as `city=` (default `mumbai`) |
| `GET /api/usage` | Open-Meteo calls used and left today, counted by this server |
| `GET /api/search?q=satara` | towns in Maharashtra; use the returned `id` as `city=` |
| `GET /api/overview?mode=…` | worst level, counts and max rain for every city |
| `GET /api/risk?city=pune&mode=live\|demo\|replay&date=YYYY-MM-DD&horizon=now\|3h\|24h&blockage=20&green=0&tide=auto\|high\|low&rain=0&offset=0` | risk for every ward + city summary |
| `GET /api/timeseries?city=mumbai&id=F/S&mode=…` | hourly rain, drain limit and risk for one ward |
| `GET /api/wards?city=pune` | static ward data |

## The model (explain this in your report)
- **Runoff (Rational Method):** `Q = C × i × A / 360`, with Q in m³/s, C the runoff coefficient, i the rain in mm/hr and A in hectares.
- **Drain capacity:** `C × design intensity × A / 360`. The design intensity is 25 mm/hr for the old island-city drains and 50 mm/hr for the upgraded suburbs. Capacity is then multiplied by `(1 − blockage)` and by a tide factor: at peak high tide, coastal outfalls lose up to 35% of capacity and inland drains up to 15%.
- **Load ratio:** runoff ÷ capacity, multiplied by 1.2 in low-lying wards. Below 0.7 is **Low**, 0.7–1.0 is **Medium**, 1.0 and above is **High** (drains overflow).
- **"Water starts to pool above X mm/hr"** is the rain intensity at which the load reaches 1.0.
- All constants are at the top of `backend/model.py`, so you can tune them there.

## Limitations (state these honestly)
- Ward centroids, areas and runoff coefficients in `mumbai_wards.json` are **approximate**. Replace them with official ward GeoJSON, ESA WorldCover land cover and BMC drain data.
- Cities other than Mumbai use **localities, not official wards**, with **assumed** areas, runoff coefficients and drain limits (25 mm/hr, or 50 mm/hr in Navi Mumbai). Don't present them as municipal data.
- **River flooding and dam releases are not modelled.** This matters most in Kolhapur, Pune and Nashik.
- The model doesn't route flow through a real pipe network. It is a ward-level screening model.
- Open-Meteo rain is model data, not BMC rain-gauge readings. ERA5 replay smooths out short bursts.
- If marine data is unavailable, the tide is an **estimated pattern**, not real tide times.
- This is a decision-support estimate, **not an official warning**. Always follow IMD, BMC and SACHET alerts.

## Next steps (phase 2)
- Draw real ward polygons from GeoJSON instead of circles.
- Replace the assumed values in `maharashtra_cities.json` with municipal data, and add river levels.
- Show official alerts from the NDMA SACHET feed on the map.
- Connect an IoT rain gauge (ESP32) that posts readings to a new `/api/gauge` endpoint.

Data: rain and tide from [Open-Meteo](https://open-meteo.com) (CC BY 4.0); map © OpenStreetMap contributors.
