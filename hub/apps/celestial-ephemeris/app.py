"""Celestial Ephemeris (观星历): engraved astronomical almanac and 3D lunar orrery for Pixer Hub.

Pixer Hub port of examples/celestial.py. Designed for Pixer's 7.8" 1872x1404 IT8951 display
with firmware="partial" and dither="bayer": the left engraved celestial plate (3D shaded lunar
sphere, ecliptic compass, and real-time starfield) changes only on the hour, while
minute-to-minute updates (tabular clock, live sun position on the altitude curve, and solar
altitude readout) stay strictly inside the upper-right column so partial updates stay
flash-free and local.
"""

from __future__ import annotations

import functools
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple, Optional

import pixer
from PIL import Image, ImageDraw, ImageFont

SIZE = (1872, 1404)
WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
SYNODIC_MONTH = 29.530588853
SUNRISE_ALTITUDE_DEG = -0.833  # 34' atmospheric refraction + 16' solar semi-diameter
SOLAR_TERM_SNAP_DEG = 0.015  # ~22 min of solar motion, matching Meeus Ch. 25 accuracy

# Layout constants: left plate stays strictly inside x < 1080; right column starts at x = 1116.
PLATE_CX = 540
PLATE_CY = 670
SKY_RADIUS = 368
MOON_RADIUS = 216
RIGHT_X0 = 1116
RIGHT_X1 = 1800
RIGHT_W = RIGHT_X1 - RIGHT_X0

# Every label is ASCII plus "°" and "·", which Pillow's bundled fallback font also covers, so a
# machine with none of these fonts (such as the CI container) still renders without tofu.
SERIF_FONTS = (
    "/System/Library/Fonts/Supplemental/Baskerville.ttc",
    "/System/Library/Fonts/NewYork.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
)
DISPLAY_FONTS = (
    "/System/Library/Fonts/Supplemental/Bodoni 72.ttc",
    "/System/Library/Fonts/Supplemental/Baskerville.ttc",
    "/System/Library/Fonts/NewYork.ttf",
    "/System/Library/Fonts/Supplemental/Didot.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
)
MONO_FONTS = (
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/System/Library/Fonts/Courier.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
)


# ---------------------------------------------------------------------------
# 1. Immutable Domain Types & Boundary Validation
# ---------------------------------------------------------------------------


class Observer(NamedTuple):
    name: str
    lat: float
    lon: float


class SolarDay(NamedTuple):
    altitude_deg: float
    azimuth_deg: float
    sunrise: Optional[datetime]
    sunset: Optional[datetime]
    solar_noon: datetime
    daylight_minutes: float
    samples: tuple[tuple[float, float], ...]


class LunarState(NamedTuple):
    phase: float
    age_days: float
    illumination: float
    distance_km: float
    phase_name_en: str
    waxing: bool


class SolarTermState(NamedTuple):
    index: int
    current_en: str
    next_en: str
    days_to_next: int
    ecliptic_lon_deg: float


class DayPhase(NamedTuple):
    day: date
    phase: float
    illumination: float
    is_today: bool


class CelestialSnapshot(NamedTuple):
    moment: datetime
    julian_day: float
    observer: Observer
    solar: SolarDay
    lunar: LunarState
    term: SolarTermState
    week: tuple[DayPhase, ...]


def make_observer(name: str, lat: float, lon: float) -> Observer:
    """Validate geographic coordinates at the boundary and construct an Observer."""
    if not (isinstance(lat, (int, float)) and not isinstance(lat, bool) and math.isfinite(lat)):
        raise ValueError(f"latitude must be a finite number, got {lat!r}")
    if not (isinstance(lon, (int, float)) and not isinstance(lon, bool) and math.isfinite(lon)):
        raise ValueError(f"longitude must be a finite number, got {lon!r}")
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"latitude must be in [-90, 90], got {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"longitude must be in [-180, 180], got {lon}")
    cleaned = str(name).strip() or "OBSERVER"
    return Observer(cleaned, float(lat), float(lon))


# ---------------------------------------------------------------------------
# 2. Data-Driven Astronomical Tables & Meeus Ephemeris Engine
# ---------------------------------------------------------------------------


# The 24 Chinese solar terms by solar ecliptic longitude, with their English names.
SOLAR_TERMS: tuple[tuple[int, str], ...] = (
    (0, "Vernal Equinox"),
    (15, "Pure Brightness"),
    (30, "Grain Rain"),
    (45, "Start of Summer"),
    (60, "Grain Buds"),
    (75, "Grain in Ear"),
    (90, "Summer Solstice"),
    (105, "Minor Heat"),
    (120, "Major Heat"),
    (135, "Start of Autumn"),
    (150, "End of Heat"),
    (165, "White Dew"),
    (180, "Autumnal Equinox"),
    (195, "Cold Dew"),
    (210, "Frost's Descent"),
    (225, "Start of Winter"),
    (240, "Minor Snow"),
    (255, "Major Snow"),
    (270, "Winter Solstice"),
    (285, "Minor Cold"),
    (300, "Major Cold"),
    (315, "Start of Spring"),
    (330, "Rain Water"),
    (345, "Awakening of Insects"),
)

PHASE_NAMES: tuple[str, ...] = (
    "New Moon",
    "Waxing Crescent",
    "First Quarter",
    "Waxing Gibbous",
    "Full Moon",
    "Waning Gibbous",
    "Last Quarter",
    "Waning Crescent",
)

# Near-side lunar maria: (selenographic_lat_deg, lon_deg, rx_deg, ry_deg, tilt_deg, depth)
# Positive lon = lunar East (right side of near-side disk as seen from northern hemisphere).
LUNAR_MARIA: tuple[tuple[float, float, float, float, float, float], ...] = (
    # Oceanus Procellarum (western sprawling basaltic basin)
    (18.0, -52.0, 26.0, 34.0, -18.0, 0.42),
    (-4.0, -44.0, 22.0, 26.0, 12.0, 0.38),
    # Mare Imbrium (north-west great circular basin)
    (33.0, -17.0, 23.0, 21.0, -8.0, 0.48),
    # Sinus Iridum & Mare Frigoris (northern rim)
    (56.0, 4.0, 30.0, 7.5, 6.0, 0.34),
    # Mare Serenitatis (north-east circular basin)
    (27.0, 18.0, 16.0, 16.0, 5.0, 0.47),
    # Mare Tranquillitatis (central-east dark sea)
    (8.5, 31.0, 17.0, 14.0, -14.0, 0.50),
    # Mare Crisium (isolated oval sea near eastern limb)
    (17.0, 59.0, 11.5, 9.0, 10.0, 0.52),
    # Mare Fecunditatis (east-southeast)
    (-7.5, 51.0, 14.0, 16.0, -10.0, 0.42),
    # Mare Nectaris (south of Tranquillitatis)
    (-15.0, 34.5, 10.0, 10.0, 0.0, 0.44),
    # Mare Vaporum & Sinus Medii (central connector)
    (13.0, 4.0, 10.0, 8.0, 15.0, 0.34),
    # Mare Nubium (south-southwest)
    (-21.0, -16.5, 18.0, 13.0, 12.0, 0.40),
    # Mare Humorum (southwest compact basin)
    (-24.5, -38.5, 11.0, 10.0, -6.0, 0.45),
    # Mare Cognitum & Insularum
    (-6.0, -24.0, 13.0, 12.0, 18.0, 0.32),
)

