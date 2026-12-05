from __future__ import annotations

import httpx

from ..model import Weather

API_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes, as used by Open-Meteo.
_WMO = {
    0: "Clear",
    1: "Mostly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Freezing fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Thunderstorm with hail",
}


def describe(code: int) -> str:
    return _WMO.get(code, "")


def parse_weather(data: dict, units: str) -> Weather:
    current = data["current"]
    daily = data["daily"]
    rain = daily.get("precipitation_probability_max", [None])[0]
    return Weather(
        temperature=current["temperature_2m"],
        feels_like=current["apparent_temperature"],
        description=describe(current["weather_code"]),
        high=daily["temperature_2m_max"][0],
        low=daily["temperature_2m_min"][0],
        rain_chance=None if rain is None else int(rain),
        unit="F" if units == "imperial" else "C",
    )


def fetch_weather(latitude: float, longitude: float, timezone: str, units: str, client: httpx.Client) -> Weather:
    response = client.get(
        API_URL,
        params={
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "temperature_unit": "fahrenheit" if units == "imperial" else "celsius",
            "timezone": timezone,
            "forecast_days": 1,
        },
    )
    response.raise_for_status()
    return parse_weather(response.json(), units)
