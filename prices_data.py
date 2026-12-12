import json
import logging
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from models import Case, PriceEntry, db

# https://github.com/Revadike/InternalSteamWebAPI/wiki

FILENAME = "prices.json"
LATEST_PRICES_FILE = "latest_prices.json"

PRICE_URL = "https://steamcommunity.com/market/priceoverview/?appid=730&currency=6&market_hash_name="
PRICE_HISTORY_URL = "https://steamcommunity.com/market/pricehistory?appid=730&market_hash_name="

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


cases = {
    "Gamma Case": {
        "code": "Gamma%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFYznarJJjkQ6ovjw4SPlfP3auqEl2oBuJB1j--WoY322QziqkdpZGr3IteLMlhpw4RJCv8/360fx360f"
    },
    "Falchion Case": {
        "code": "Falchion%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FF8ugPDMIWpAuIq1w4KIlaChZOyFwzgJuZNy3-2T89T0jlC2rhZla2vwIJjVLFHz75yKpg/360fx360f"
    },
    "Huntsman Weapon Case": {
        "code": "Huntsman%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQu0PaQIm9DtY6wzYaIxKWtN7iJwW8G6Z0h2LqWoY6s2Qy2-0Q_Nzv7IJjVLFGZqUbjlQ/360fx360f"
    },
    "Chroma Case": {
        "code": "Chroma%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFEuh_KQJTtEuI63xIXbxqOtauyClTMEsJV1jruS89T3iQKx_BBqa2j3JpjVLFH1xpp0EQ/360fx360f"
    },
    "Glove Case": {
        "code": "Glove%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFY1naTMdzwTtNrukteIkqT2MO_Uwz5Q6cYhibyXo4rw2ALsrkRoYjuncNCLMlhpEV4XDTk/360fx360f"
    },
    "Revolver Case": {
        "code": "Revolver%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFYwnfKfcG9HvN7iktaOkqD1auLTxD5SvZYgiLvFpo7xjVLh-kdrYWnzcoGLMlhpsyM-5vg/360fx360f"
    },
    "Fracture Case": {
        "code": "Fracture%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU2nfGaJG0btN2wwYHfxa-hY-uFxj4Dv50nj7uXpI7w3AewrhBpMWH6d9CLMlhpEbAe-Zk/360fx360f"
    },
    "Recoil Case": {
        "code": "Recoil%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQxnaecIT8Wv9rilYTYkfTyNuiFwmhUvpZz3-2Z9oqg0Vew80NvZzuiJdeLMlhpwFO-XdA/360fx360f"
    },
    "Revolution Case": {
        "code": "Revolution%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQynaHMJT9B74-ywtjYxfOmMe_Vx28AucQj3brAoYrz3Fay_kY4MG_wdYeLMlhpLMaM-1U/360fx360f"
    },
    "Kilowatt Case": {
        "code": "Kilowatt%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQznaKdID5D6d23ldHSwKOmZeyEz21XvZZ12LzE9t6nigbgqkplNjihJIaLMlhpF1ZeR5c/360fx360f"
    },
    "Gallery Case": {
        "code": "Gallery%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQ0naTKJjhHu92ywoSIlq_3Zu7Vxm0CuMFwi-2Wpojw0APnqBBuYW31JY6LMlhpMMztXwM/360fx360f"
    },
    "Shadow Case": {
        "code": "Shadow%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FF4u1qubIW4Su4mzxYHbzqGtZ-KGlz8EuJcg3rnE9NiijVe3_UY-Zzr2JJjVLFEEeiQRtg/360fx360f"
    },
    "Spectrum Case": {
        "code": "Spectrum%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFY2nfKadD4U7Y7lwYXexaGlYb3QzjlUvZ0k0ujHptug2VbirkRrNW2md4SLMlhph09hpX0/360fx360f"
    },
    "Winter Offensive Weapon Case": {
        "code": "Winter%20Offensive%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFYu0aKfJz8a793gxNLfzvOkMunUwWgH7JIjj-qW8d7x2VXt_UBuMT3zIpjVLFEGDSGUSQ/360fx360f"
    },
    "Operation Hydra Case": {
        "code": "Operation%20Hydra%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFY3navMJWgQtNm1ldLZzvOiZr-BlToIsZcoi-yTpdutiVW2-Es4NWjwIo-LMlhpinMS53M/360fx360f"
    },
    "Operation Vanguard Weapon Case": {
        "code": "Operation%20Vanguard%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFIuh6rJImVGvtjllYaNka6la7rUxWkE65BzibvD9N7z0Q22-0Fka2GlJ5jVLFHqavWW2g/360fx360f"
    },
    "CS:GO Weapon Case": {
        "code": "CS%3AGO%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsRVx4MwFo5_T3eAQ3i6DMIW0X7ojiwoHax6egMOKGxj4G68Nz3-jCp4itjFWx-ktqfSmtcwqVx6sT/360fx360f"
    },
    "Horizon Case": {
        "code": "Horizon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFUwnfbOdDgavYXukYTZkqf2ZbrTwmkE6scgj7CY94ml3FXl-ENkMW3wctOLMlhpVHKV9YA/360fx360f"
    },
    "Clutch Case": {
        "code": "Clutch%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFY5naqQIz4R7Yjix9bZkvKiZrmAzzlTu5AoibiT8d_x21Wy8hY_MWz1doSLMlhpM3FKbNs/360fx360f"
    },
    "Operation Bravo Case": {
        "code": "Operation%20Bravo%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsXE1xNwVDv7WrFA5pnabNJGwSuN3gxtnawKOlMO6HzzhQucAm0uvFo4n2iw3h_UM-ZmilJNeLMlhpjfjxEoE/360fx360f"
    },
    "Operation Riptide Case": {
        "code": "Operation%20Riptide%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU5narKKW4SvIrhw9PZlaPwNuqAxmgBucNz2L3C8dyj31Xn-0VtMW3wdY6LMlhplna0TPI/360fx360f"
    },
    "Operation Breakout Weapon Case": {
        "code": "Operation%20Breakout%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFMu1aPMI24auITjxteJwPXxY72AkGgIvZAniLjHpon2jlbl-kpvNjz3JJjVLFG9rl1YLQ/360fx360f"
    },
    "Operation Phoenix Weapon Case": {
        "code": "Operation%20Phoenix%20Weapon%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFUuh6qZJmlD7tiyl4OIlaGhYuLTzjhVupJ12urH89ii3lHlqEdoMDr2I5jVLFFSv_J2Rg/360fx360f"
    },
    "CS20 Case": {
        "code": "CS20%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU0naHKIj9D7oTgl4LelaGnMuqIwDgFusR337HCpYmhiwzm8ktqMjv2INKLMlhprbp6CTE/360fx360f"
    },
    "Chroma 2 Case": {
        "code": "Chroma%202%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFAuhqSaKWtEu43mxtbbk6b1a77Twm4Iu8Yl3bCU9Imii1Xt80M5MmD7JZjVLFH-6VnQJQ/360fx360f"
    },
    "Spectrum 2 Case": {
        "code": "Spectrum%202%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFY4naeaJGhGtdnmx4Tek_bwY-iFlGlUsJMp3LuTot-mjFGxqUttZ2r3d4eLMlhpnZPxZK0/360fx360f"
    },
    "Prisma 2 Case": {
        "code": "Prisma%202%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU1nfbOIj8W7oWzkYLdlPOsMOmIk2kGscAj2erE99Sn2AGw_0M4NW2hIYOLMlhpcmY0CRM/360fx360f"
    },
    "Prisma Case": {
        "code": "Prisma%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFUynfWaI25G6Ijkl9iPw_SnNrjXw2oBu8cj3b2Qo4_33QbnrUdlYD37ddCLMlhpvs0XIz0/360fx360f"
    },
    "Snakebite Case": {
        "code": "Snakebite%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU4naLOJzgUuYqyzIaIxa6jMOLXxGkHvcMjibmU99Sg3Qaw-hA_ZWrzLISLMlhpgJJUhGE/360fx360f"
    },
    "CS:GO Weapon Case 3": {
        "code": "CS%3AGO%20Weapon%20Case%203",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsRVx4MwFo5fSnf15k0KGacG0UtYXnzdTdkq-gariGlDgHvMcmjryZotqg2wCxrUVtfSmtc20v4quI/360fx360f"
    },
    "Operation Broken Fang Case": {
        "code": "Operation%20Broken%20Fang%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFU3naeZIWUStYjgxdnewfGmZb6DxW8AupMp27yT9IqiilCxqkRkZGyldoaLMlhp6IQjKcg/360fx360f"
    },
    "CS:GO Weapon Case 2": {
        "code": "CS%3AGO%20Weapon%20Case%202",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsRVx4MwFo5PT8elUwgKKZJmtEvo_kxITZk6StNe-Fz2pTu8Aj3eqVpIqgjVfjrRI9fSmtc1Nw-Kh3/360fx360f"
    },
    "Dreams & Nightmares Case": {
        "code": "Dreams%20%26%20Nightmares%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFQwnfCcJmxDv9rhwIHZwqP3a-uGwz9Xv8F0j-qQrI3xiVLkrxVuZW-mJoWLMlhpWhFkc9M/360fx360f"
    },
    "Shattered Web Case": {
        "code": "Shattered%20Web%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFUznaCaJWVDvozlzdONwvKjYLiBk24IsZEl0uuYrNjw0A3n80JpZWzwIYWLMlhpLvhcskA/360fx360f"
    },
    "Chroma 3 Case": {
        "code": "Chroma%203%20Case",
        "image": "https://community.cloudflare.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFYynaSdJGhE74y0wNWIw_OlNuvXkDpSuZQmi--SrN-h3gey-Uo6YWmlIoCLMlhplhFFvwI/360fx360f"
    },
    "Danger Zone Case": {
        "code": "Danger%20Zone%20Case",
        "image": "https://community.fastly.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFUxnaPLJz5H74y1xtTcz6etNumIx29U6Zd3j7yQoYih3lG1-UJqY27xJIeLMlhpaD9Aclo/360fx360f"
    },
    "Operation Wildfire Case": {
        "code": "Operation%20Wildfire%20Case",
        "image": "https://community.fastly.steamstatic.com/economy/image/-9a81dlWLwJ2UUGcVs_nsVtzdOEdtWwKGZZLQHTxDZ7I56KU0Zwwo4NUX4oFJZEHLbXU5A1PIYQNqhpOSV-fRPasw8rsUFJ5KBFZv668FFYxnaeQImRGu4S1x9TawfSmY-iHkmoD7cEl2LiQpIjz3wPl_ERkYWHwLY-LMlhp9pkR_UQ/360fx360f"
    },
    "Gamma 2 Case": {
        "code": "Gamma%202%20Case",
        "image": "https://community.steamstatic.com/economy/image/i0CoZ81Ui0m-9KwlBY1L_18myuGuq1wfhWSaZgMttyVfPaERSR0Wqmu7LAocGJKz2lu_XsnXwtmkJjSU91dh8bjz61TqQCKj0JfipHMN7aX2bfM9eaPDXT7Glbx1s7Y8HHHnw0sltWXSmYmqcH-UaAU-Sswn_16VNj0/360fx360f"
    },
    "Fever Case": {
        "code": "Fever%20Case",
        "image": "https://community.akamai.steamstatic.com/economy/image/i0CoZ81Ui0m-9KwlBY1L_18myuGuq1wfhWSaZgMttyVfPaERSR0Wqmu7LAocGJKz2lu_XsnXwtmkJjSU91dh8bj35VTqVBP4io_frncVtqv7MPE8JaHHCj_Dl-wk4-NtFirikURy4jiGwo2udHqVaAEjDZp3EflK7EeSMnMs4w/360fx360f"
    },
}