# Bright ray craters & highland ejecta: (lat_deg, lon_deg, core_deg, ray_deg, brightness)
LUNAR_CRATERS: tuple[tuple[float, float, float, float, float], ...] = (
    (-43.3, -11.2, 4.2, 24.0, 0.24),  # Tycho
    (9.6, -20.1, 4.0, 16.0, 0.22),     # Copernicus
    (8.1, -38.0, 3.0, 11.0, 0.16),     # Kepler
    (23.7, -47.4, 2.8, 9.0, 0.20),     # Aristarchus
    (-18.5, 29.0, 3.2, 9.0, 0.12),     # Theophilus highland rim
)

# Bright real stars: (ra_hours, dec_deg, visual_magnitude)
BRIGHT_STARS: tuple[tuple[float, float, float], ...] = (
    (6.7525, -16.7161, -1.46),   # Sirius
    (6.3992, -52.6957, -0.74),   # Canopus
    (14.2610, 19.1824, -0.05),   # Arcturus
    (18.6156, 38.7837, 0.03),    # Vega
    (5.2782, 45.9980, 0.08),     # Capella
    (5.2423, -8.2016, 0.13),     # Rigel
    (7.6550, 5.2250, 0.34),      # Procyon
    (5.9195, 7.4071, 0.42),      # Betelgeuse
    (1.6286, -57.2367, 0.46),    # Achernar
    (19.8464, 8.8683, 0.76),     # Altair
    (4.5987, 16.5093, 0.86),     # Aldebaran
    (13.4199, -11.1613, 0.97),   # Spica
    (16.4901, -26.4320, 0.96),   # Antares
    (7.7553, 28.0262, 1.14),     # Pollux
    (22.9608, -29.6222, 1.16),   # Fomalhaut
    (20.6905, 45.2803, 1.25),    # Deneb
    (10.1395, 11.9672, 1.36),    # Regulus
    (6.9771, -28.9721, 1.50),    # Adhara
    (7.5767, 31.8883, 1.58),     # Castor
    (5.4189, 6.3497, 1.64),      # Bellatrix
    (5.4382, 28.6074, 1.65),     # Elnath
    (5.6036, -1.2019, 1.69),     # Alnilam (Orion belt)
    (5.6793, -1.9426, 1.77),     # Alnitak (Orion belt)
    (5.5334, -0.2991, 2.23),     # Mintaka (Orion belt)
    (5.7959, -9.6696, 2.09),     # Saiph
    (2.5303, 89.2641, 1.98),     # Polaris
    (11.0621, 61.7510, 1.79),    # Dubhe (Big Dipper)
    (11.0307, 56.3824, 2.37),    # Merak
    (11.8972, 53.6948, 2.44),    # Phecda
    (12.2570, 57.0326, 3.31),    # Megrez
    (12.9005, 55.9598, 1.77),    # Alioth
    (13.3988, 54.9254, 2.23),    # Mizar
    (13.7923, 49.3133, 1.86),    # Alkaid
    (0.1529, 59.1498, 2.27),     # Caph (Cassiopeia)
    (0.6751, 56.5373, 2.23),     # Schedar
    (0.9451, 60.7167, 2.47),     # Gamma Cas
    (1.4303, 60.2353, 2.68),     # Ruchbah
    (20.3705, 40.2567, 2.23),    # Sadr (Cygnus)
    (19.5120, 27.9597, 3.08),    # Albireo
    (20.7702, 33.9703, 2.48),    # Gienah Cygni
    (3.4054, 49.8612, 1.79),     # Mirfak
    (3.1361, 40.9556, 2.12),     # Algol
    (2.1196, 23.4624, 2.00),     # Hamal
    (17.5822, 12.5600, 2.07),    # Rasalhague
    (15.5781, 26.7147, 2.23),    # Alphecca
)


def julian_day(dt: datetime) -> float:
    """Julian Day (UTC) via Meeus Chapter 7. dt must be timezone-aware."""
    utc = dt.astimezone(timezone.utc)
    year, month = utc.year, utc.month
    if month <= 2:
        year -= 1
        month += 12
    a = year // 100
    b = 2 - a + a // 4
    day_frac = (
        utc.day
        + (utc.hour + (utc.minute + (utc.second + utc.microsecond / 1_000_000.0) / 60.0) / 60.0)
        / 24.0
    )
    return (
        math.floor(365.25 * (year + 4716))
        + math.floor(30.6001 * (month + 1))
        + day_frac
        + b
        - 1524.5
    )


def _solar_coords(jd: float) -> tuple[float, float, float]:
    """Return (apparent_ecliptic_lon_deg, right_ascension_rad, declination_rad)."""
    t = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360.0
    m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    center = (
        (1.914602 - t * (0.004817 + 0.000014 * t)) * math.sin(m)
        + (0.019993 - 0.000101 * t) * math.sin(2.0 * m)
        + 0.000289 * math.sin(3.0 * m)
    )
    true_lon = l0 + center
    omega = math.radians(125.04 - 1934.136 * t)
    apparent_lon = (true_lon - 0.00569 - 0.00478 * math.sin(omega)) % 360.0

    eps0 = 23.0 + (26.0 + (21.448 - t * (46.8150 + t * (0.00059 - 0.001813 * t))) / 60.0) / 60.0
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))
    lam = math.radians(apparent_lon)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(max(-1.0, min(1.0, math.sin(eps) * math.sin(lam))))
    return apparent_lon, ra, dec


def solar_ecliptic_longitude(jd: float) -> float:
    """Apparent geocentric solar ecliptic longitude in [0, 360) degrees."""
    return _solar_coords(jd)[0]


def greenwich_mean_sidereal_deg(jd: float) -> float:
    """Greenwich Mean Sidereal Time in [0, 360) degrees (Meeus Ch. 12)."""
    t = (jd - 2451545.0) / 36525.0
    return (
        280.46061837
        + 360.98564736629 * (jd - 2451545.0)
        + t * t * (0.000387933 - t / 38710000.0)
    ) % 360.0


def solar_altitude_azimuth(jd: float, lat: float, lon: float) -> tuple[float, float]:
    """Geometric solar (altitude_deg, azimuth_deg clockwise from North)."""
    _, ra, dec = _solar_coords(jd)
    gmst = greenwich_mean_sidereal_deg(jd)
    hour_angle = math.radians((gmst + lon - math.degrees(ra) + 180.0) % 360.0 - 180.0)
    lat_r = math.radians(lat)

    sin_alt = math.sin(lat_r) * math.sin(dec) + math.cos(lat_r) * math.cos(dec) * math.cos(hour_angle)
    alt = math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))

    y = -math.sin(hour_angle) * math.cos(dec)
    x = math.sin(dec) * math.cos(lat_r) - math.cos(dec) * math.sin(lat_r) * math.cos(hour_angle)
    az = math.degrees(math.atan2(y, x)) % 360.0
    return alt, az


