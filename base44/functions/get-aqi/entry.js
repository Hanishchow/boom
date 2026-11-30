import { createClientFromRequest } from "npm:@base44/sdk";
import { secrets } from "base44:runtime";

// Server-side AQI lookup so the OpenWeatherMap API key never reaches the browser.
export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me().catch((e) => (e.status === 401 ? null : Promise.reject(e)));
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const { lat, lon } = await req.json().catch(() => ({}));
    if (lat == null || lon == null) {
      return Response.json({ error: 'lat and lon are required' }, { status: 400 });
    }

    const apiKey = secrets.get('OWM_API_KEY');
    if (!apiKey) {
      return Response.json({ error: 'AQI service not configured' }, { status: 503 });
    }

    const url = `https://api.openweathermap.org/data/2.5/air_pollution?lat=${lat}&lon=${lon}&appid=${apiKey}`;
    const res = await fetch(url, { signal: AbortSignal.timeout(10000) });
    if (!res.ok) return Response.json({ error: 'AQI fetch failed' }, { status: 502 });

    const json = await res.json();
    const item = json?.list?.[0];
    if (!item) return Response.json({ error: 'No AQI data' }, { status: 502 });

    return Response.json({
      aqi_index: item.main?.aqi ?? null,
      pm25: item.components?.pm2_5 ?? null,
      pm10: item.components?.pm10 ?? null,
      no2: item.components?.no2 ?? null
    });
  } catch (error) {
    return Response.json({ error: 'AQI lookup failed' }, { status: 500 });
  }
}