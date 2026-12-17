"""Reference data: AS relationships (CAIDA) and AS country (RIR delegated files)."""
import bz2
import gzip

# Countries counted as "European" for the filter. A project decision: write it in
# docs/decisions.md and keep it the same for every experiment.
EUROPE = {
    "AD", "AL", "AT", "BA", "BE", "BG", "BY", "CH", "CY", "CZ", "DE", "DK", "EE", "ES",
    "FI", "FO", "FR", "GB", "GG", "GI", "GR", "HR", "HU", "IE", "IM", "IS", "IT", "JE",
    "LI", "LT", "LU", "LV", "MC", "MD", "ME", "MK", "MT", "NL", "NO", "PL", "PT", "RO",
    "RS", "SE", "SI", "SK", "SM", "UA", "VA", "XK",
}


def _open(path):
    if path.endswith(".bz2"):
        return bz2.open(path, "rt")
    if path.endswith(".gz"):
        return gzip.open(path, "rt")
    return open(path)


def load_rels(path):
    """CAIDA serial-2 file: lines 'provider|customer|-1|src' or 'peer|peer|0|src'.

    Returns rel[(a, b)] = relationship of a towards b: 'p2c', 'c2p' or 'p2p'.
    """
    rel = {}
    with _open(path) as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            a, b, t = line.split("|")[:3]
            a, b = int(a), int(b)
            if t.strip() == "-1":
                rel[(a, b)] = "p2c"
                rel[(b, a)] = "c2p"
            else:
                rel[(a, b)] = rel[(b, a)] = "p2p"
    return rel


def load_asn_country(paths):
    """RIR delegated-extended files: 'registry|cc|asn|start|count|date|status|...'."""
    country = {}
    for path in paths:
        with _open(path) as f:
            for line in f:
                parts = line.strip().split("|")
                if len(parts) < 7 or parts[2] != "asn" or not parts[3].isdigit():
                    continue
                cc, start, count = parts[1].upper(), int(parts[3]), int(parts[4])
                for asn in range(start, start + count):
                    country[asn] = cc
    return country


def european_asns(country):
    return {asn for asn, cc in country.items() if cc in EUROPE}


def load_as2org(path):
    """CAIDA AS-to-organisation file -> {asn: org_id}. Siblings share an org_id.

    Accepts the JSON Lines format (*.as-org2info.jsonl.gz: records with "type": "ASN")
    and the older pipe format (*.as-org2info.txt.gz: 'aut|changed|aut_name|org_id|...').
    Field names are read tolerantly; check the first lines of the file you download.
    """
    import json
    org = {}
    with _open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("{"):
                rec = json.loads(line)
                if str(rec.get("type", "")).upper() != "ASN":
                    continue
                asn = rec.get("asn") or rec.get("aut")
                oid = rec.get("organizationId") or rec.get("org_id") or rec.get("orgId")
            else:
                parts = line.split("|")
                if len(parts) < 4 or not parts[0].isdigit():
                    continue                      # organisation lines start with an org id
                asn, oid = parts[0], parts[3]
            if asn is not None and oid:
                try:
                    org[int(asn)] = str(oid)
                except ValueError:
                    pass
    return org
