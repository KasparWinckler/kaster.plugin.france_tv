# SPDX-FileCopyrightText: 2026-present Kaspar Winckler
# SPDX-License-Identifier: GPL-3.0-or-later

import html
import re
from datetime import UTC, datetime
from urllib.parse import quote_plus

import kaster

from . import api

ART_IMAGE_TYPES = {
    "carre",
    "vignette_16x9",
    "background_16x9",
    "vignette_2x3",
    "vignette_3x4",
    "logo",
}

_BREAK_RE = re.compile(r"</p\s*>|<br\s*/?>", re.IGNORECASE)
_SPACE_RE = re.compile(r"[ \t\xa0]+")
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(text):
    if not isinstance(text, str) or not text:
        return ""
    text = html.unescape(text)
    text = _BREAK_RE.sub("\n\n", text)
    text = _TAG_RE.sub("", text)
    lines = (_SPACE_RE.sub(" ", line).strip() for line in text.splitlines())
    return "\n\n".join(line for line in lines if line)


def _iso_date(ts):
    if not ts or isinstance(ts, bool):
        return None
    try:
        if isinstance(ts, (int, float)) or (
            isinstance(ts, str) and ts.lstrip("-").isdigit()
        ):
            return datetime.fromtimestamp(int(ts), tz=UTC).strftime("%Y-%m-%d")
        if isinstance(ts, str):
            return datetime.fromisoformat(ts).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _split_names(value):
    if not value:
        return None
    return [name.strip() for name in value.split(",") if name.strip()]


def _best_url(urls, prefer_hd=False):
    if not urls:
        return None
    if not prefer_hd and "w:1024" in urls:
        return urls["w:1024"]
    sized = {int(k.split(":")[1]): v for k, v in urls.items() if k.startswith("w:")}
    if not sized:
        return next(iter(urls.values()))
    max_w = max(sized)
    return sized[max_w] if max_w > 0 else sized[0]


def _extract_images(images):
    found = {}
    for img in images or ():
        img_type = img.get("type")
        if img_type not in ART_IMAGE_TYPES:
            continue
        url = _best_url(img.get("urls"), prefer_hd=(img_type == "background_16x9"))
        if url:
            found[img_type] = url
    return found


def _addon_art():
    icon = kaster.get_info("icon")
    return {
        "thumb": icon,
        "icon": icon,
        "fanart": kaster.get_info("fanart"),
    }


def _build_label(kind, item, parent=None):
    if kind == "live":
        source = item.get("channel") or item.get("partner") or {}
        label = source.get("label") or item.get("title") or item.get("label") or ""
        return label.strip()

    parent_label = ((parent or {}).get("label") or "").strip()
    title = (
        item.get("title") or item.get("episode_title") or item.get("label") or ""
    ).strip()
    if kind == "video":
        program = ((item.get("program") or {}).get("label") or "").strip()
        if (
            program
            and program.lower() != parent_label.lower()
            and program.lower() not in title.lower()
        ):
            return f"{program}: {title}" if title else program

    return title


def _build_art(kind, item, parent_imgs=None):
    if kind == "live":
        source = item.get("channel") or item.get("partner") or {}
        imgs = _extract_images(source.get("images")) or _extract_images(
            item.get("images")
        )
    else:
        prog_imgs = _extract_images((item.get("program") or {}).get("images"))
        item_imgs = _extract_images(item.get("images"))
        imgs = {**(parent_imgs or {}), **prog_imgs, **item_imgs}

    icon = imgs.get("carre")
    wide = imgs.get("vignette_16x9")
    fanart = imgs.get("background_16x9") or kaster.get_info("fanart")
    poster = imgs.get("vignette_2x3") or imgs.get("vignette_3x4")

    art = {
        "thumb": icon or poster or kaster.get_info("icon"),
        "icon": icon or kaster.get_info("icon"),
        "fanart": fanart,
        "poster": poster,
        "landscape": wide,
        "clearlogo": imgs.get("logo"),
    }
    return {k: v for k, v in art.items() if v}


def _video_mediatype(item):
    if item.get("season") is not None or item.get("episode") is not None:
        return "episode"
    return "movie" if item.get("type") == "unitaire" else "video"


def _build_videoinfotag(kind, item, parent=None):
    desc = _clean_text(item.get("description") or item.get("synopsis"))
    parent_desc = _clean_text(
        (parent or {}).get("description") or (parent or {}).get("synopsis")
    )
    season = item.get("season")
    episode = item.get("episode")

    if kind == "live":
        show = _build_label("video", item)
        plot = f"{show}\n\n{desc}" if show and desc else (show or desc)
        mediatype = "video"
    elif kind == "video":
        plot = desc or parent_desc
        mediatype = _video_mediatype(item)
    else:
        plot = desc or parent_desc
        mediatype = "tvshow" if kind == "program" else "video"

    return {
        "mediatype": mediatype,
        "title": item.get("title") or item.get("label"),
        "tvshowtitle": (item.get("program") or {}).get("label"),
        "plot": plot or None,
        "duration": item.get("duration") if kind == "video" else None,
        "season": int(season) if season is not None else None,
        "episode": int(episode) if episode is not None else None,
        "year": int(item["production_year"]) if item.get("production_year") else None,
        "directors": _split_names(item.get("director")),
        "mpaa": item.get("rating_csa"),
        "firstaired": _iso_date(
            item.get("broadcast_begin_date") or item.get("begin_date")
        ),
    }