def _bisect_solar_crossing(jd_a: float, jd_b: float, lat: float, lon: float) -> float:
    """Refine the instant solar altitude crosses SUNRISE_ALTITUDE_DEG."""
    fa = solar_altitude_azimuth(jd_a, lat, lon)[0] - SUNRISE_ALTITUDE_DEG
    lo, hi = jd_a, jd_b
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        fm = solar_altitude_azimuth(mid, lat, lon)[0] - SUNRISE_ALTITUDE_DEG
        if (fa <= 0.0 and fm <= 0.0) or (fa >= 0.0 and fm >= 0.0):
            lo, fa = mid, fm
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _refine_solar_noon(jd_lo: float, jd_hi: float, lat: float, lon: float) -> float:
    """Golden-section search for maximum solar altitude inside [jd_lo, jd_hi]."""
    phi = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = jd_lo, jd_hi
    c = b - phi * (b - a)
    d = a + phi * (b - a)
    fc = solar_altitude_azimuth(c, lat, lon)[0]
    fd = solar_altitude_azimuth(d, lat, lon)[0]
    for _ in range(18):
        if fc < fd:
            a, c, fc = c, d, fd
            d = a + phi * (b - a)
            fd = solar_altitude_azimuth(d, lat, lon)[0]
        else:
            b, d, fd = d, c, fc
            c = b - phi * (b - a)
            fc = solar_altitude_azimuth(c, lat, lon)[0]
    return 0.5 * (a + b)


def compute_solar_day(dt: datetime, observer: Observer) -> SolarDay:
    """Compute instantaneous solar position, 97 quarter-hour samples, sunrise, sunset, and noon."""
    moment = dt
    tz = moment.tzinfo or timezone.utc
    day_start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    jd_start = julian_day(day_start)

    samples: list[tuple[float, float]] = []
    jds: list[float] = []
    for step in range(97):
        hour = step * 0.25
        sample_jd = jd_start + hour / 24.0
        alt, _ = solar_altitude_azimuth(sample_jd, observer.lat, observer.lon)
        samples.append((hour, alt))
        jds.append(sample_jd)

    def _jd_to_local(target_jd: float) -> datetime:
        delta_s = (target_jd - jd_start) * 86400.0
        return (day_start + timedelta(seconds=delta_s)).astimezone(tz)

    sunrise_jd: Optional[float] = None
    sunset_jd: Optional[float] = None
    daylight_days = 0.0
    for i in range(96):
        a0 = samples[i][1] - SUNRISE_ALTITUDE_DEG
        a1 = samples[i + 1][1] - SUNRISE_ALTITUDE_DEG
        span = jds[i + 1] - jds[i]
        if a0 < 0.0 <= a1:
            cross = _bisect_solar_crossing(jds[i], jds[i + 1], observer.lat, observer.lon)
            if sunrise_jd is None:
                sunrise_jd = cross
            daylight_days += jds[i + 1] - cross
        elif a0 >= 0.0 > a1:
            cross = _bisect_solar_crossing(jds[i], jds[i + 1], observer.lat, observer.lon)
            sunset_jd = cross
            daylight_days += cross - jds[i]
        elif a0 >= 0.0 and a1 >= 0.0:
            daylight_days += span

    peak_idx = max(range(97), key=lambda idx: samples[idx][1])
    lo_idx = max(0, peak_idx - 1)
    hi_idx = min(96, peak_idx + 1)
    noon_jd = _refine_solar_noon(jds[lo_idx], jds[hi_idx], observer.lat, observer.lon)

    cur_alt, cur_az = solar_altitude_azimuth(julian_day(moment), observer.lat, observer.lon)
    sunrise = _jd_to_local(sunrise_jd) if sunrise_jd is not None else None
    sunset = _jd_to_local(sunset_jd) if sunset_jd is not None else None

    if sunrise is None and sunset is None:
        daylight_minutes = 1440.0 if samples[peak_idx][1] >= SUNRISE_ALTITUDE_DEG else 0.0
    else:
        daylight_minutes = max(0.0, min(1440.0, daylight_days * 1440.0))

    return SolarDay(
        altitude_deg=cur_alt,
        azimuth_deg=cur_az,
        sunrise=sunrise,
        sunset=sunset,
        solar_noon=_jd_to_local(noon_jd),
        daylight_minutes=daylight_minutes,
        samples=tuple(samples),
    )


def lunar_ephemeris(jd: float) -> LunarState:
    """Compute lunar phase, age, illuminated fraction, and Earth-Moon distance (Meeus Ch. 47-48)."""
    t = (jd - 2451545.0) / 36525.0
    t2 = t * t
    t3 = t2 * t
    t4 = t3 * t

    l_prime = 218.3164477 + 481267.88123421 * t - 0.0015786 * t2 + t3 / 538841.0 - t4 / 65194000.0
    d = math.radians(297.8501921 + 445267.1114034 * t - 0.0018819 * t2 + t3 / 545868.0 - t4 / 113065000.0)
    m = math.radians(357.5291092 + 35999.0502909 * t - 0.0001536 * t2 + t3 / 24490000.0)
    mp = math.radians(134.9633964 + 477198.8675055 * t + 0.0087414 * t2 + t3 / 69699.0 - t4 / 14712000.0)
    f = math.radians(93.2720950 + 483202.0175233 * t - 0.0036539 * t2 - t3 / 3526000.0 + t4 / 863310000.0)

    lon_corr = (
        6.288774 * math.sin(mp)
        + 1.274027 * math.sin(2.0 * d - mp)
        + 0.658314 * math.sin(2.0 * d)
        + 0.213618 * math.sin(2.0 * mp)
        - 0.185116 * math.sin(m)
        - 0.114332 * math.sin(2.0 * f)
        + 0.058793 * math.sin(2.0 * d - 2.0 * mp)
        + 0.057066 * math.sin(2.0 * d - m - mp)
        + 0.053322 * math.sin(2.0 * d + mp)
        + 0.045758 * math.sin(2.0 * d - m)
        - 0.040923 * math.sin(m - mp)
        - 0.034720 * math.sin(d)
        - 0.030383 * math.sin(m + mp)
        + 0.015327 * math.sin(2.0 * d - 2.0 * f)
        - 0.012528 * math.sin(mp + 2.0 * f)
        + 0.010980 * math.sin(mp - 2.0 * f)
    )
    lat_deg = (
        5.128122 * math.sin(f)
        + 0.280602 * math.sin(mp + f)
        + 0.277693 * math.sin(mp - f)
        + 0.173237 * math.sin(2.0 * d - f)
        + 0.055413 * math.sin(2.0 * d - mp + f)
        + 0.046271 * math.sin(2.0 * d - mp - f)
    )
    distance_km = (
        385000.56
        - 20905.355 * math.cos(mp)
        - 3699.111 * math.cos(2.0 * d - mp)
        - 2955.968 * math.cos(2.0 * d)
        - 569.925 * math.cos(2.0 * mp)
        + 48.888 * math.cos(m)
        - 3.149 * math.cos(2.0 * f)
        + 246.158 * math.cos(2.0 * d - 2.0 * mp)
        - 152.138 * math.cos(2.0 * d - m - mp)
        - 170.733 * math.cos(2.0 * d + mp)
        - 204.586 * math.cos(2.0 * d - m)
    )

    moon_lon = (l_prime + lon_corr) % 360.0
    sun_lon = solar_ecliptic_longitude(jd)
    elong_lon = (moon_lon - sun_lon) % 360.0
    phase = (elong_lon / 360.0) % 1.0
    age_days = phase * SYNODIC_MONTH

    # Geocentric angular elongation psi and selenocentric phase angle i (Meeus Eq. 48.2-48.3)
    cos_psi = max(-1.0, min(1.0, math.cos(math.radians(lat_deg)) * math.cos(math.radians(elong_lon))))
    psi = math.acos(cos_psi)
    sun_dist_km = 149597870.7
    phase_angle = math.atan2(sun_dist_km * math.sin(psi), distance_km - sun_dist_km * cos_psi)
    illumination = max(0.0, min(1.0, 0.5 * (1.0 + math.cos(phase_angle))))

    bucket = int(((phase + 0.0625) % 1.0) * 8.0) % 8
    return LunarState(
        phase=phase,
        age_days=age_days,
        illumination=illumination,
        distance_km=distance_km,
        phase_name_en=PHASE_NAMES[bucket],
        waxing=phase < 0.5,
    )


