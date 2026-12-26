# SPDX-FileCopyrightText: 2026-present Kaspar Winckler
# SPDX-License-Identifier: GPL-3.0-or-later

import re
from datetime import UTC, datetime
from html import unescape

_ART = {
    "clearlogo": ("logo",),
    "fanart": ("background_16x9",),
    "icon": ("carre", "vignette_16x9", "lt_16x9"),
    "landscape": ("lt_16x9", "vignette_16x9"),
    "poster": ("vignette_2x3", "vignette_3x4"),
    "thumb": ("vignette_16x9", "lt_16x9"),
}

_ENDPOINTS = {
    "categorie": "apps/categories/{path}",
    "channel": "apps/channels/{path}",
    "collection": "apps/collections/{path}",
    "composite": "apps/page/{path}",
    "directs": "apps/directs/{path}",
    "event": "apps/events/{path}",
    "hub_podcasts": "apps/categories/{path}",
    "metropole": "apps/regions/metropole",
    "outre_mer": "apps/regions/outre-mer",
    "partner": "apps/partners/{path}",
    "program": "apps/program/{path}",
    "region_metropole": "apps/regions/{path}/metropole",
    "region_outre_mer": "apps/regions/{path}/outre-mer",
    "search": "apps/search?filters=with-collections,with-lives",
    "section": "apps/program/{path}",
    "sous_categorie": "apps/categories/{path}",
}

_ENTRIES = {
    "categories": ("composite", "_", "-1", None),
    "home": ("composite", "_", None, None),
    "live": ("directs", "_", "0", None),
    "replay": ("directs", "_", "0", "replay"),
    "metropole": ("metropole", None, None, None),
    "outre_mer": ("outre_mer", None, None, None),
    "search": ("search", None, None, None),
}

_PATHS = (
    "url_complete",
    "category_path",
    "channel_path",
    "collection_path",
    "partner_path",
    "program_path",
    "region_path",
    "section_path",
)

_RE = {
    "break": re.compile(r"<br\s*/?>|</p>\s*<p[^>]*>", re.IGNORECASE),
    "spaces": re.compile(r"[ \t\r\f\v]+"),
    "tags": re.compile(r"<[^>]+>"),
}

_TIMEOUT = 10

_TYPES_IGNORED = ("article", "audio", "link")

_TYPES_SHOW = ("program", "section", "event")

_URLS = {
    "api": ("https://api-mobile.yatta.francetv.fr", 300),
    "player": ("https://player.webservices.francetelevisions.fr/v1/videos/{si_id}", 0),
}