def _build_listitem(kind, item, parent=None, parent_imgs=None):
    return kaster.ListItem(
        label=_build_label(kind, item, parent),
        art=_build_art(kind, item, parent_imgs),
        videoinfotag=_build_videoinfotag(kind, item, parent),
    )


def _count_folder_content(counts, kind, item):
    if kind == "live":
        counts["videos"] += 1
    elif kind == "video":
        mediatype = _video_mediatype(item)
        if mediatype == "movie":
            counts["movies"] += 1
        elif mediatype == "episode":
            counts["episodes"] += 1
        else:
            counts["videos"] += 1


def _folder_content(counts, has_program):
    movies = counts["movies"]
    episodes = counts["episodes"]
    videos = counts["videos"]

    if not (movies or episodes or videos):
        return "tvshows" if has_program else "videos"

    if videos >= movies and videos >= episodes:
        return "videos"
    if episodes >= movies:
        return "episodes"
    return "movies"


def _populate_folder(
    folder,
    items,
    parent=None,
    endpoint=None,
    path=None,
    key=None,
    value=None,
    is_live=None,
):
    parent_imgs = _extract_images((parent or {}).get("images"))
    content_counts = {"movies": 0, "episodes": 0, "videos": 0}
    has_program = False

    for kind, item, target in api.iter_entries(items, is_live=is_live):
        _count_folder_content(content_counts, kind, item)
        if kind == "program":
            has_program = True

        li = _build_listitem(kind, item, parent, parent_imgs)
        match kind, target:
            case "rail", (k, v):
                folder.add_link(
                    li, browse, endpoint=endpoint, path=path, key=k, value=v
                )
            case "video" | "live", item_id:
                _, si_id = api.resolve_stream(item, is_live=is_live)
                if item_id is not None or si_id:
                    folder.add_link(
                        li,
                        play,
                        item_id=item_id,
                        endpoint=endpoint,
                        path=path,
                        key=key,
                        value=value,
                        is_live=is_live,
                        si_id=si_id,
                    )
            case _, (next_endpoint, next_path):
                folder.add_link(li, browse, endpoint=next_endpoint, path=next_path)

    folder.content = _folder_content(content_counts, has_program)


@kaster.folder
def browse(folder, endpoint=None, path=None, key=None, value=None):
    parent, items = api.get(endpoint, path=path, key=key, value=value)
    folder.category = parent.get("label") or ""
    is_live = "true" if parent.get("type") == "live" else None
    _populate_folder(
        folder,
        items,
        parent=parent,
        endpoint=endpoint,
        path=path,
        key=key,
        value=value,
        is_live=is_live,
    )


@kaster.folder
def root(folder):
    folder.content = "videos"
    art = _addon_art()
    folder.add_link({"label": "L'offre france.tv", "art": art}, browse, endpoint="home")
    folder.add_link({"label": "Les chaînes en direct", "art": art}, live)
    folder.add_link({"label": "Les chaînes en replay", "art": art}, replay)
    folder.add_link({"label": "Les régions", "art": art}, regions)
    folder.add_link({"label": "Recherche", "art": art}, search)


@kaster.folder
def live(folder):
    browse(folder, endpoint="live", key="label", value="Les chaines en direct")


@kaster.folder
def replay(folder):
    folder.category = "Les chaînes en replay"
    _populate_folder(folder, api.get_replay_sources())


@kaster.folder
def regions(folder):
    folder.category = "Régions"
    folder.content = "videos"
    art = _addon_art()
    folder.add_link(
        {"label": "Métropole", "art": art}, browse, endpoint="regions_metropole"
    )
    folder.add_link(
        {"label": "Outre-mer", "art": art}, browse, endpoint="regions_outre-mer"
    )


@kaster.folder
def search(folder, term=None):
    if not term:
        term = kaster.get_input("Recherche")
    if not term:
        return

    folder.cache = True
    folder.update = True
    browse(folder, endpoint="search", path=quote_plus(term))


@kaster.playable
def play(
    item_id=None,
    endpoint=None,
    path=None,
    key=None,
    value=None,
    si_id=None,
    is_live=None,
):
    if endpoint and item_id is not None:
        kind, item, resolved_si_id = api.get_stream(
            item_id, endpoint, path=path, key=key, value=value, is_live=is_live
        )
        if item:
            li = _build_listitem(kind, item)
        else:
            li = kaster.ListItem()
        si_id = resolved_si_id or si_id
    else:
        li = kaster.ListItem()

    if not si_id:
        raise RuntimeError("Ce contenu n'est pas disponible")

    os_name = kaster.get_setting("preferred_os") or "ios"
    stream_type, stream_url, properties = api.resolve_playback(si_id, os_name=os_name)
    li["properties"] = properties
    return li.mpd(stream_url) if stream_type == "mpd" else li.hls(stream_url)


def run():
    kaster.run(root)
    kaster.purge_http_cache()


if __name__ == "__main__":
    run()