def parse_steam_price(raw_price: str | None) -> float | None:
    """Parse Steam Market formatted prices like '17,40zł', '1 234,56 zł', or '1,234.56'."""
    if not raw_price or not isinstance(raw_price, str):
        return None

    cleaned = raw_price.replace("\xa0", "").replace(" ", "").strip()
    cleaned = re.sub(r"[^\d.,-]", "", cleaned)
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        # Whichever separator comes last is the decimal separator
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")

    try:
        value = float(cleaned)
    except ValueError:
        return None

    return round(value, 3) if value > 0 else None


def get_or_create_case(name: str, info: dict) -> Case:
    case = Case.query.filter_by(market_code=info["code"]).first()
    if case is None:
        case = Case(name=name, market_code=info["code"], image_url=info.get("image"))
        db.session.add(case)
        db.session.flush()
    elif not case.image_url and info.get("image"):
        case.image_url = info["image"]
    return case


def seed_cases_in_db() -> None:
    """Ensure all configured cases exist in the database."""
    for name, info in cases.items():
        get_or_create_case(name, info)
    db.session.commit()


def fetch_case_price(
    market_code: str,
    session: requests.Session | None = None,
    max_retries: int = 3,
    base_backoff: float = 15.0,
    timeout: float = 15.0,
    sleep_fn=time.sleep,
) -> tuple[float | None, str]:
    """Fetch a single case price from Steam Market with 429 retry/backoff handling.

    Returns a tuple of ``(price, status)`` where status is one of:
    ``"ok"``, ``"rate_limited"``, ``"http_error"``, ``"invalid_json"``,
    ``"missing_price"``, ``"network_error"``.
    """
    client = session or requests.Session()
    url = PRICE_URL + market_code

    for attempt in range(max_retries + 1):
        try:
            response = client.get(url, headers=HEADERS, timeout=timeout)
        except requests.RequestException as exc:
            logger.error("Błąd sieci dla %s (próba %d/%d): %s", market_code, attempt + 1, max_retries + 1, exc)
            if attempt < max_retries:
                sleep_fn(base_backoff * (attempt + 1))
                continue
            return None, "network_error"

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            try:
                wait_seconds = float(retry_after) if retry_after else base_backoff * (2**attempt)
            except ValueError:
                wait_seconds = base_backoff * (2**attempt)

            logger.warning(
                "Steam 429 Too Many Requests dla %s (próba %d/%d). Czekam %.1fs.",
                market_code,
                attempt + 1,
                max_retries + 1,
                wait_seconds,
            )
            if attempt < max_retries:
                sleep_fn(wait_seconds)
                continue
            return None, "rate_limited"

        if response.status_code >= 500:
            logger.warning(
                "Steam błąd serwera %s dla %s (próba %d/%d).",
                response.status_code,
                market_code,
                attempt + 1,
                max_retries + 1,
            )
            if attempt < max_retries:
                sleep_fn(base_backoff * (attempt + 1))
                continue
            return None, "http_error"

        if response.status_code != 200:
            logger.warning(
                "Steam zwrócił status %s dla %s. Treść: %s",
                response.status_code,
                market_code,
                response.text[:200],
            )
            return None, "http_error"

        try:
            data = response.json()
        except ValueError:
            logger.warning("Niepoprawny JSON dla %s: %s", market_code, response.text[:200])
            return None, "invalid_json"

        if not isinstance(data, dict) or not data.get("success", True):
            logger.warning("Brak sukcesu w odpowiedzi Steam dla %s: %s", market_code, data)
            return None, "missing_price"

        raw_price = data.get("lowest_price") or data.get("median_price")
        price = parse_steam_price(raw_price)
        if price is None:
            logger.warning("Brak lub niepoprawna cena dla %s. Odpowiedź: %s", market_code, data)
            return None, "missing_price"

        return price, "ok"

    return None, "rate_limited"


