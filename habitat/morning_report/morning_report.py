#!/usr/bin/env python3
"""Send the morning report to Telegram. Use --dry-run to print it instead."""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

GRAMS_PER_OUNCE = 31.1034768
MENU_FILE = Path(__file__).with_name("menu.json")
PRAYER_DISTRICT = "17866"  # Başakşehir, from https://ezanvakti.emushaf.net/ilceler/539
PRAYER_LOCATION = {"latitude": 41.106, "longitude": 28.791}
RETRY_DELAYS = (10, 30, 60)  # seconds; covers a short internet drop

# https://open-meteo.com/en/docs (WMO weather codes)
WEATHER = {
    0: "☀️ clear", 1: "🌤️ mostly clear", 2: "⛅ partly cloudy", 3: "☁️ overcast",
    45: "🌫️ foggy", 48: "🌫️ freezing fog",
    51: "🌦️ light drizzle", 53: "🌦️ drizzle", 55: "🌦️ heavy drizzle",
    56: "🌧️ freezing drizzle", 57: "🌧️ freezing drizzle",
    61: "🌧️ light rain", 63: "🌧️ rainy", 65: "🌧️ heavy rain",
    66: "🌧️ freezing rain", 67: "🌧️ freezing rain",
    71: "🌨️ light snow", 73: "🌨️ snowy", 75: "❄️ heavy snow", 77: "🌨️ snow grains",
    80: "🌦️ light showers", 81: "🌧️ showers", 82: "⛈️ heavy showers",
    85: "🌨️ snow showers", 86: "❄️ heavy snow showers",
    95: "⛈️ thunderstorms", 96: "⛈️ thunderstorms with hail", 99: "⛈️ thunderstorms with hail",
}


def request_json(url, data=None):
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "morning-report/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def with_retries(action):
    for delay in (*RETRY_DELAYS, None):
        try:
            return action()
        except Exception as error:
            rejected = isinstance(error, urllib.error.HTTPError) and error.code in (400, 401, 403, 404)
            if delay is None or rejected:
                raise
            time.sleep(delay)


def ordinal(day):
    if 11 <= day <= 13:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


def hijri_date(today):
    url = f"https://api.aladhan.com/v1/gToH/{today:%d-%m-%Y}?calendarMethod=DIYANET"
    hijri = request_json(url)["data"]["hijri"]
    return f"{int(hijri['day'])} {hijri['month']['en']} {hijri['year']}"


def feel(high):
    for limit, word in ((5, "very cold"), (12, "cold"), (18, "cool"), (25, "mild"), (31, "warm")):
        if high < limit:
            return word
    return "hot"


def weather(city):
    query = urllib.parse.urlencode({"name": city, "countryCode": "TR", "count": 1})
    place = request_json(f"https://geocoding-api.open-meteo.com/v1/search?{query}")["results"][0]
    query = urllib.parse.urlencode({
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "Europe/Istanbul",
        "forecast_days": 1,
    })
    day = request_json(f"https://api.open-meteo.com/v1/forecast?{query}")["daily"]
    high, low = day["temperature_2m_max"][0], day["temperature_2m_min"][0]
    sky = WEATHER.get(day["weather_code"][0], "🌡️ mixed")
    icon, description = sky.split(" ", 1)
    return (
        f"{icon} Weather in {place['name']}: {feel(high)}, {description}\n"
        f"Highest {high:.0f}°C, lowest {low:.0f}°C, "
        f"rain chance {day['precipitation_probability_max'][0]:.0f}%"
    )


def market_rates():
    """Live Turkish market selling prices."""
    data = request_json("https://finans.truncgil.com/v4/today.json")
    updated = datetime.strptime(data["Update_Date"], "%Y-%m-%d %H:%M:%S")
    if datetime.now() - updated > timedelta(days=3):
        raise ValueError(f"rates are stale, last updated {updated}")
    return [float(data[code]["Selling"]) for code in ("USD", "EUR", "GRA")]


def world_rates():
    """Fallback: daily mid-market rates, and gram gold worked out from the ounce price."""
    rates = request_json("https://open.er-api.com/v6/latest/USD")["rates"]
    ounce = request_json("https://api.gold-api.com/price/XAU")["price"]
    usd = rates["TRY"]
    return [usd, usd / rates["EUR"], ounce / GRAMS_PER_OUNCE * usd]


