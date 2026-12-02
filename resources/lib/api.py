# SPDX-FileCopyrightText: 2026-present Kaspar Winckler
# SPDX-License-Identifier: GPL-3.0-or-later

from threading import Thread
from urllib.parse import urlencode

import kaster
import ua_generator


_IGNORED_TYPES = (
    "article",
    "banner",
    "link",
    "pub",
)

_ROUTES = {
    "categorie": "category",
    "channel": "channel",
    "collection": "collection",
    "event": "event",
    "locale": "channel",
    "metropole": "metropole",
    "outre-mer": "outre-mer",
    "partner": "partner",
    "program": "program",
    "saison": "program",
    "section": "category",
    "sous_categorie": "category",
}

_PATHS = (
    "category_path",
    "channel_path",
    "collection_path",
    "partner_path",
    "program_path",
    "region_path",
    "section_path",
    "url_complete",
)

_URL_FRONT = "https://api-front.yatta.francetv.fr"
_URL_MOBILE = "https://api-mobile.yatta.francetv.fr"

ENDPOINTS = {
    "categories": f"{_URL_FRONT}/standard/publish/categories/",
    "category": f"{_URL_MOBILE}/apps/categories/{{path}}?platform=apps",
    "channel": f"{_URL_MOBILE}/apps/channels/{{path}}?platform=apps",
    "collection": f"{_URL_MOBILE}/apps/collections/{{path}}?platform=apps",
    "country": "https://api.country.is",
    "event": f"{_URL_MOBILE}/apps/events/{{path}}?platform=apps",
    "hls_key": "https://simulcast-b.ftven.fr/keys/hls.key",
    "home": f"{_URL_MOBILE}/apps/page/_?platform=apps",
    "live": f"{_URL_MOBILE}/apps/directs/_?platform=apps",
    "metropole": f"{_URL_MOBILE}/apps/regions/{{path}}/metropole?platform=apps",
    "outre-mer": f"{_URL_MOBILE}/apps/regions/{{path}}/outre-mer?platform=apps",
    "partner": f"{_URL_MOBILE}/apps/partners/{{path}}?platform=apps",
    "player": "https://player.webservices.francetelevisions.fr/v1/videos/{path}",
    "program": f"{_URL_MOBILE}/apps/program/{{path}}?platform=apps",
    "regions_metropole": f"{_URL_MOBILE}/apps/regions/metropole?platform=apps",
    "regions_outre-mer": f"{_URL_MOBILE}/apps/regions/outre-mer?platform=apps",
    "search": f"{_URL_MOBILE}/apps/search?platform=apps&filters=with-collections,with-lives&term={{path}}",
    "widevine_key": "https://api-drm.ftven.fr/v1/wvls/contentlicenseservice/v1/licenses/",
}


_CLIENT = kaster.http_cache()
_CLIENT.headers.update(
    {
        "User-Agent": ua_generator.generate().text,
        "Accept": "application/json",
    }
)


def _user_agent(os_name):
    platform = "ios" if os_name == "ios" else "android"
    return ua_generator.generate(platform=platform).text


def _json(method, url, **kwargs):
    resp = _CLIENT.request(method, url, expire_after=0, timeout=10, **kwargs)
    resp.raise_for_status()
    return resp.json()


def _purge_expired_cache():
    try:
        _CLIENT.cache.delete(expired=True)
    except Exception:
        kaster.log(
            "Failed to purge expired HTTP cache entries", level=kaster.LOG_WARNING
        )


def _folder_target(item):
    path = next((item[k] for k in _PATHS if item.get(k)), None)
    if not path:
        return None

    kind = item.get("type")
    if kind == "region":
        kind = "outre-mer" if path.startswith("la1ere_") else "metropole"

    return _ROUTES.get(kind, "category"), path


def _find_item(items, item_id):
    item_id = int(item_id)
    for entry in items:
        if entry.get("id") == item_id:
            return entry
        for sub in entry.get("items") or ():
            if sub.get("id") == item_id:
                return sub
    return None


def _resolve_stream_id(item):
    if item.get("is_live"):
        source = item.get("channel") or item.get("partner") or item
        return "live", source.get("si_id") or item.get("si_id")
    return "video", item.get("si_id")


def get(endpoint, path=None, key=None, value=None):
    url = ENDPOINTS[endpoint]
    if path:
        url = url.format(path=path)

    response = _CLIENT.get(url, timeout=10)
    response.raise_for_status()
    data = response.json()

    if key is not None:
        if key == "id":
            value = int(value)
        data = next((c for c in data["collections"] if c.get(key) == value), {})

    item = data.get("item") or data
    items = data.get("collections") or data.get("items") or data.get("result") or []
    return item, items


def get_replay_sources():
    _, items = get("live", key="label", value="Les chaines en direct")
    sources = []
    for item in items:
        source = item.get("channel") or item.get("partner")
        if source:
            source = dict(source)
            source["images"] = source.get("images") or item.get("images") or []
            sources.append(source)
    return sources


def get_stream(item_id, endpoint, path=None, key=None, value=None):
    _, items = get(endpoint, path=path, key=key, value=value)
    item = _find_item(items, item_id)
    if not item:
        return None, None, None
    kind, si_id = _resolve_stream_id(item)
    return kind, item, si_id


def iter_entries(items):
    for item in items:
        item_type = item.get("type")
        if item_type in _IGNORED_TYPES:
            continue

        if "items" in item:
            if item["items"]:
                target = (
                    ("id", item["id"])
                    if item.get("id")
                    else ("label", item.get("label"))
                )
                yield "rail", item, target
        elif item.get("is_live"):
            yield "live", item, item.get("id")
        elif target := _folder_target(item):
            yield item_type or "categorie", item, target
        elif item.get("si_id"):
            yield "video", item, item.get("id")


def _resolve_playback(si_id, os_name="ios"):
    headers = {"User-Agent": _user_agent(os_name)}
    country = _json("GET", ENDPOINTS["country"])["country"]
    data = _json(
        "GET",
        ENDPOINTS["player"].format(path=si_id),
        params={"country_code": country, "os": os_name},
        headers=headers,
    )

    if message := data.get("message"):
        raise RuntimeError(message)

    video = data["video"]
    stream_url = _json(
        "GET",
        video["token"],
        params={"url": video["url"]},
        headers=headers,
    )["url"]

    headers["Origin"] = "https://france.tv"
    headers["Referer"] = "https://france.tv"
    properties = {
        "inputstream.adaptive.common_headers": urlencode(headers),
        "inputstream.adaptive.stream_selection_type": "fixed-res",
    }

    if ".mpd" in stream_url:
        if video.get("drm"):
            drm_token = _json(
                "POST",
                data["token"],
                headers=headers,
                json={"id": si_id, "drm_type": "widevine", "license_type": "online"},
            )["token"]
            license_headers = urlencode(
                {
                    **headers,
                    "nv-authorizations": drm_token,
                    "Content-Type": "application/octet-stream",
                }
            )
            properties["inputstream.adaptive.license_type"] = "com.widevine.alpha"
            properties["inputstream.adaptive.license_key"] = (
                f"{ENDPOINTS['widevine_key']}|{license_headers}|R{{SSM}}|R"
            )
        return "mpd", stream_url, properties

    properties["inputstream.adaptive.license_key"] = ENDPOINTS["hls_key"]
    return "hls", stream_url, properties


def resolve_playback(si_id, os_name="ios"):
    purge_thread = Thread(target=_purge_expired_cache)
    purge_thread.start()
    try:
        return _resolve_playback(si_id, os_name=os_name)
    finally:
        purge_thread.join()
