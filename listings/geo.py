import json
import re
import unicodedata
import urllib.parse
import urllib.request
from math import asin, ceil, cos, radians, sin, sqrt

from accounts.models import MasterProfile
from listings.models import Ad, ServiceListing

# Vajdasági települések: ha a böngésző nem ad koordinátát, ebből számolunk.
CITIES = {
    "Szabadka": (46.1003, 19.6656),
    "Palics": (46.1000, 19.7667),
    "Zenta": (45.9275, 20.0900),
    "Topolya": (45.8156, 19.6347),
    "Magyarkanizsa": (46.0667, 20.0500),
    "Óbecse": (45.6167, 20.0500),
    "Zombor": (45.7733, 19.1122),
    "Újvidék": (45.2671, 19.8335),
    "Ada": (45.8028, 20.1289),
    "Mohol": (45.7639, 20.1303),
    "Csantavér": (45.9183, 19.7703),
    "Kishegyes": (45.7069, 19.6644),
    "Horgos": (46.1547, 19.9706),
    "Törökkanizsa": (46.0500, 20.1000),
    "Szenttamás": (45.5472, 19.7958),
    "Temerin": (45.4081, 19.8867),
}
# Szerb (és rövid magyar) nevek → a CITIES kulcsa. Ékezet nélkül is működik (lásd _normalize).
ALIASES = {
    "Subotica": "Szabadka", "Palić": "Palics", "Senta": "Zenta", "Bečej": "Óbecse", "Becse": "Óbecse",
    "Bačka Topola": "Topolya", "Kanjiža": "Magyarkanizsa", "Sombor": "Zombor", "Novi Sad": "Újvidék",
    "Mol": "Mohol", "Čantavir": "Csantavér", "Mali Iđoš": "Kishegyes", "Horgoš": "Horgos",
    "Novi Kneževac": "Törökkanizsa", "Srbobran": "Szenttamás",
}


def _normalize(text):
    """Kisbetű, ékezet nélkül ("Bečej" → "becej", "Mali Iđoš" → "mali idos")."""
    text = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


_LOOKUP = {_normalize(name): coords for name, coords in CITIES.items()}
_LOOKUP.update({_normalize(alias): CITIES[name] for alias, name in ALIASES.items()})
# Hosszabb név előbb, hogy pl. "Szabadka és környéke" ne az "Ada"-ra illeszkedjen.
_LOOKUP_ORDER = sorted(_LOOKUP, key=len, reverse=True)
ZIP_CODES = {
    "24000": "Szabadka", "24413": "Palics", "24400": "Zenta", "24300": "Topolya",
    "24420": "Magyarkanizsa", "21220": "Óbecse", "25000": "Zombor", "21000": "Újvidék",
}

RADIUS_STEPS = (5, 10, 20, 50, 100)
EARTH_RADIUS_KM = 6371.0088


def city_coords(text):
    """Település, irányítószám vagy ezeket tartalmazó szöveg ("Szabadka és környéke", "24000") koordinátája."""
    text = _normalize(text)
    if not text:
        return None
    if text in _LOOKUP:
        return _LOOKUP[text]
    # TODO(shortcut): csak a CITIES települései, szerb nevei és irányítószámai ismertek; tetszőleges címhez geokódoló kell (a frontend JS vagy Nominatim).
    for name in _LOOKUP_ORDER:
        if re.search(rf"\b{re.escape(name)}\b", text):
            return _LOOKUP[name]
    for zip_code, name in ZIP_CODES.items():
        if zip_code in text:
            return CITIES[name]
    return None

    

# --- Tetszőleges cím → koordináta (OpenStreetMap Nominatim) ---------------------------------
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_TIMEOUT = 5  # másodperc; ennyit vár a válaszra, utána GeocodingError
# A Nominatim használati szabálya: azonosítható User-Agent kell, és legfeljebb ~1 kérés/másodperc.
NOMINATIM_USER_AGENT = "FixMyHome-diakprojekt/1.0"


class GeocodingError(Exception):
    """A címkereső nem érhető el (nincs net, időtúllépés, hibás válasz)."""