def solar_term_for(dt: datetime) -> SolarTermState:
    """Return current and next Chinese 24 solar terms with accurate days-to-next."""
    jd = julian_day(dt)
    lon = solar_ecliptic_longitude(jd)
    index = int(((lon + SOLAR_TERM_SNAP_DEG) % 360.0) // 15.0) % 24
    next_index = (index + 1) % 24
    target_lon = float(SOLAR_TERMS[next_index][0])

    # Estimate crossing of target_lon by secant/Newton refinement (solar motion ~0.9856 deg/day)
    rem_deg = (target_lon - lon) % 360.0
    if rem_deg > 350.0:
        rem_deg += 15.0 - 360.0
    est_jd = jd + max(0.0, rem_deg) / 0.985647
    for _ in range(4):
        cur_lon = solar_ecliptic_longitude(est_jd)
        err = (target_lon - cur_lon + 180.0) % 360.0 - 180.0
        est_jd += err / 0.985647
    days_to_next = max(1, int(math.ceil(est_jd - jd - 1e-6)))

    return SolarTermState(
        index=index,
        current_en=SOLAR_TERMS[index][1],
        next_en=SOLAR_TERMS[next_index][1],
        days_to_next=days_to_next,
        ecliptic_lon_deg=lon,
    )


def compute_snapshot(dt: datetime, observer: Observer) -> CelestialSnapshot:
    """Compute the full astronomical snapshot for a timestamp and observer."""
    moment = dt
    jd = julian_day(moment)
    solar = compute_solar_day(moment, observer)
    lunar = lunar_ephemeris(jd)
    term = solar_term_for(moment)

    noon_today = moment.replace(hour=12, minute=0, second=0, microsecond=0)
    week: list[DayPhase] = []
    for offset in range(-1, 6):
        sample_dt = noon_today + timedelta(days=offset)
        sample_lunar = lunar_ephemeris(julian_day(sample_dt))
        week.append(
            DayPhase(
                day=sample_dt.date(),
                phase=sample_lunar.phase,
                illumination=sample_lunar.illumination,
                is_today=(offset == 0),
            )
        )

    return CelestialSnapshot(
        moment=moment,
        julian_day=jd,
        observer=observer,
        solar=solar,
        lunar=lunar,
        term=term,
        week=tuple(week),
    )


def project_stars(jd: float, observer: Observer) -> list[tuple[float, float, float]]:
    """Project bright stars above the horizon onto unit-disc coordinates (ux, uy, mag).

    North is up (uy < 0), East is left (ux < 0, sky-chart convention), radius = 1 - alt/90.
    """
    lst_deg = (greenwich_mean_sidereal_deg(jd) + observer.lon) % 360.0
    lat_r = math.radians(observer.lat)
    sin_lat, cos_lat = math.sin(lat_r), math.cos(lat_r)

    visible: list[tuple[float, float, float]] = []
    for ra_h, dec_deg, mag in BRIGHT_STARS:
        dec_r = math.radians(dec_deg)
        ha_r = math.radians((lst_deg - ra_h * 15.0 + 180.0) % 360.0 - 180.0)
        sin_alt = sin_lat * math.sin(dec_r) + cos_lat * math.cos(dec_r) * math.cos(ha_r)
        if sin_alt <= 0.087:  # below ~5 deg altitude
            continue
        alt_deg = math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))
        y = -math.sin(ha_r) * math.cos(dec_r)
        x = math.sin(dec_r) * cos_lat - math.cos(dec_r) * sin_lat * math.cos(ha_r)
        az_r = math.atan2(y, x)
        radial = 1.0 - alt_deg / 90.0
        ux = -radial * math.sin(az_r)
        uy = -radial * math.cos(az_r)
        visible.append((ux, uy, mag))
    return visible


# ---------------------------------------------------------------------------
# 3. Museum-Grade Engraved Plate Renderer & 3D Lunar Sphere
# ---------------------------------------------------------------------------


def _first_font(candidates: tuple[str, ...]) -> Optional[str]:
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


class FontSet:
    """Editorial typography set with graceful fallbacks on macOS and Linux/Raspberry Pi."""

    def __init__(self) -> None:
        self._paths = {
            "serif": _first_font(SERIF_FONTS),
            "display": _first_font(DISPLAY_FONTS),
            "mono": _first_font(MONO_FONTS),
        }
        self._cache: dict[tuple[str, int], object] = {}

    def fit(self, role: str, size: int, text: str, max_width: float):
        """The role's face at size, shrunk until text fits max_width (English names vary in length)."""
        face = self.get(role, size)
        while size > 12 and face.getlength(text) > max_width:
            size -= 2
            face = self.get(role, size)
        return face

    def get(self, role: str, size: int):
        key = (role, size)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        path = self._paths.get(role)
        loaded = ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
        self._cache[key] = loaded
        return loaded


