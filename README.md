# Milewise

A Django fuel planner for US road trips. Enter two postal cities, compare fuel strategies, and explore the driving route and recommended purchases on a Leaflet map.

**Stack** · Python 3.13 · Django 6.1.4 · OSRM · Leaflet · Swagger UI

## Quick start

Install **Python 3.13** and Git. Clone the public repository, then run one command from the project folder. No manual CSV setup, highway download, API key or database is required for the demo.

```sh
git clone https://github.com/sheerazpaul/Milewise.git
cd Milewise
```

**Windows (PowerShell)**

```powershell
py -3.13 start.py
```

**macOS or Linux**

```sh
python3.13 start.py
```

The launcher creates a local `.venv`, installs the pinned dependencies, builds the station catalog locally and starts Django. Keep the terminal open. If port 8000 is busy, add `--port 8001` and use that port in the links below. Stop with Ctrl+C.

1. Open [Milewise](http://127.0.0.1:8000/) and click **Plan trip** for Oklahoma City to Chicago.
2. Select a purchase to see its marker, or switch to **Lowest fuel cost** to compare plans.
3. Open [Swagger UI](http://127.0.0.1:8000/docs/) and use **Try it out** to send a request. The [OpenAPI schema](http://127.0.0.1:8000/openapi.json) is also available.

**Demo data** — The bundled [sample CSV](planner/sample.csv) contains fictional stations and prices for demonstration. The API returns `sample_data: true` and the map labels the estimate. The driving route comes from OSRM. The demo uses the same importer, optimizer and range checks as the assessment dataset. Coverage is limited, so some routes may have gaps exceeding 500 miles. Internet access is needed for dependency installation, live routing, map tiles and browser libraries.

### Using the original assessment data

The private assessment file is excluded from Git. To evaluate the original data, place it at `data/fuel-prices-for-be-assessment.csv` and run the same launcher again. It automatically chooses the original file instead of the demo. Check for `sample_data: false`. The two datasets are never mixed.

The optional `python -m planner.fetch_exits` command downloads a large pinned [Travel Mapping archive](https://github.com/TravelMapping/HighwayData/tree/c7b9dc597ede04da2da06d23d8af43fa25f879cb) for improved interstate exit estimates. Run it with the virtual environment's Python only if you want this extra precision with the original CSV, then restart the launcher. Without it, the planner uses city estimates and any local overrides. Prices, stop counts and totals can differ from the full-data examples below.

### Manual setup and Docker

If you prefer to manage your own Python environment, run the following in an activated Python 3.13 virtual environment.

```sh
python -m pip install -r requirements.txt
python -m planner.catalog
python manage.py runserver 127.0.0.1:8000 --noreload
```

For Docker, the default image includes the demo. To use the original CSV, add a volume mount for your local `data` directory at `/app/data`.

```sh
docker build -t milewise .
docker run --rm -p 127.0.0.1:8000:8000 milewise
```

## HTTP contract

```http
POST /api/v1/route/
Content-Type: application/json

{"start":"Oklahoma City, OK","finish":"Chicago, IL","mode":"practical"}
```

Use two distinct US postal cities with a state abbreviation or DC. Names are case insensitive. Street addresses and international endpoints are unsupported. Only the two locations are required.

### Starting fuel

When no CSV station is within 15 miles, the planner assumes the driver can obtain fuel before departure. It uses the median of unique station prices in the departure state, falling back to the national median if that state has no usable prices. Supply an actual USD price per gallon to override the estimate or the local offer. Use a positive decimal below 1,000 with up to eight decimal places.

```json
{"start":"Los Angeles, CA","finish":"New York, NY","departure_price_usd":"4.20"}
```

The optimizer prices only the gallons required by its plan. The starting amount counts against the same 50-gallon capacity and is included once in the total. It can cover an entire short trip. No fictitious station is added to the map. To replay the plan, prepend non-null `starting_fuel` to `fuel_stops`. The first station or destination must be reachable within 500 miles. These estimates assume no reserve.

Import [the Postman collection](Milewise.postman_collection.json) and run in order with a delay of at least 1,100 ms for the public demo router. Change `baseUrl` to target another server.

| Response field | Meaning |
| --- | --- |
| `distance_miles`, `gallons` | OSRM driving distance and modeled fuel consumption |
| `total_cost_usd`, `minimum_cost_usd`, `premium_usd` | Decimal strings for the selected cost, cheapest feasible cost and difference |
| `starting_fuel` | Pre-trip gallons, price, source, cost and first leg, or null for a listed departure station |
| `fuel_stops` | CSV purchases in travel order, possibly empty. Each has an OPIS ID, address, price, position, precision, offset, gallons and expense |
| `next_leg_miles`, `range_after_miles`, `arrival_range_miles` | Per purchase, the distance to the next purchase or finish, departure range and remaining range on arrival |
| `geometry`, `map_url` | GeoJSON LineString in longitude, latitude order and interactive map link |
| `routing_cache_hit`, `plan_cache_hit` | Whether routing and full planning work were reused |
| `assumptions`, `sample_data` | Modeling limits and sample-file flag |

Errors use `{"error":"message"}`. The API returns 400 for invalid input or disconnected locations, 405 for unsupported methods, 413 above 4 KiB, 415 for non-JSON requests, 422 for infeasible gaps and 503 for unavailable routing or catalog data. An expired map returns 404.

## How planning works

1. **Prepare the catalog.** Trim the CSV, filter invalid prices and unknown places, and retain the lowest eligible retail price per OPIS ID. The file has no fuel grade, so prices are treated as comparable. The original assessment's 8,151 rows yielded 6,626 stations, 905 duplicate rows and 620 unmatched or invalid rows.
2. **Estimate locations.** An optional `data/coordinates.json` maps OPIS ID strings to numeric `[longitude, latitude]` pairs. Reviewed overrides take precedence. Otherwise use a unique state, interstate and exit match within 15 miles of the postal city. This produced 2,982 exit estimates. The remaining 3,644 use median [ZIP coordinates](https://pypi.org/project/zipcodes/). Exit markers identify interchanges. Neither estimate verifies the pump location.
3. **Request one route.** Local city lookup avoids geocoding calls. One OSRM driving request supplies the full line and road distance. A half-degree spatial grid narrows the search. Match stations against short chords, accumulate progress along the underlying geometry and scale to OSRM mileage. A station within 15 miles supplies a departure price at mile zero. Other candidates must be within five miles of the line.
4. **Minimize cost.** Price fuel from mile zero with a 50-gallon tank at 10 MPG. Sort by mile, keep the cheapest coincident offer and find the next strictly cheaper station with a monotonic stack. Treat the destination as free. If a cheaper price is reachable, buying more than needed to reach it wastes money. Otherwise filling up displaces equal or more expensive purchases. Carry unused fuel forward. This is exact for divisible fuel on the fixed projected route and takes O(n log n) including sorting.
5. **Reduce stops.** Set `mode` to `cheapest` for the exact solution. Default `practical` tries removing one selected purchase at a time and reoptimizing the remaining stops. An increase must reduce the number of purchases below five gallons after departure. Equal or cheaper alternatives may also remove stops. The total premium stays within $2 of the original optimum. This heuristic can retain a small purchase when coverage or price justifies it. It makes additional local passes without more routing calls.
6. **Verify the result.** Replay purchases in Decimal arithmetic. Every leg must be positive and at most the available range, which cannot exceed 500 miles. Arrival at the destination requires zero leftover fuel. Distance is rounded up to one millionth of a mile. Sum unrounded gallons times CSV prices and round once to cents, half up. Individually displayed costs can differ by a cent in aggregate.

**Scope** · Range checks apply to projected positions on the planned road line. They exclude station detours, exit direction, access roads and a safety reserve. A city departure assumes fuel is available before driving. This is an expense estimate. Truck restrictions, road closures, border crossings and pump availability need separate verification.

## Verification and timings

After the launcher has installed dependencies, run `.venv\Scripts\python manage.py test` on Windows or `.venv/bin/python manage.py test` on macOS/Linux. The offline suite uses mocks and temporary CSVs. It includes 150 seeded price sequences compared with an independent dynamic program, exact range and over-range tests, provider errors, projection, validation and cache behavior.

Run `python benchmark.py` from the activated virtual environment against a fresh local server in either mode. It sends HTTP requests, checks the map response, recomputes expense and replays every leg. The table uses the **original assessment CSV and optional highway files**. It records one uncached POST per route and the median of five subsequent full-plan hits on Windows with Python 3.13.7 and Django's development server. Timings include receiving JSON over loopback. Browser rendering and map tiles are excluded. The first route also loads the catalog.

| Route | Miles | Practical cost | CSV stops | Uncached | Cached median |
| --- | ---: | ---: | ---: | ---: | ---: |
| Oklahoma City → Chicago | 786.551 | $227.10 | 3 | 2,371.5 ms | 38.3 ms |
| Oklahoma City → Tulsa | 102.413 | $29.48 | 1 | 1,430.6 ms | 8.4 ms |
| Dallas → Denver | 796.486 | $217.43 | 3 | 4,719.2 ms | 34.4 ms |
| Oklahoma City → New York | 1,450.996 | $424.79 | 5 | 8,566.6 ms | 70.8 ms |
| Los Angeles → New York | 2,798.093 | $901.76 | 11 | 6,717.9 ms | 143.1 ms |
| Los Angeles → San Diego | 121.729 | $58.05 | 0 | 1,629.2 ms | 12.0 ms |

Counts include only CSV stops. Both Los Angeles estimates use the California CSV median of $4.769/gal. The New York trip includes $108.77 of starting fuel to reach the first stop at mile 228.084. Public router latency and routes vary.

On the Chicago route the minimum was $227.02 across five purchases. Spending eight cents more removed two visits.

## Operations and attribution

Django caches routing for one hour and plans and map links for 30 minutes in process memory. Eviction and restarts can invalidate links earlier. Switching strategy can reuse routing. Concurrent misses can each call OSRM. Use a shared cache for multiple workers, rate limiting and a dedicated router for sustained traffic. Configure `OSRM_URL`, `ALLOWED_HOSTS` and `DJANGO_SECRET_KEY` through the environment. Keep secrets and the assessment dataset out of version control.

The backend sends endpoint coordinates to [OSRM](https://project-osrm.org/). The browser loads Leaflet from unpkg, [USGS National Map](https://www.usgs.gov/faqs/what-are-base-map-services-or-urls-used-national-map) topographic tiles, OSRM route geometry with [OpenStreetMap contributor attribution](https://www.openstreetmap.org/copyright), and Swagger UI from jsDelivr on the docs page. Tile requests are separate from routing. Check provider terms and capacity before public deployment.
