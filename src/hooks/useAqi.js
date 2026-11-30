import { useState, useEffect, useCallback } from 'react';
import { base44 } from '@/api/base44Client';

/**
 * useAqi — fetches real-time air quality data for the user's location.
 *
 * Uses browser geolocation (or stored lat/lon) to call the OpenWeatherMap
 * Air Pollution API. Returns AQI index (1-5), PM2.5, PM10, NO2, and a
 * display badge descriptor.
 *
 * Falls back gracefully: if geolocation is denied or the API fails,
 * returns nulls and does not block the analysis flow.
 *
 * Uses the server-side `get-aqi` backend function so the OpenWeatherMap API key
 * never reaches the browser.
 */

const AQI_LABELS = {
  1: { label: 'Good Air', color: 'green' },
  2: { label: 'Good Air', color: 'green' },
  3: { label: 'Moderate', color: 'yellow' },
  4: { label: 'Poor Air — Barrier protection recommended', color: 'red' },
  5: { label: 'Poor Air — Barrier protection recommended', color: 'red' },
};

export function useAqi(storedLatLon = null) {
  const [aqiData, setAqiData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const fetchAqi = useCallback(async (lat, lon) => {
    setLoading(true);
    try {
      const res = await base44.functions.invoke('get-aqi', { lat, lon });
      const data = res?.data ?? res;
      if (!data || data.aqi_index == null) throw new Error('No AQI data');
      const aqi_index = data.aqi_index;
      const badge = aqi_index ? AQI_LABELS[aqi_index] : null;
      const aqiData = { aqi_index, pm25: data.pm25, pm10: data.pm10, no2: data.no2, badge };
      setAqiData(aqiData);
      setError(null);
      return aqiData;
    } catch (e) {
      // Graceful fallback — set nulls, don't block analysis
      setAqiData(null);
      setError(e.message);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchFromGeolocation = useCallback(async () => {
    // Use stored lat/lon if available (from onboarding) — don't re-prompt
    if (storedLatLon?.lat && storedLatLon?.lon) {
      return fetchAqi(storedLatLon.lat, storedLatLon.lon);
    }

    if (!navigator.geolocation) {
      // Fallback: try IP-based estimation
      return fetchFromIP();
    }

    return new Promise((resolve) => {
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          const data = await fetchAqi(pos.coords.latitude, pos.coords.longitude);
          resolve(data);
        },
        async () => {
          // Permission denied — fall back to IP-based city estimation
          const data = await fetchFromIP();
          resolve(data);
        },
        { timeout: 8000, maximumAge: 600000 }
      );
    });
  }, [storedLatLon, fetchAqi]);

  const fetchFromIP = useCallback(async () => {
    try {
      const res = await fetch('https://ipapi.co/json/');
      if (!res.ok) throw new Error('IP geolocation failed');
      const json = await res.json();
      if (json.latitude && json.longitude) {
        return fetchAqi(json.latitude, json.longitude);
      }
    } catch (e) {
      // Silent fallback
    }
    setAqiData(null);
    return null;
  }, [fetchAqi]);

  return { aqiData, loading, error, fetchAqi: fetchFromGeolocation };
}