def _hash_noise(ix: int, iy: int, seed: int) -> float:
    n = (ix * 374761393 + iy * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def _value_noise_grid(size: int, freq: int, seed: int) -> list[float]:
    """Deterministic smooth 2D value noise evaluated on a size x size grid."""
    # Each lattice corner is shared by many pixels. Hash it once, then interpolate.
    step = freq / float(size)
    lattice_n = freq + 2
    lattice = [0.0] * (lattice_n * lattice_n)
    for iy in range(lattice_n):
        row = iy * lattice_n
        for ix in range(lattice_n):
            lattice[row + ix] = _hash_noise(ix, iy, seed)
    grid = [0.0] * (size * size)
    for y in range(size):
        fy = y * step
        iy = int(fy)
        ty = fy - iy
        sy = ty * ty * (3.0 - 2.0 * ty)
        row_off = y * size
        lat0 = iy * lattice_n
        lat1 = lat0 + lattice_n
        for x in range(size):
            fx = x * step
            ix = int(fx)
            tx = fx - ix
            sx = tx * tx * (3.0 - 2.0 * tx)
            v00 = lattice[lat0 + ix]
            v10 = lattice[lat0 + ix + 1]
            v01 = lattice[lat1 + ix]
            v11 = lattice[lat1 + ix + 1]
            top = v00 + (v10 - v00) * sx
            bot = v01 + (v11 - v01) * sx
            grid[row_off + x] = top + (bot - top) * sy
    return grid


@functools.lru_cache(maxsize=6)
def _lunar_albedo_map(radius: int) -> bytes:
    """Near-side lunar surface albedo (0..255) at diameter = 2 * radius.

    The map depends only on radius. The two radii this app draws are stored beside
    the code, so a fresh Hub worker does not rebuild the same pixels every minute.
    Other radii are computed at half resolution for large moons, then upscaled.
    """
    stored = Path(__file__).resolve().parent / f"moon-albedo-{radius}.png"
    if stored.is_file():
        with Image.open(stored) as image:
            gray = image.convert("L")
            if gray.size == (radius * 2, radius * 2):
                return gray.tobytes()
    full_dim = radius * 2
    work_dim = radius if radius >= 120 else full_dim
    half = work_dim * 0.5
    inv_half = 1.0 / half

    # Precompute 3D tangent frames for each mare on the unit lunar sphere
    maria_frames = []
    for lat_d, lon_d, rx_d, ry_d, tilt_d, depth in LUNAR_MARIA:
        lat_r, lon_r = math.radians(lat_d), math.radians(lon_d)
        cl, sl = math.cos(lat_r), math.sin(lat_r)
        co, so = math.cos(lon_r), math.sin(lon_r)
        mx, my, mz = cl * so, sl, cl * co
        # Tangent East and North vectors at (lat, lon)
        ex, ey, ez = co, 0.0, -so
        nx_v, ny_v, nz_v = -sl * so, cl, -sl * co
        ct, st = math.cos(math.radians(tilt_d)), math.sin(math.radians(tilt_d))
        ux, uy, uz = ex * ct + nx_v * st, ey * ct + ny_v * st, ez * ct + nz_v * st
        vx, vy, vz = -ex * st + nx_v * ct, -ey * st + ny_v * ct, -ez * st + nz_v * ct
        inv_rx = 1.0 / math.radians(rx_d)
        inv_ry = 1.0 / math.radians(ry_d)
        max_r = math.radians(max(rx_d, ry_d)) * 2.1
        maria_frames.append((mx, my, mz, ux, uy, uz, vx, vy, vz, inv_rx, inv_ry, depth, max_r))

    crater_frames = []
    for lat_d, lon_d, core_d, ray_d, bright in LUNAR_CRATERS:
        lat_r, lon_r = math.radians(lat_d), math.radians(lon_d)
        cx = math.cos(lat_r) * math.sin(lon_r)
        cy = math.sin(lat_r)
        cz = math.cos(lat_r) * math.cos(lon_r)
        crater_frames.append((cx, cy, cz, 1.0 / math.radians(core_d), 1.0 / math.radians(ray_d), bright))

    noise_lo = _value_noise_grid(work_dim, 6, 11)
    noise_mid = _value_noise_grid(work_dim, 15, 29)
    noise_hi = _value_noise_grid(work_dim, 35, 53)
    noise_fine = _value_noise_grid(work_dim, 69, 97)

    buf = bytearray(work_dim * work_dim)
    for py in range(work_dim):
        ny = (half - (py + 0.5)) * inv_half  # +ny = lunar North (top)
        ny2 = ny * ny
        row_off = py * work_dim
        for px in range(work_dim):
            nx = ((px + 0.5) - half) * inv_half  # +nx = lunar East (right)
            r2 = nx * nx + ny2
            if r2 >= 1.0:
                buf[row_off + px] = 200
                continue
            nz = math.sqrt(1.0 - r2)
            idx = row_off + px
            n_lo = noise_lo[idx]
            n_mid = noise_mid[idx]
            n_hi = noise_hi[idx]
            n_fine = noise_fine[idx]
            warp_u = (n_lo - 0.5) * 0.16 + (n_mid - 0.5) * 0.08 + (n_hi - 0.5) * 0.03
            warp_v = (n_mid - 0.5) * 0.14 - (n_lo - 0.5) * 0.09 + (n_hi - 0.5) * 0.03

            # Base lunar highland regolith albedo with fine cratered stipple
            albedo = (
                0.93
                + (n_lo - 0.5) * 0.09
                + (n_mid - 0.5) * 0.10
                + (n_hi - 0.5) * 0.09
                + (n_fine - 0.5) * 0.07
            )

            # Organic basaltic maria darkening tuned for high contrast on 16-level e-ink
            mare_dark = 0.0
            for mx, my, mz, ux, uy, uz, vx, vy, vz, inv_rx, inv_ry, depth, max_r in maria_frames:
                dx = nx - mx
                dy = ny - my
                if abs(dx) > max_r or abs(dy) > max_r:
                    continue
                dz = nz - mz
                du = (dx * ux + dy * uy + dz * uz + warp_u) * inv_rx
                dv = (dx * vx + dy * vy + dz * vz + warp_v) * inv_ry
                d2 = du * du + dv * dv
                if d2 < 3.0:
                    contrib = depth * math.exp(-1.32 * d2)
                    mare_dark = 1.0 - (1.0 - mare_dark) * (1.0 - contrib * 0.96)
            albedo -= min(0.62, mare_dark * 1.15) * (0.85 + 0.30 * n_mid)

            # Bright impact craters & radial ejecta rays
            for cx, cy, cz, inv_core, inv_ray, bright in crater_frames:
                dx = nx - cx
                dy = ny - cy
                dz = nz - cz
                d2 = dx * dx + dy * dy + dz * dz
                if d2 > 0.35:
                    continue
                dist = math.sqrt(d2)
                rc = dist * inv_core
                if rc < 2.5:
                    albedo += bright * 1.15 * math.exp(-rc * rc)
                rr = dist * inv_ray
                if rr < 1.9 and dist > 1e-4:
                    ang = math.atan2(dy, dx)
                    ray_wave = 0.5 + 0.5 * math.sin(ang * 7.0 + cx * 19.0) * math.cos(ang * 5.0 - cy * 13.0)
                    albedo += bright * 0.44 * ray_wave * math.exp(-1.55 * rr)

            buf[idx] = max(40, min(255, int(albedo * 255.0)))

    if work_dim == full_dim:
        return bytes(buf)
    img = Image.frombytes("L", (work_dim, work_dim), bytes(buf))
    return img.resize((full_dim, full_dim), Image.Resampling.BILINEAR).tobytes()


def render_moon_disc(
    phase: float,
    radius: int,
    *,
    southern: bool = False,
    bg_gray: int = 0,
) -> Image.Image:
    """Render a physically shaded 3D lunar sphere (Lommel-Seeliger + earthshine + maria).

    Returns an 'L' mode image of size (2 * radius, 2 * radius) blended cleanly onto bg_gray.
    """
    dim = radius * 2
    albedo_bytes = _lunar_albedo_map(radius)

    angle = 2.0 * math.pi * (phase % 1.0)
    sx = math.sin(angle)
    sz = -math.cos(angle)
    sy = -0.045  # subtle selenographic tilt for natural three-dimensionality
    if southern:
        sx = -sx
        sy = -sy

    inv_r = 1.0 / float(radius)
    edge_soft = 1.25 * inv_r
    rim_start = 1.0 - max(2.2 * inv_r, 0.012)
    half = radius
    out = bytearray([bg_gray]) * (dim * dim)
    sqrt = math.sqrt

    for py in range(dim):
        ny = (half - (py + 0.5)) * inv_r
        ny2 = ny * ny
        if ny2 >= (1.0 + edge_soft) ** 2:
            continue
        row_off = py * dim
        src_row_off = ((dim - 1 - py) if southern else py) * dim
        # Bounding x loop strictly inside the circle (+ anti-alias border)
        max_x_norm = sqrt(max(0.0, (1.0 + edge_soft) ** 2 - ny2))
        x_start = max(0, int(half - max_x_norm * radius - 1))
        x_end = min(dim, int(half + max_x_norm * radius + 2))
        sy_ny = sy * ny

        for px in range(x_start, x_end):
            nx = ((px + 0.5) - half) * inv_r
            r2 = nx * nx + ny2
            if r2 >= (1.0 + edge_soft) ** 2:
                continue

            if r2 <= 1.0:
                nz = sqrt(1.0 - r2)
                r = sqrt(r2)
                cov = 1.0 if r <= 1.0 - edge_soft else max(0.0, min(1.0, (1.0 - r) / edge_soft + 0.5))
            else:
                nz = 0.0
                r = sqrt(r2)
                cov = max(0.0, min(1.0, (1.0 - r) / edge_soft + 0.5))
                if cov <= 0.0:
                    continue

            src_px = (dim - 1 - px) if southern else px
            alb = albedo_bytes[src_row_off + src_px] * (1.0 / 255.0)
            mu0 = sx * nx + sy_ny + sz * nz

            # Visible slate-gray earthshine with maria relief so New Moon never vanishes into black
            earthshine = (0.09 + 0.21 * alb) * (0.55 + 0.45 * nz)
            if mu0 > 0.0:
                # Normalized Lommel-Seeliger (peaks at 1.0 when mu0 == nz) for full 16-level e-ink span
                lommel = (2.0 * mu0) / (mu0 + nz + 0.06)
                lit = (0.76 * lommel + 0.24 * mu0) * alb
                limb = 1.0 if nz > 0.12 else (0.82 + 0.18 * (nz / 0.12))
                lum = max(earthshine, earthshine * 0.45 + lit * limb * 1.06)
            else:
                lum = earthshine

            # Subtle engraved silver rim on the unlit limb so the sphere separates cleanly from the sky
            if r >= rim_start and lum < 0.46:
                rim_t = max(0.0, min(1.0, (r - rim_start) / max(1e-6, 1.0 - rim_start)))
                lum = max(lum, 0.28 + 0.20 * rim_t)

            mapped = max(0.0, min(1.0, lum)) ** 0.92
            gray = int(bg_gray + (255.0 - bg_gray) * mapped)
            if cov < 1.0:
                gray = int(bg_gray + (gray - bg_gray) * cov)
            out[row_off + px] = max(0, min(255, gray))

    return Image.frombytes("L", (dim, dim), bytes(out))


def _draw_aa_disc(image: Image.Image, cx: int, cy: int, radius: int, fill: int) -> None:
    """Draw an anti-aliased solid circle via 2x supersampled alpha mask."""
    pad = 4
    box = (radius + pad) * 2
    hi = Image.new("L", (box * 2, box * 2), 0)
    hi_draw = ImageDraw.Draw(hi)
    r2 = radius * 2
    c2 = box
    hi_draw.ellipse((c2 - r2, c2 - r2, c2 + r2, c2 + r2), fill=255)
    mask = hi.resize((box, box), Image.Resampling.LANCZOS)
    patch = Image.new("L", (box, box), fill)
    image.paste(patch, (cx - radius - pad, cy - radius - pad), mask)


def _draw_left_plate(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    plate_snap: CelestialSnapshot,
    fonts: FontSet,
) -> None:
    """Render the engraved left celestial instrument (hourly-stable, strictly x < 1080)."""
    cx, cy = PLATE_CX, PLATE_CY
    eyebrow_serif = fonts.get("serif", 21)
    eyebrow_mono = fonts.get("mono", 20)
    term_font = fonts.get("serif", 25)
    caption_title = fonts.get("serif", 24)
    caption_sub = fonts.get("serif", 20)

    # Top plate eyebrow (aligned with right column y=96 and hairline y=140)
    draw.text((74, 96), "CELESTIAL ALMANAC", font=eyebrow_serif, fill=85)
    doy = plate_snap.moment.timetuple().tm_yday
    draw.text((1006, 98), f"NO. {doy:03d} / {plate_snap.moment:%Y}", font=eyebrow_mono, fill=90, anchor="ra")
    draw.line((74, 140, 1006, 140), fill=190, width=1)

    # Engraved concentric ecliptic compass rings
    for r, outline, width in (
        (466, 25, 2),
        (456, 145, 1),
        (390, 135, 1),
        (382, 20, 2),
    ):
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=outline, width=width)

    # Radial degree & solar-term ticks around outer annular track (clear of inner labels)
    for deg in range(0, 360, 5):
        theta = -math.radians(deg)
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        if deg % 45 == 0:
            r_in, r_out, col, w = 454, 472, 0, 2
        elif deg % 15 == 0:
            r_in, r_out, col, w = 454, 466, 70, 1
        else:
            r_in, r_out, col, w = 458, 464, 155, 1
        draw.line(
            (cx + r_in * cos_t, cy + r_in * sin_t, cx + r_out * cos_t, cy + r_out * sin_t),
            fill=col,
            width=w,
        )

    # Ecliptic longitudes of the 8 principal solar terms around the annular compass band (R = 421);
    # their English names are too wide for the band.
    for deg in range(0, 360, 45):
        theta = -math.radians(deg)
        lx = cx + 421 * math.cos(theta)
        ly = cy + 421 * math.sin(theta)
        is_near = ((plate_snap.term.ecliptic_lon_deg - deg + 180.0) % 360.0 - 180.0)
        fill = 0 if abs(is_near) < 22.5 else 95
        draw.text((lx, ly), f"{deg}°", font=term_font, fill=fill, anchor="mm")

    # Current solar ecliptic longitude pointer on R = 461 track
    sun_theta = -math.radians(plate_snap.term.ecliptic_lon_deg)
    cos_s, sin_s = math.cos(sun_theta), math.sin(sun_theta)
    draw.line(
        (cx + 452 * cos_s, cy + 452 * sin_s, cx + 476 * cos_s, cy + 476 * sin_s),
        fill=0,
        width=2,
    )
    px, py = cx + 461 * cos_s, cy + 461 * sin_s
    draw.ellipse((px - 9, py - 9, px + 9, py + 9), fill=255)
    draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=0)

    # Deep obsidian circular sky aperture (true level-0 black for maximum e-ink contrast)
    _draw_aa_disc(image, cx, cy, SKY_RADIUS, fill=0)

    # Subtle engraved inner sky reticle & cardinal rim hairlines (clear of Moon)
    draw.ellipse((cx - 306, cy - 306, cx + 306, cy + 306), outline=52, width=1)
    for deg in range(0, 360, 15):
        theta = math.radians(deg)
        r_in = 344 if deg % 90 == 0 else (354 if deg % 45 == 0 else 360)
        col = 102 if deg % 90 == 0 else 64
        draw.line(
            (cx + r_in * math.cos(theta), cy + r_in * math.sin(theta),
             cx + 366 * math.cos(theta), cy + 366 * math.sin(theta)),
            fill=col,
            width=1,
        )

    # Real projected stars inside the annular sky margin (234 < r < 356)
    for ux, uy, mag in project_stars(plate_snap.julian_day, plate_snap.observer):
        sx = cx + ux * (SKY_RADIUS - 12)
        sy = cy + uy * (SKY_RADIUS - 12)
        dist = math.hypot(sx - cx, sy - cy)
        if not (MOON_RADIUS + 20 < dist < SKY_RADIUS - 12):
            continue
        if mag <= 0.6:
            draw.line((sx - 5, sy, sx + 5, sy), fill=235, width=1)
            draw.line((sx, sy - 5, sx, sy + 5), fill=235, width=1)
            draw.ellipse((sx - 2.4, sy - 2.4, sx + 2.4, sy + 2.4), fill=255)
        elif mag <= 1.5:
            draw.ellipse((sx - 2.1, sy - 2.1, sx + 2.1, sy + 2.1), fill=238)
        elif mag <= 2.3:
            draw.ellipse((sx - 1.5, sy - 1.5, sx + 1.5, sy + 1.5), fill=190)
        else:
            draw.ellipse((sx - 1.0, sy - 1.0, sx + 1.0, sy + 1.0), fill=150)

    # Physically shaded 3D lunar sphere centered in the sky aperture
    moon_img = render_moon_disc(
        plate_snap.lunar.phase,
        MOON_RADIUS,
        southern=(plate_snap.observer.lat < 0.0),
        bg_gray=0,
    )
    image.paste(moon_img, (cx - MOON_RADIUS, cy - MOON_RADIUS))

    # Quiet museum plate caption below the dial
    hemi = "SOUTHERN HEMISPHERE" if plate_snap.observer.lat < 0.0 else "NORTHERN HEMISPHERE"
    draw.text((cx, 1196), "LUNAR ORRERY", font=caption_title, fill=25, anchor="mm")
    draw.text(
        (cx, 1244),
        f"ECLIPTIC {plate_snap.term.ecliptic_lon_deg:05.1f}°   ·   {hemi}   ·   {plate_snap.lunar.phase_name_en.upper()}",
        font=caption_sub,
        fill=100,
        anchor="mm",
    )
    draw.line((74, 1296, 1006, 1296), fill=195, width=1)


