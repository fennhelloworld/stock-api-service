# 📈 AI Stock Analysis API

> Real-time A-share stock data, technical analysis, AI sector bubble detection & buy/sell recommendations — built for the **RapidAPI** marketplace.

## Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/` | GET | API info & available endpoints |
| `/health` | GET | Health check with data source status |
| `/api/v1/stock/{code}` | GET | Real-time A-stock quote |
| `/api/v1/stock/{code}/history` | GET | Historical OHLCV data (charting) |
| `/api/v1/stock/{code}/analysis` | GET | RSI, MACD, Bollinger, SMA, volatility |
| `/api/v1/market/overview` | GET | Market indices (上证/深证/创业板) |
| `/api/v1/sector/{name}` | GET | Sector stocks scan with signals |
| `/api/v1/ai/scan` | GET | AI sector bubble detection |
| `/api/v1/ai/recommend` | GET | AI stock recommendations |

### Sectors Available
`bank`, `realestate`, `liquor`, `newenergy`, `semiconductor`, `medicine`, `automobile`, `ai`, `internet`, `steel`

## Quick Start (Local)

```bash
# Install dependencies
pip install -r requirements.txt

# Run the server
uvicorn main:app --reload --port 8000

# Or use Make
make install
make run
```

Open interactive Swagger docs: http://localhost:8000/docs

## Testing

```bash
# Verify app imports
make test

# Test all endpoints (requires server running)
make test-endpoints
```

## Docker

```bash
docker build -t stock-api .
docker run -p 8000:8000 stock-api
```

## Deploy to Render.com

### Option 1: render.yaml (recommended)

1. Push this repo to GitHub
2. Go to [Render Dashboard](https://dashboard.render.com)
3. Click **"New" → "Web Service"**
4. Connect your GitHub repo
5. Render auto-detects `render.yaml` — click **"Apply"**
6. Your API is live at `https://your-service.onrender.com`

### Option 2: Manual setup

| Setting | Value |
|---|---|
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Health Check | `/health` |

## Publish on RapidAPI

### Step 1: Deploy Your API
Deploy to Render.com (free tier works) and confirm your API is publicly accessible.

### Step 2: Create a RapidAPI Provider Account
1. Go to [https://provider.rapidapi.com](https://provider.rapidapi.com)
2. Sign up / log in
3. Click **"Add New API"**

### Step 3: Configure the API

| Field | Value |
|---|---|
| API Name | AI Stock Analysis API |
| Short Description | Real-time A-share quotes, technical analysis & AI recommendations |
| Category | Finance |
| Base URL | `https://your-service.onrender.com` |

### Step 4: Define Endpoints in RapidAPI

Map each endpoint in the RapidAPI provider dashboard:

| RapidAPI Endpoint | Path | Parameters |
|---|---|---|
| Stock Quote | `/api/v1/stock/{code}` | `code` (path) |
| Stock History | `/api/v1/stock/{code}/history` | `code` (path), `days` (query) |
| Technical Analysis | `/api/v1/stock/{code}/analysis` | `code` (path), `days` (query) |
| Market Overview | `/api/v1/market/overview` | — |
| Sector Scan | `/api/v1/sector/{name}` | `name` (path) |
| AI Sector Scan | `/api/v1/ai/scan` | — |
| AI Recommendations | `/api/v1/ai/recommend` | `limit` (query), `direction` (query) |

For each endpoint, define:
- **Path parameters** (e.g., `code`, `name`)
- **Query parameters** (e.g., `days`, `limit`, `direction`)
- **Response schema** (auto-documented via FastAPI's OpenAPI at `/docs`)

### Step 5: Set Pricing

Recommended pricing tiers for the Finance category:

| Plan | Price | Requests/month |
|---|---|---|
| Basic | Free | 100 |
| Pro | $9.99 | 5,000 |
| Ultra | $29.99 | 25,000 |
| Mega | $99.99 | Unlimited |

### Step 6: Test & Publish

1. Test all endpoints in the RapidAPI dashboard
2. Write clear endpoint descriptions
3. Add example requests/responses (FastAPI generates these automatically)
4. Click **"Publish"** — your API goes live on the marketplace! 🎉

## Architecture

```
Request → FastAPI → mootdx (通达信 TDX) → A-stock Exchange
                ↓
         pandas + numpy → Technical Indicators (RSI, MACD, Bollinger)
                ↓
         AI Analysis Engine → JSON Response
```

## Features

- ✅ **Real-time data** via mootdx (通达信 protocol)
- ✅ **Technical analysis** — RSI, MACD, Bollinger Bands, SMA, volatility
- ✅ **AI sector bubble detection** — scans 10 sectors for overheating/oversold signals
- ✅ **AI recommendations** — buy/sell/hold with confidence scores
- ✅ **Rate limiting** — 100 req/min default, per-endpoint limits
- ✅ **Swagger docs** — auto-generated at `/docs`
- ✅ **CORS enabled** — works with any frontend
- ✅ **Error handling** — proper HTTP status codes and error responses
- ✅ **Docker support** — containerized deployment
- ✅ **Render.com ready** — `render.yaml` included

## Tech Stack

- **FastAPI** — high-performance async API framework
- **mootdx** — 通达信数据接口 (A-stock real-time & historical data)
- **pandas** / **numpy** — data manipulation & calculations
- **slowapi** — rate limiting middleware
- **uvicorn** — ASGI server
- **Docker** — containerized deployment

## Security Notes

- 🔒 No API keys are hardcoded — RapidAPI handles authentication via `X-RapidAPI-Key` header
- 🛡️ Rate limiting is enforced server-side (slowapi) + RapidAPI infrastructure
- 📊 Market data is fetched on-demand (no persistent storage)
- 🔄 mootdx connections are lazily initialized and reused

## License

MIT
