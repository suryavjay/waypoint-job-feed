"""Company name aliases and the public employer watchlist."""

import json
import re
from pathlib import Path


def company_key(name):
    text = re.sub(r"[^a-z0-9]", "", str(name).lower())
    aliases = {
        "nvidiacorporation": "nvidia",
        "imctrading": "imc",
        "susquehannainternationalgroup": "sig",
        "susquehanna": "sig",
        "jpmorganchaseco": "jpmorganchase",
        "jpmorgan": "jpmorganchase",
        "googlellc": "google",
        "metaplatforms": "meta",
        "amazoncom": "amazon",
        "hudsonrivertradingllc": "hudsonrivertrading",
        "americanexpresscompany": "americanexpress",
        "palantirtechnologies": "palantir",
        "towerresearchcapital": "towerresearch",
        "jumptradinggroup": "jumptrading",
        "susquehannainternationalgroupsig": "sig",
        "cadencedesignsystems": "cadence",
        "veeamsoftware": "veeam",
    }
    return aliases.get(text, text)


def targets(root):
    path = Path(root) / "data" / "target_companies.json"
    if not path.exists():
        path = Path(__file__).parent / "config" / "target_companies.json"
    return json.loads(path.read_text(encoding="utf-8"))