def _format_coord(value: float, pos: str, neg: str) -> str:
    hemi = pos if value >= 0.0 else neg
    return f"{abs(value):.2f}°{hemi}"


def _draw_tabular_clock(
    draw: ImageDraw.ImageDraw,
    x: float,
    baseline_y: float,
    text: str,
    face,
    max_width: float,
) -> None:
    """Draw HH:MM in fixed-width baseline-aligned cells so changing one digit moves nothing else."""
    digit_w = max(face.getlength(d) for d in "0123456789")
    colon_w = face.getlength(":")
    cells = [digit_w if ch.isdigit() else colon_w for ch in text]
    scale = min(1.0, max_width / sum(cells)) if sum(cells) > 0 else 1.0
    cursor = x
    for ch, cell in zip(text, cells):
        w = cell * scale
        y_adj = baseline_y - 12 if ch == ":" else baseline_y
        draw.text((cursor + w * 0.5, y_adj), ch, font=face, fill=0, anchor="ms")
        cursor += w


def _draw_solar_curve(
    draw: ImageDraw.ImageDraw,
    moment: datetime,
    solar: SolarDay,
    fonts: FontSet,
) -> None:
    """Draw the 24-hour solar altitude curve with Bayer-friendly daylight fill and live sun dot."""
    label_font = fonts.get("serif", 20)
    mono_sm = fonts.get("mono", 18)

    # Header (daily-static)
    draw.text((RIGHT_X0, 492), "SOLAR ALTITUDE", font=label_font, fill=95)
    if solar.sunrise is None and solar.sunset is None:
        day_str = "POLAR DAY  24h 00m" if solar.daylight_minutes > 720.0 else "POLAR NIGHT  0h 00m"
    else:
        mins = int(round(solar.daylight_minutes))
        day_str = f"DAYLIGHT {mins // 60}h {mins % 60:02d}m"
    draw.text((RIGHT_X1, 492), day_str, font=label_font, fill=50, anchor="ra")

    x0, x1 = RIGHT_X0, RIGHT_X1
    y0, y1 = 536, 682
    alts = [alt for _, alt in solar.samples]
    lo_alt = min(-25.0, min(alts) - 6.0)
    hi_alt = max(38.0, max(alts) + 8.0)

    def to_xy(hour: float, alt: float) -> tuple[float, float]:
        px = x0 + (hour / 24.0) * (x1 - x0)
        frac = (alt - lo_alt) / (hi_alt - lo_alt)
        py = y1 - frac * (y1 - y0)
        return px, py

    _, y_hor = to_xy(0.0, 0.0)
    y_hor = max(y0 + 10.0, min(y1 - 10.0, y_hor))

    # Soft gray daylight fill above horizon (renders as crisp Bayer halftone on IT8951)
    day_poly: list[tuple[float, float]] = []
    for hour, alt in solar.samples:
        px, py = to_xy(hour, max(0.0, alt))
        if alt >= 0.0:
            if not day_poly:
                day_poly.append((px, y_hor))
            day_poly.append((px, py))
        elif day_poly:
            day_poly.append((day_poly[-1][0], y_hor))
            if len(day_poly) >= 3:
                draw.polygon(day_poly, fill=226)
            day_poly = []
    if day_poly:
        day_poly.append((day_poly[-1][0], y_hor))
        if len(day_poly) >= 3:
            draw.polygon(day_poly, fill=226)

    # Dashed 0-deg horizon line
    for dash_x in range(x0, x1, 14):
        draw.line((dash_x, y_hor, min(x1, dash_x + 7), y_hor), fill=150, width=1)
    draw.text((x0 + 2, y_hor - 18), "0°", font=mono_sm, fill=135)

    # Altitude curve (black above horizon, mid-gray below)
    pts = [to_xy(hour, alt) for hour, alt in solar.samples]
    for i in range(len(pts) - 1):
        above = solar.samples[i][1] >= 0.0 or solar.samples[i + 1][1] >= 0.0
        draw.line((pts[i], pts[i + 1]), fill=0 if above else 140, width=3 if above else 2)

    # Vertical hairline ticks & time labels for sunrise, solar noon, sunset
    markers: list[tuple[float, str]] = []
    if solar.sunrise is not None:
        h = solar.sunrise.hour + solar.sunrise.minute / 60.0 + solar.sunrise.second / 3600.0
        markers.append((h, f"{solar.sunrise:%H:%M}"))
    noon_h = solar.solar_noon.hour + solar.solar_noon.minute / 60.0 + solar.solar_noon.second / 3600.0
    markers.append((noon_h, f"{solar.solar_noon:%H:%M}"))
    if solar.sunset is not None:
        h = solar.sunset.hour + solar.sunset.minute / 60.0 + solar.sunset.second / 3600.0
        markers.append((h, f"{solar.sunset:%H:%M}"))

    last_label_x = -999.0
    for hour, stamp in sorted(markers):
        mx, _ = to_xy(hour, 0.0)
        draw.line((mx, y_hor - 4, mx, y1 + 8), fill=155, width=1)
        clamped_x = max(x0 + 30.0, min(x1 - 30.0, mx))
        if clamped_x - last_label_x >= 76.0:
            draw.text((clamped_x, y1 + 24), stamp, font=mono_sm, fill=90, anchor="mm")
            last_label_x = clamped_x

    # Live sun indicator dot (minute-dynamic!)
    now_h = moment.hour + moment.minute / 60.0 + moment.second / 3600.0
    sx, sy = to_xy(now_h, solar.altitude_deg)
    draw.ellipse((sx - 8, sy - 8, sx + 8, sy + 8), fill=255)
    draw.ellipse((sx - 6, sy - 6, sx + 6, sy + 6), fill=0)
    core_fill = 255 if solar.altitude_deg >= 0.0 else 150
    draw.ellipse((sx - 2.5, sy - 2.5, sx + 2.5, sy + 2.5), fill=core_fill)