def _already_recorded_on_date(case_id: int, day_start: datetime) -> PriceEntry | None:
    day_end = day_start + timedelta(days=1)
    return (
        PriceEntry.query.filter(
            PriceEntry.case_id == case_id,
            PriceEntry.recorded_at >= day_start,
            PriceEntry.recorded_at < day_end,
        )
        .order_by(PriceEntry.recorded_at.desc())
        .first()
    )


def update_prices_in_db(
    delay_seconds: float = 4.5,
    jitter_seconds: float = 1.5,
    skip_updated_today: bool = True,
    max_consecutive_rate_limits: int = 3,
    max_retries: int = 3,
    base_backoff: float = 15.0,
    target_date: datetime | None = None,
    session: requests.Session | None = None,
    sleep_fn=time.sleep,
) -> dict:
    """Fetch daily Steam Market prices for all cases and persist them in SQLite/SQLAlchemy.

    Commits after each case so partial runs retain progress, skips cases already updated
    on the same UTC day when ``skip_updated_today=True``, and aborts early on sustained
    HTTP 429 rate-limiting to avoid triggering a 24h IP ban.
    """
    day_start = (target_date or datetime.now(timezone.utc)).replace(
        hour=0, minute=0, second=0, microsecond=0, tzinfo=None
    )

    stats = {
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "rate_limited": 0,
        "aborted_early": False,
        "date": day_start.strftime("%Y-%m-%d"),
    }

    consecutive_rate_limits = 0
    own_session = session is None
    client = session or requests.Session()

    try:
        items = list(cases.items())
        for idx, (name, info) in enumerate(items):
            case = get_or_create_case(name, info)
            existing_today = _already_recorded_on_date(case.id, day_start)

            if skip_updated_today and existing_today is not None:
                stats["skipped"] += 1
                logger.info("Pomijam %s — cena z dnia %s już istnieje (%.2f zł).", name, stats["date"], float(existing_today.price))
                continue

            market_code = info["code"]
            logger.info("(%d/%d) Pobieram cenę dla: %s", idx + 1, len(items), name)

            price, status = fetch_case_price(
                market_code=market_code,
                session=client,
                max_retries=max_retries,
                base_backoff=base_backoff,
                sleep_fn=sleep_fn,
            )

            if status == "ok" and price is not None:
                consecutive_rate_limits = 0
                if existing_today is not None:
                    existing_today.price = price
                else:
                    db.session.add(PriceEntry(case_id=case.id, recorded_at=day_start, price=price))
                db.session.commit()
                stats["updated"] += 1
                logger.info("Zapisano %s: %.2f zł", name, price)
            else:
                db.session.rollback()
                stats["failed"] += 1
                if status == "rate_limited":
                    stats["rate_limited"] += 1
                    consecutive_rate_limits += 1
                    if consecutive_rate_limits >= max_consecutive_rate_limits:
                        stats["aborted_early"] = True
                        logger.error(
                            "Przerwano aktualizację po %d kolejnych błędach 429 (ochrona przed blokadą IP). "
                            "Zapisano dotąd %d skrzynek.",
                            consecutive_rate_limits,
                            stats["updated"],
                        )
                        break
                else:
                    consecutive_rate_limits = 0

            if idx < len(items) - 1 and delay_seconds > 0:
                pause = delay_seconds + (random.uniform(0, jitter_seconds) if jitter_seconds > 0 else 0.0)
                sleep_fn(pause)
    finally:
        if own_session:
            client.close()

    logger.info(
        "Aktualizacja zakończona (%s). Zapisano: %d, pominięto: %d, błędy: %d (429: %d).",
        stats["date"],
        stats["updated"],
        stats["skipped"],
        stats["failed"],
        stats["rate_limited"],
    )
    return stats


def load_latest_prices() -> dict:
    """Legacy helper kept for backwards compatibility."""
    if os.path.exists(LATEST_PRICES_FILE):
        with open(LATEST_PRICES_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    return {}


def load_data() -> dict:
    """Legacy helper kept for backwards compatibility."""
    if os.path.exists(FILENAME):
        with open(FILENAME, "r", encoding="utf-8") as file:
            return json.load(file)
    return {}
