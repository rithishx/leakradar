"""Filter Natural Earth 50m countries to the project's Europe list, clip to a
Europe bounding box (drops overseas territories), round coordinates, and write
a compact JSON: {"CC": [[ [lon,lat], ... ring ], ...], ...}
"""
import json

EUROPE = {
    "AD", "AL", "AT", "BA", "BE", "BG", "BY", "CH", "CY", "CZ", "DE", "DK", "EE", "ES",
    "FI", "FO", "FR", "GB", "GG", "GI", "GR", "HR", "HU", "IE", "IM", "IS", "IT", "JE",
    "LI", "LT", "LU", "LV", "MC", "MD", "ME", "MK", "MT", "NL", "NO", "PL", "PT", "RO",
    "RS", "SE", "SI", "SK", "SM", "UA", "VA", "XK",
}
# Natural Earth quirk: a few countries have ISO_A2 = "-99"; fall back on ADM0_A3.
A3_TO_A2 = {"FRA": "FR", "NOR": "NO", "KOS": "XK"}

# Europe window: lon -25..45, lat 34..72 (keeps Iceland and Cyprus, drops
# French Guiana, the Canaries, Svalbard etc.)
LON = (-25.0, 45.0)
LAT = (34.0, 72.0)


def ring_in_window(ring):
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    cx = sum(lons) / len(lons)
    cy = sum(lats) / len(lats)
    return LON[0] <= cx <= LON[1] and LAT[0] <= cy <= LAT[1]


def thin(ring, keep_every=1):
    out = [[round(x, 2), round(y, 2)] for x, y in ring]
    # drop consecutive duplicates created by rounding
    dedup = [out[0]]
    for p in out[1:]:
        if p != dedup[-1]:
            dedup.append(p)
    return dedup


def main():
    gj = json.load(open("ne50.geojson"))
    out = {}
    for f in gj["features"]:
        pr = f["properties"]
        a2 = pr.get("ISO_A2_EH") or pr.get("ISO_A2")
        if not a2 or a2 == "-99":
            a2 = A3_TO_A2.get(pr.get("ADM0_A3", ""), None)
        if a2 not in EUROPE:
            continue
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        rings = []
        for poly in polys:
            outer = poly[0]
            if not ring_in_window(outer):
                continue
            r = thin(outer)
            if len(r) >= 4:
                rings.append(r)
        if rings:
            out[a2] = rings
    missing = sorted(EUROPE - set(out))
    print("countries:", len(out), "missing:", missing)
    json.dump(out, open("europe.json", "w"), separators=(",", ":"))
    import os
    print("europe.json bytes:", os.path.getsize("europe.json"))


if __name__ == "__main__":
    main()