def _draw_right_almanac(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    live_snap: CelestialSnapshot,
    plate_snap: CelestialSnapshot,
    fonts: FontSet,
) -> None:
    """Render the right editorial almanac column (x: 1116..1800).

    Locality invariant: minute-dynamic fields (clock, live sun dot, solar altitude) sit
    strictly in x >= 1116, y in 158..836. Everything else uses hourly/daily state.
    """
    mono_eyebrow = fonts.get("mono", 20)
    clock_font = fonts.get("display", 156)
    date_font = fonts.get("mono", 30)
    weekday_font = fonts.get("serif", 30)
    title_font = fonts.fit("serif", 56, plate_snap.term.current_en, RIGHT_W)
    title_sub_font = fonts.get("mono", 19)
    cell_label_font = fonts.get("serif", 18)
    cell_val_font = fonts.get("serif", 34)
    cell_val_mono = fonts.get("mono", 32)
    strip_hdr_font = fonts.get("serif", 20)
    strip_date_font = fonts.get("mono", 20)
    strip_pct_font = fonts.get("mono", 18)

    obs = live_snap.observer
    coord_str = f"{obs.name.upper()}  ·  {_format_coord(obs.lat, 'N', 'S')} {_format_coord(obs.lon, 'E', 'W')}"
    draw.text((RIGHT_X0, 98), coord_str, font=mono_eyebrow, fill=85)
    draw.text((RIGHT_X1, 98), f"JD {plate_snap.julian_day:.1f}", font=mono_eyebrow, fill=90, anchor="ra")
    draw.line((RIGHT_X0, 140, RIGHT_X1, 140), fill=190, width=1)

    # Hero tabular clock + date block (y: 162..326)
    _draw_tabular_clock(draw, RIGHT_X0, 294, f"{live_snap.moment:%H:%M}", clock_font, max_width=450.0)
    draw.text((RIGHT_X1, 200), f"{live_snap.moment:%Y.%m.%d}", font=date_font, fill=25, anchor="ra")
    draw.text(
        (RIGHT_X1, 250),
        WEEKDAYS[live_snap.moment.weekday()],
        font=weekday_font,
        fill=95,
        anchor="ra",
    )

    # Solar Term & Lunar Phase headline (hourly-stable via plate_snap)
    draw.text((RIGHT_X0, 356), plate_snap.term.current_en, font=title_font, fill=0)
    draw.text(
        (RIGHT_X0, 430),
        f"SOLAR TERM  ·  {plate_snap.lunar.phase_name_en.upper()}",
        font=title_sub_font,
        fill=100,
    )
    draw.line((RIGHT_X0, 474, RIGHT_X1, 474), fill=195, width=1)

    # Solar Altitude Curve (y: 492..724)
    _draw_solar_curve(draw, live_snap.moment, live_snap.solar, fonts)

    # Engraved 2-column ephemeris table (y: 744..1026)
    mid_x = RIGHT_X0 + RIGHT_W // 2
    col_x = (RIGHT_X0, mid_x + 22)
    row_ys = (744, 838, 932, 1026)
    for ry in row_ys:
        draw.line((RIGHT_X0, ry, RIGHT_X1, ry), fill=195, width=1)
    draw.line((mid_x, 756, mid_x, 1014), fill=225, width=1)

    if live_snap.solar.sunrise is not None and live_snap.solar.sunset is not None:
        sun_val = f"{live_snap.solar.sunrise:%H:%M} / {live_snap.solar.sunset:%H:%M}"
        sun_is_mono = True
    else:
        sun_val = "POLAR DAY" if live_snap.solar.daylight_minutes > 720.0 else "POLAR NIGHT"
        sun_is_mono = False

    days = plate_snap.term.days_to_next
    rows = (
        (
            ("SOLAR ALTITUDE", f"{live_snap.solar.altitude_deg:+.1f}°", ""),
            ("SUNRISE / SUNSET", sun_val if sun_is_mono else "", "" if sun_is_mono else sun_val),
        ),
        (
            ("LUNAR AGE", f"{plate_snap.lunar.age_days:.1f}", " days"),
            ("ILLUMINATION", f"{plate_snap.lunar.illumination * 100.0:.1f}%", ""),
        ),
        (
            ("EARTH-MOON DISTANCE", f"{plate_snap.lunar.distance_km:,.0f} km", ""),
            (f"NEXT TERM  ·  IN {days} DAY{'' if days == 1 else 'S'}", "", plate_snap.term.next_en),
        ),
    )
    col_w = RIGHT_X1 - col_x[1]
    for r_idx, pair in enumerate(rows):
        top = row_ys[r_idx]
        for c_idx, (lbl, mono_part, serif_part) in enumerate(pair):
            cx = col_x[c_idx]
            draw.text((cx, top + 14), lbl, font=cell_label_font, fill=105)
            if mono_part:
                draw.text((cx, top + 44), mono_part, font=cell_val_mono, fill=0)
                if serif_part:
                    offset_x = cx + cell_val_mono.getlength(mono_part)
                    draw.text((offset_x, top + 42), serif_part, font=cell_val_font, fill=0)
            else:
                face = fonts.fit("serif", 34, serif_part, col_w)
                draw.text((cx, top + 44), serif_part, font=face, fill=0)

    # Bottom 7-Day Lunar Phase Strip (daily-static, y: 1054..1296)
    week = plate_snap.week
    draw.text((RIGHT_X0, 1052), "SEVEN-DAY CYCLE", font=strip_hdr_font, fill=95)
    draw.text(
        (RIGHT_X1, 1054),
        f"{week[0].day:%m/%d} - {week[-1].day:%m/%d}",
        font=strip_date_font,
        fill=100,
        anchor="ra",
    )

    step = RIGHT_W / 7.0
    disc_y = 1152
    mini_r = 25
    southern = obs.lat < 0.0
    for idx, item in enumerate(week):
        cx = int(round(RIGHT_X0 + (idx + 0.5) * step))
        _draw_aa_disc(image, cx, disc_y, mini_r + 5, fill=0)
        mini = render_moon_disc(item.phase, mini_r, southern=southern, bg_gray=0)
        image.paste(mini, (cx - mini_r, disc_y - mini_r))
        if item.is_today:
            draw.ellipse((cx - 38, disc_y - 38, cx + 38, disc_y + 38), outline=0, width=2)
        draw.text(
            (cx, 1218),
            f"{item.day:%m/%d}",
            font=strip_date_font,
            fill=0 if item.is_today else 70,
            anchor="mm",
        )
        draw.text(
            (cx, 1250),
            f"{round(item.illumination * 100.0)}%",
            font=strip_pct_font,
            fill=25 if item.is_today else 115,
            anchor="mm",
        )

    draw.line((RIGHT_X0, 1296, RIGHT_X1, 1296), fill=195, width=1)


