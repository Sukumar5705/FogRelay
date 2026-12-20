# FogRelay · direct Flask edition
Start your existing backend from its folder with python app.py. Verify http://127.0.0.1:5000/api/health. Use Node 22.12+ or 24. Open the extracted frontend folder in a separate terminal and run npm ci then npm run dev, or double-click start.cmd on Windows. Visit the printed Vite URL. Replace the old frontend directory rather than merging. For deployment build with npm run build and reverse proxy /api to Flask. Do not expose the shared unauthenticated saved list or Flask debugger publicly.

The default demo uses CNB → NDLS on 16 Dec 2026, trains 15206 and 12419. Edit journey → Simulate delays → 100 minutes incoming → submit. Overrides shift the historical interval without changing its width. Recovery starts one minute before the earliest estimated arrival. Refresh reassesses stored inputs. Saved records share your Flask storage. Old browser bookmarks stay in the original browser. Older API records without planner data support refresh, alerts and deletion, but need recreating for editing.

## Optional current weather
The supplied app.py has no weather endpoint. To enable current context, paste this above its final main guard and restart Flask.

```python
@app.get("/api/weather/<station_code>")
def station_weather_api(station_code):
    try:
        return jsonify(engine.get_station_weather(station_code.upper()))
    except Exception:
        app.logger.exception("Weather lookup failed")
        return jsonify(available=False)
```

Create .env.local beside package.json containing VITE_WEATHER=true and restart Vite. Current weather is independent of historical replay. No live railway updates, automatic scheduler or seat availability checks.

Dependencies include React, Vite, Manrope via Fontsource and Lucide. Retain original dataset and tooling credits in the submission.

## Station picker
The bundled directory uses station codes from the supplied stations.csv, with station names adapted from DataMeet Indian Railways by Sanjay and Sajjad (CC0, https://github.com/datameet/railways) and selected display aliases. Names may be historical. Unmatched codes remain searchable. Refresh stations.json and initial replay dates when changing datasets. Train availability and transfer allowances come from Flask. Search direct departures through the following day. Select a suggestion by tapping it or using arrow keys and Enter.

## Production deployment
Deploy this frontend folder as a Vite project on Vercel or Netlify. Build command: npm run build. Output: dist. Use Node 24. Set VITE_API_BASE_URL to your publicly reachable HTTPS Flask origin (without /api), then build/redeploy. Configure Flask CORS to allow your deployed frontend origin. Alternatively leave the variable blank and reverse-proxy /api to Flask on the same origin. A hosted frontend cannot use your local localhost backend. The backend and railway data must be deployed separately. This package retains the existing planner; the new monitoring dashboard is not included.