class Item:
    def __init__(self, data, parent=None, index=None, direct=None):
        self.parent = parent or {}
        self.item = data.get("item") or data
        self.items = self.get_items(data) or self.get_items(self.item)
        self.index = index
        self.direct = direct

        target = None
        if index is not None:
            self.parent = self.item
            target = self.parent
            self.item = self.items[int(index)]
            self.items = self.get_items(self.item)

        self._fallback_label = (
            self.item.get("label") or data.get("label") or ""
        ).strip()
        self.in_show = self.parent.get("type") in _TYPES_SHOW

        while len(self.items) == 1 and self.get_items(self.items[0]):
            self.parent = self.item
            self.in_show = self.in_show or self.parent.get("type") in _TYPES_SHOW
            self.item = self.items[0]
            self.items = self.get_items(self.item)

        self._set_route(target or self.item)

    def _set_route(self, target):
        self.path = next((target[k] for k in _PATHS if target.get(k)), None)
        self.endpoint = target.get("type")
        if self.endpoint == "region" and self.path:
            self.endpoint = (
                "region_metropole"
                if self.path.startswith("france-3")
                else "region_outre_mer"
            )

    @classmethod
    def entry(cls, session, name, path=None):
        endpoint, default_path, index, direct = _ENTRIES[name]
        return cls.fetch(
            session, endpoint, path=path or default_path, index=index, direct=direct
        )

    @classmethod
    def fetch(cls, session, endpoint, path=None, index=None, direct=None):
        base_url, expire_after = _URLS["api"]
        params = {"platform": "apps"}
        if endpoint == "search":
            params["term"] = path or ""
        url = f"{base_url}/{_ENDPOINTS[endpoint].format(path=path or '')}"
        data = cls._request_json(
            session, "GET", url, params=params, expire_after=expire_after
        )
        node = cls(data, index=index, direct=direct)
        node.endpoint = endpoint
        node.path = path
        return node

    @classmethod
    def get_items(cls, data):
        items = data.get("collections") or data.get("items") or []
        return [
            item
            for item in items
            if item.get("type") not in _TYPES_IGNORED
            and not (
                ("items" in item or "collections" in item) and not cls.get_items(item)
            )
        ]

    @classmethod
    def play(cls, session, si_id, os="android", endpoint=None, path=None, index=None):
        if not si_id:
            return None, {}, {}

        meta = {}
        if endpoint in _ENDPOINTS:
            node = cls.fetch(session, endpoint, path=path, index=index)
            candidates = (node,) if not node.items else node
            match = next((c for c in candidates if c.si_id == si_id), None)
            if match:
                meta = match.list_item

        base_url, expire_after = _URLS["player"]
        data = cls._request_json(
            session,
            "GET",
            base_url.format(si_id=si_id),
            params={"country": "fr", "os": os},
            expire_after=expire_after,
        )
        video = data.get("video") or {}
        url = video.get("url")
        if not url:
            return None, video, meta

        token_url = video.get("token")
        if token_url:
            url = cls._request_json(
                session,
                "GET",
                token_url,
                params={"url": url},
                expire_after=expire_after,
            )["url"]

        vmeta = data.get("meta")
        if not meta and vmeta:
            title = (vmeta.get("title") or "").strip() or None
            thumb = vmeta.get("image_url")
            meta = {
                "label": title,
                "art": {"thumb": thumb, "icon": thumb} if thumb else {},
                "videoinfotag": {
                    "duration": video.get("duration") or None,
                    "mediatype": "video",
                    "plot": title,
                    "title": title,
                },
            }

        return url, video, meta

    @staticmethod
    def _build_art(*sources):
        by_type = {}
        for src in sources:
            if isinstance(src, dict):
                for img in src.get("images") or ():
                    img_type = img.get("type")
                    if img_type and img_type not in by_type and img.get("urls"):
                        by_type[img_type] = img["urls"]

        art = {}
        for key, types in _ART.items():
            for img_type in types:
                urls = by_type.get(img_type)
                if urls:
                    preferred = "w:2500" if key == "fanart" else "w:1024"
                    art[key] = urls.get(preferred) or next(reversed(urls.values()))
                    break
        return art

    @staticmethod
    def _clean_text(text):
        if not text:
            return ""
        if "<" in text or "&" in text:
            text = _RE["tags"].sub("", _RE["break"].sub("\n", unescape(text)))
        return _RE["spaces"].sub(" ", text).strip()

    @staticmethod
    def _format_date(value):
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d")
        return value[:10] if isinstance(value, str) else None

    @staticmethod
    def _prefix_title(show, title):
        if show and not title.lower().startswith(show.lower()):
            return f"{show} - {title}" if title else show
        return title

    @staticmethod
    def _request_json(session, method, url, **kwargs):
        kwargs.setdefault("timeout", _TIMEOUT)
        resp = session.request(method, url, **kwargs)
        resp.raise_for_status()
        return resp.json()

    def __iter__(self):
        data = {"item": self.item, "collections": self.items}
        child_cls = LiveItem if self.type == "live" else Item
        for index, item in enumerate(self.items):
            if self.get_items(item):
                child = Item(
                    data, parent=self.item, index=str(index), direct=self.direct
                )
                child.endpoint = self.endpoint
                child.path = self.path
                yield child
            else:
                yield child_cls(item, parent=self.item, direct=self.direct)

    def __getitem__(self, key):
        return self.item.get(key)

    @property
    def aired(self):
        return self._format_date(
            self["broadcast_begin_date"] or self["first_publication_date"]
        )

    @property
    def art(self):
        return self._build_art(
            self.item,
            None if self.mediatype == "movie" else self["program"],
            self["event"],
            self["partner"],
            self["channel"],
            self.parent,
        )

    @property
    def content(self):
        types = {child.mediatype for child in self if child.mediatype}
        return f"{types.pop()}s" if len(types) == 1 else "videos"

    @property
    def duration(self):
        if self.type == "flux" or self["is_live"]:
            return None
        return self["duration"] or None

    @property
    def episode(self):
        return self["episode"] if self.mediatype == "episode" else None

    @property
    def label(self):
        label = (self["label"] or self["title"] or self._fallback_label).strip()
        result = label if self.in_show else self._prefix_title(self.tvshowtitle, label)
        return result or None

    @property
    def list_item(self):
        return {
            "label": self.label,
            "art": self.art,
            "videoinfotag": {
                "duration": self.duration,
                "episode": self.episode,
                "firstaired": self.aired,
                "mediatype": self.mediatype,
                "mpaa": self.mpaa,
                "plot": self.plot,
                "premiered": self.premiered,
                "season": self.season,
                "title": self.label,
                "tvshowtitle": self.tvshowtitle,
                "year": self.year,
            },
        }

    @property
    def mediatype(self):
        if not self.si_id:
            return None
        if self["is_live"]:
            return "video"

        categories = (self["category"] or {}, *(self["sub_categories"] or ()))
        is_film = any(
            slug in (cat.get("url_complete") or "")
            for cat in categories
            for slug in ("cinema", "film")
        )
        if is_film or self.type == "unitaire":
            return "movie"
        if (
            self["program"]
            and self.type == "integrale"
            and (self["season"] is not None or self["episode"] is not None)
        ):
            return "episode"
        return "video"

    @property
    def mpaa(self):
        return self["rating_csa"] or None

    @property
    def plot(self):
        program = self["program"] or {}
        raw = next(
            (
                text
                for text in (
                    self["description"],
                    self["medium_description"],
                    self["synopsis"],
                    program.get("synopsis"),
                    self["headline_title"],
                    self.parent.get("synopsis"),
                )
                if text and text.strip()
            ),
            "",
        )
        return self._clean_text(raw) or self.label

    @property
    def premiered(self):
        date = self._format_date(
            self["first_publication_date"] or self["broadcast_begin_date"]
        )
        if date:
            return date
        year = self["production_year"]
        return f"{year}-01-01" if year else None

    @property
    def route(self):
        return self.endpoint, self.path, self.index

    @property
    def season(self):
        if self.mediatype != "episode":
            return None
        return self["season"] if self["season"] is not None else 1

    @property
    def si_id(self):
        return None if self.items else self["si_id"]

    @property
    def tvshowtitle(self):
        if self.mediatype == "movie":
            return None
        parent = (
            self["program"] or self["event"] or (self.parent if self.in_show else None)
        )
        return (parent.get("label") or "").strip() if parent else None

    @property
    def type(self):
        return self["type"]

    @property
    def year(self):
        year = self["production_year"]
        if year:
            return int(year)
        date = self.premiered or self.aired
        return int(date[:4]) if date else None


class LiveItem(Item):
    def __init__(self, data, parent=None, index=None, direct=None):
        super().__init__(data, parent=parent, index=index, direct=direct)
        self.airing = Item(self.item)
        self.item = self["channel"] or self["partner"] or self.item
        self._set_route(self.item)

    @property
    def art(self):
        return self._build_art(self.item, self.airing["category"])

    @property
    def mediatype(self):
        return "video" if self.direct is None else None

    @property
    def plot(self):
        if self.direct is not None:
            return self.label
        parts = dict.fromkeys(filter(None, (self.airing.label, self.airing.plot)))
        return "\n\n".join(parts) or self.label

    @property
    def si_id(self):
        return self["si_id"] if self.direct is None else None