def render_celestial(moment: datetime, observer: Observer) -> Image.Image:
    """Render the full 1872x1404 'L' grayscale celestial almanac frame.

    The left celestial plate is computed from moment truncated to the hour so consecutive
    minute ticks keep the entire left plate byte-identical for Pixer's partial updates.
    """
    plate_moment = moment.replace(minute=0, second=0, microsecond=0)
    live_snap = compute_snapshot(moment, observer)
    plate_snap = live_snap if moment == plate_moment else compute_snapshot(plate_moment, observer)

    fonts = FontSet()
    image = Image.new("L", SIZE, 255)
    draw = ImageDraw.Draw(image)
    _draw_left_plate(image, draw, plate_snap, fonts)
    _draw_right_almanac(image, draw, live_snap, plate_snap, fonts)
    return image


# ---------------------------------------------------------------------------
# 4. Pixer Hub Entry Point
# ---------------------------------------------------------------------------


def render(ctx) -> bytes:
    """One packed frame for ctx.now (UTC) at the configured observer, shown in its local time."""
    cfg = ctx.config
    observer = make_observer(cfg["location"], cfg["latitude"], cfg["longitude"])
    local_tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    moment = ctx.now.astimezone(local_tz).replace(second=0, microsecond=0)
    packed, _, _ = pixer.encode_image(render_celestial(moment, observer), dither=cfg["dither"])
    return packed