def _fetch_nominatim(query):
    """Egy kérés a Nominatimnak; a találatok listáját adja. Hálózati hibánál GeocodingError."""
    params = urllib.parse.urlencode(
        {"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "rs", "accept-language": "hu"},
    )
    request = urllib.request.Request(f"{NOMINATIM_URL}?{params}", headers={"User-Agent": NOMINATIM_USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=NOMINATIM_TIMEOUT) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:  # URLError, időtúllépés és hibás JSON is ide tartozik
        raise GeocodingError(str(exc)) from exc


def geocode_address(text):
    """A beírt cím (utca, házszám, település) koordinátája, vagy None, ha a cím nem található."""
    text = (text or "").strip()
    if not text:
        return None
    results = _fetch_nominatim(text)
    if not results:
        return None
    try:
        return float(results[0]["lat"]), float(results[0]["lon"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise GeocodingError("Hibás válasz a címkeresőtől.") from exc


def _looks_like_address(text):
    """Házszámot vagy vesszőt tartalmaz (pl. "Korzó 5, Szabadka"); a sima irányítószám nem cím."""
    text = (text or "").strip()
    return "," in text or (any(c.isdigit() for c in text) and not text.isdigit())


def resolve_coords(text):
    """Bármilyen helyből koordináta: település/irányítószám a helyi táblából, pontos cím a Nominatimmal.

    Ha a címkereső nem érhető el, de a szövegben ismert település van, a település közepét adja vissza.
    None: a hely nem található. GeocodingError: nem érhető el a keresés, és a helyi tábla sem tud segíteni.
    """
    local = city_coords(text)
    if local and not _looks_like_address(text):
        return local
    try:
        found = geocode_address(text)
    except GeocodingError:
        if local:
            return local
        raise
    return found or local

def master_coords(profile):
    """A mester mentett koordinátája; ha nincs (pl. regisztráció után), a működési területből."""
    if profile.latitude is not None and profile.longitude is not None:
        return profile.latitude, profile.longitude
    return city_coords(profile.service_area)


def distance_km(lat1, lng1, lat2, lng2):
    """Haversine-távolság két pont között, kilométerben."""
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def master_places(profile, services):
    """A mester helyszínei: (kategória, koordináta, terület). A szakmák a profil helyén, a szolgáltatás a saját területén."""
    home = master_coords(profile)
    places = [(category, home, profile.service_area) for category in profile.professions.all()]
    for service in services:
        # Ismeretlen településnél a profil helye számít, hogy a szolgáltatás ne tűnjön el.
        places.append((service.category, city_coords(service.service_area) or home, service.service_area))
    return [place for place in places if place[1]]


def active_services(user_ids):
    """Mesterenként az aktív szolgáltatások, a legrégebbi elöl."""
    services = {}
    queryset = ServiceListing.objects.filter(master_id__in=user_ids, is_active=True)
    for service in queryset.select_related("category").order_by("created_at"):
        services.setdefault(service.master_id, []).append(service)
    return services


def distance_to_places(lat, lng, places, category):
    """A mester adott kategóriájú helyszínei közül a legközelebbinek a távolsága (vagy None)."""
    return min(
        (distance_km(lat, lng, *coords) for cat, coords, _ in places if cat == category),
        default=None,
    )


def _within(objects, radius_km):
    return sorted(
        (obj for obj in objects if radius_km is None or obj.distance <= radius_km),
        key=lambda obj: obj.distance,
    )


def _category_names(category):
    """None (no filter), or the set of wanted category names from one name or a list of names."""
    if not category:
        return None
    return {category} if isinstance(category, str) else set(category)


def nearby_masters(lat, lng, radius_km=None, category=None):
    """Az elérhető mesterek a körzeten belül, a legközelebbi elöl.

    Minden profilon (csak memóriában): `.services` (az aktív szolgáltatások), és a keresett ponthoz legközelebbi
    helyszíne a master_places() közül: `.trade` (a helyszín kategóriája: egy szakmája a profil helyén, vagy egy
    szolgáltatásáé a szolgáltatás területén), `.area` (a terület szövege), `.place_lat`/`.place_lng` (a koordinátája;
    a profil saját latitude/longitude mezője nem változik), `.distance` (km). `category` egy kategória neve, vagy
    több névből álló lista (bármelyik szakma megfelel, US-2); None vagy üres lista: minden szakma.
    """
    # TODO(shortcut): a távolságot Pythonban számoljuk minden sorra, ez pár száz rekordig jó; ha több ezer lesz, kell egy bounding-box szűrés a lekérdezésben (vagy PostGIS).
    wanted = _category_names(category)
    profiles = list(
        MasterProfile.objects.filter(is_available=True, user__is_active=True)
        .select_related("user", "company").prefetch_related("professions", "user__reference_images")
    )
    services = active_services([p.user_id for p in profiles])
    located = []
    for profile in profiles:
        profile.services = services.get(profile.user_id, [])
        places = [
            place for place in master_places(profile, profile.services)
            if wanted is None or place[0].name in wanted
        ]
        if not places:
            continue
        profile.trade, coords, profile.area = min(places, key=lambda place: distance_km(lat, lng, *place[1]))
        profile.distance = distance_km(lat, lng, *coords)
        profile.place_lat, profile.place_lng = coords
        located.append(profile)
    return _within(located, radius_km)


def nearby_open_ads(places, radius_km):
    """A mester kategóriáiba tartozó nyitott hirdetések; a távolság a kategória helyszínétől számít."""
    ads = list(Ad.objects.filter(
        status=Ad.Status.OPEN, category__in={category for category, _, _ in places},
        latitude__isnull=False, longitude__isnull=False,
    ).select_related("category"))
    for ad in ads:
        ad.distance = distance_to_places(ad.latitude, ad.longitude, places, ad.category)
    return _within(ads, radius_km)


def suggest_radius(lat, lng, radius_km, category=None):
    """Üres találatnál: a legkisebb körzetlépcső, amelyben már van elérhető mester (vagy None)."""
    masters = nearby_masters(lat, lng, category=category)
    if not masters:
        return None
    nearest = masters[0].distance
    return next((step for step in RADIUS_STEPS if step > radius_km and step >= nearest), ceil(nearest))
