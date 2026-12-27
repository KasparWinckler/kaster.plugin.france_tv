# SPDX-FileCopyrightText: 2026-present Kaspar Winckler
# SPDX-License-Identifier: GPL-3.0-or-later

import json
from urllib.parse import quote, urlencode, urlsplit

import kaster
import ua_generator
from resources.lib.france_tv import Item


def get_os():
    return "ios" if kaster.get_setting("os").lower() == "ios" else "android"


def get_session(os_name=None):
    session = kaster.HttpCache()
    session.headers["User-Agent"] = ua_generator.generate(
        platform=os_name or get_os()
    ).text
    return session


@kaster.playable
def play(si_id=None, endpoint=None, path=None, index=None):
    os_name = get_os()
    with get_session(os_name) as session:
        url, video, meta = Item.play(
            session,
            si_id,
            os=os_name,
            endpoint=endpoint,
            path=path,
            index=index,
        )

    if not url:
        raise ValueError("Ce flux n'est pas disponible.")

    fmt = video.get("format")
    kind = "mpd" if fmt == "dash" else fmt
    headers = urlencode(
        {"User-Agent": session.headers.get("User-Agent", "")},
        quote_via=quote,
    )

    properties = {
        "inputstream": "inputstream.adaptive",
        "inputstream.adaptive.manifest_headers": headers,
        "inputstream.adaptive.stream_headers": headers,
        "inputstream.adaptive.stream_selection_type": "fixed-res",
    }

    query = urlsplit(url).query
    if query:
        properties["inputstream.adaptive.stream_params"] = query

    if kind == "hls":
        drm_cfg = {"none": {"license": {"req_headers": headers}}}
        properties["inputstream.adaptive.drm"] = json.dumps(drm_cfg)

    return getattr(kaster.addon_item(meta), kind)(url, properties=properties)


@kaster.folder
def root(folder):
    folder.cache = True
    folder.category = "france.tv"
    folder.content = "videos"

    folder.add_link(kaster.addon_item("L'offre france.tv"), menu, entry="home")
    folder.add_link(kaster.addon_item("Les chaînes en direct"), menu, entry="live")
    folder.add_link(kaster.addon_item("Les chaînes en replay"), menu, entry="replay")
    folder.add_link(kaster.addon_item("Les Régions"), regions)
    folder.add_link(kaster.addon_item("Les catégories"), menu, entry="categories")
    folder.add_link(kaster.addon_item("Rechercher"), search)


@kaster.folder
def regions(folder):
    folder.cache = True
    folder.category = "Les Régions"
    folder.content = "videos"

    folder.add_link(kaster.addon_item("Métropole"), menu, entry="metropole")
    folder.add_link(kaster.addon_item("Outre-mer"), menu, entry="outre_mer")


@kaster.folder
def search(folder):
    term = kaster.get_input("Rechercher").strip()
    if not term:
        return

    menu(folder, entry="search", path=term)
    folder.cache = True
    folder.update = True
    folder.category = f"Résultats: {term}"


@kaster.folder
def menu(folder, entry=None, endpoint=None, path=None, index=None):
    with get_session() as session:
        item_root = (
            Item.entry(session, entry, path=path)
            if entry
            else Item.fetch(session, endpoint, path=path, index=index)
        )

    folder.cache = False
    folder.category = item_root.label
    folder.content = item_root.content

    r_endpoint, r_path, r_index = item_root.route
    for child in item_root:
        if child.si_id:
            folder.add_link(
                kaster.addon_item(child.list_item),
                play,
                si_id=child.si_id,
                endpoint=r_endpoint,
                path=r_path,
                index=r_index,
            )
        elif child.endpoint:
            c_endpoint, c_path, c_index = child.route
            folder.add_link(
                kaster.addon_item(child.list_item),
                menu,
                endpoint=c_endpoint,
                path=c_path,
                index=c_index,
            )


def run():
    kaster.run(root)