def money():
    for source in (market_rates, world_rates):
        try:
            usd, eur, gold = source()
            if min(usd, eur, gold) <= 0:
                raise ValueError("got a zero price")
            break
        except Exception as error:
            print(f"{source.__name__} failed: {error!r}", file=sys.stderr)
    else:
        raise RuntimeError("no source for rates")
    return f"💵 USD: {usd:,.2f} TRY\n💶 EUR: {eur:,.2f} TRY\n🥇 Gram gold: {gold:,.2f} TRY"


def diyanet_times(today):
    """Diyanet's published times for the district."""
    days = request_json(f"https://ezanvakti.emushaf.net/vakitler/{PRAYER_DISTRICT}")
    day = next(d for d in days if d["MiladiTarihKisa"] == f"{today:%d.%m.%Y}")
    return [day[key] for key in ("Imsak", "Gunes", "Ogle", "Ikindi", "Aksam", "Yatsi")]


def calculated_times(today):
    """Fallback: calculated with Diyanet's method, within a minute or two of the published times."""
    query = urllib.parse.urlencode({**PRAYER_LOCATION, "method": 13, "timezonestring": "Europe/Istanbul"})
    times = request_json(f"https://api.aladhan.com/v1/timings/{today:%d-%m-%Y}?{query}")["data"]["timings"]
    # Aladhan's own "Imsak" is 10 minutes before Fajr; Diyanet's imsak is Fajr.
    return [times[key] for key in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")]


def prayer_times(today):
    for source in (diyanet_times, calculated_times):
        try:
            times = source(today)
            break
        except Exception as error:
            print(f"{source.__name__} failed: {error!r}", file=sys.stderr)
    else:
        raise RuntimeError("no source for prayer times")
    names = ("İmsak", "Güneş", "Öğle", "İkindi", "Akşam", "Yatsı")
    return "🕌 Prayer times in Başakşehir\n" + "\n".join(f"{n}: {t}" for n, t in zip(names, times))


def menu(today):
    """Today's meals, or None when the menu doesn't cover the date."""
    day = json.loads(MENU_FILE.read_text(encoding="utf-8")).get(f"{today:%Y-%m-%d}")
    if day is None:
        print(f"no menu for {today:%Y-%m-%d}", file=sys.stderr)
        return None
    lines = ["🍽️ Today's menu"]
    for meal in ("breakfast", "dinner", "dessert"):
        if meal not in day:
            continue
        dish = day[meal]
        time_needed = "ready from yesterday" if dish.get("leftover") else f"{dish['minutes']} min"
        lines.append(f"{meal.capitalize()}: {dish['name']} ({time_needed})")
        if dish.get("sides"):
            lines.append(f"Sides: {', '.join(dish['sides'])}")
    return "\n".join(lines)


def section(name, action, fallback):
    """One broken source must not stop the rest of the report."""
    try:
        return with_retries(action)
    except Exception as error:
        print(f"{name} failed: {error!r}", file=sys.stderr)
        return fallback


def build_report(city):
    today = datetime.now()
    hijri = section("hijri date", lambda: hijri_date(today), None)
    date = f"{ordinal(today.day)} of {today:%B %Y}" + (f", {hijri}" if hijri else "")
    parts = (
        f"Good morning, Today is {date}",
        section("weather", lambda: weather(city), "🌡️ Weather is unavailable today"),
        section("prayer times", lambda: prayer_times(today), "🕌 Prayer times are unavailable today"),
        section("rates", money, "💵 Exchange rates are unavailable today"),
        section("menu", lambda: menu(today), "🍽️ Menu is unavailable today"),
    )
    return "\n\n".join(part for part in parts if part)


def send(text):
    secrets = Path(os.environ["CREDENTIALS_DIRECTORY"])
    token = (secrets / "token").read_text().strip()
    chat_id = (secrets / "chat_id").read_text().strip()
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    with_retries(lambda: request_json(f"https://api.telegram.org/bot{token}/sendMessage", data))


def main():
    report = build_report(os.environ["REPORT_CITY"])
    if "--dry-run" in sys.argv[1:]:
        print(report)
        return
    try:
        send(report)
    except urllib.error.HTTPError as error:
        sys.exit(f"Telegram refused the message: {error.read().decode(errors='replace')}")


if __name__ == "__main__":
    main()
