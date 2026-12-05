#!/usr/bin/env python3
"""Auxiliary dataset builder for KAIStream (depots, consists, and alerts)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = ROOT_DIR / "public" / "data"
DEFAULT_SOURCE_DIR = ROOT_DIR / ".cache" / "aux_sources"

JAVA_BOUNDS = (-9.0, -5.5, 105.0, 115.0)

KIND_LABELS = {
    "K1": "Eksekutif",
    "K2": "Bisnis",
    "K3": "Ekonomi",
    "M1": "Kereta Makan",
    "MP3": "Kereta Makan & Pembangkit",
    "KMP3": "Kereta Makan & Pembangkit",
    "P": "Pembangkit",
    "B": "Bagasi",
    "T1": "Panoramic / Wisata",
    "VIP": "VIP / Kereta Istimewa",
    "LUXURY": "Luxury Sleeper",
    "COMPARTMENT": "Suite Class Compartment",
    "CR400AF": "Kereta Cepat Whoosh",
    "KRL": "Kereta Rel Listrik",
    "KRDE": "Kereta Rel Diesel Elektrik",
}


def load_optional_seed(source_dir: Path, filename: str) -> Any | None:
    """Load `data` payload from an optional seed JSON file if it exists."""
    seed_path = source_dir / filename
    if not seed_path.is_file():
        return None
    with seed_path.open("r", encoding="utf-8") as f:
        return json.load(f).get("data")


def write_json_atomic(path: Path, payload: Any, **dump_kwargs: Any) -> None:
    """Write JSON atomically via a temporary file in the target directory."""
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, **dump_kwargs)
    tmp_path.replace(path)


def build_depots(source_dir: Path, output_dir: Path) -> None:
    """Generate `depots.json` from seed data filtered to Java bounds."""
    raw_depots = load_optional_seed(source_dir, "depots.json")
    out_path = output_dir / "depots.json"
    if raw_depots is None:
        print(f"Skipping depots.json: optional seed not found in {source_dir} (keeping existing file).")
        return

    lat_min, lat_max, lon_min, lon_max = JAVA_BOUNDS
    depots = []
    for d in raw_depots:
        lat = d.get("lat")
        lng = d.get("lng")
        if not (lat and lng and lat_min <= lat <= lat_max and lon_min <= lng <= lon_max):
            continue

        code = str(d.get("code") or "").upper().strip()
        name = str(d.get("name") or "").strip()
        loc = str(d.get("location") or "")

        cat = "locomotive"
        if "Tegalluar" in name or code == "TGRD":
            cat = "highspeed"
        elif "KRL" in name or code in ["DP", "BOO", "BUD", "SK"]:
            cat = "commuter"
        elif "LRT" in name or "MRT" in name or code in ["LBB", "KPG", "JTM"]:
            cat = "lrt_mrt"
        elif "Balai Yasa" in name or "Mekanik" in name or "Perawatan" in name or code in ["TG", "PWS", "NBO", "MRI"]:
            cat = "maintenance"

        parts = [p.strip() for p in loc.split(",") if p.strip()]
        city = parts[0] if len(parts) > 0 else name
        province = parts[1] if len(parts) > 1 else "Pulau Jawa"

        depots.append({
            "code": code,
            "name": name,
            "fullName": d.get("full_name") or name,
            "city": city,
            "province": province,
            "lat": round(lat, 6),
            "lon": round(lng, 6),
            "category": cat,
            "locomotives": int(d.get("locos") or 0),
            "activeLocomotives": int(d.get("active") or 0),
            "cars": int(d.get("cars") or 0),
        })

    depots.sort(key=lambda x: x["name"])
    write_json_atomic(out_path, depots, ensure_ascii=False, indent=2)
    print(f"Generated depots.json: {len(depots)} depots.")


def _detect_loco_model(notes: str) -> str:
    """Resolve locomotive class from assignment notes."""
    for model_key, label in (
        ("CC 206", "CC 206"),
        ("CC 201", "CC 201"),
        ("CC 203", "CC 203"),
        ("KRDE", "KRDE INKA"),
        ("CC 204", "CC 204"),
        ("CC 300", "CC 300"),
    ):
        if model_key in notes:
            return label
    return "CC 206"


def build_consists(source_dir: Path, output_dir: Path) -> None:
    """Generate `consists.json` merging reported consists with standard Java formations."""
    out_path = output_dir / "consists.json"
    timetable_path = output_dir / "timetable.json"
    if not timetable_path.is_file():
        print(f"Skipping consists.json: {timetable_path} not found.")
        return

    raw_rk = load_optional_seed(source_dir, "rangkaian.json") or {}
    raw_la = load_optional_seed(source_dir, "loco_assignments.json") or {}
    with timetable_path.open("r", encoding="utf-8") as f:
        timetable = json.load(f)

    consists: dict[str, dict[str, Any]] = {}
    preserving_existing = not raw_rk and out_path.is_file()
    if preserving_existing:
        # Preserve previously built consists (including reported ones) when seed files are absent.
        with out_path.open("r", encoding="utf-8") as f:
            existing = json.load(f)
        if isinstance(existing, dict):
            consists = dict(existing)

    for train_key, val in raw_rk.items():
        t_num = str(train_key).strip()
        raw_cars = val.get("kereta", [])
        if not raw_cars:
            continue

        formation = []
        for c in raw_cars:
            kind = str(c.get("k") or "K").upper().strip()
            label = KIND_LABELS.get(kind, f"Kereta {kind}")
            item: dict[str, str] = {"kind": kind, "label": label}
            if c.get("n"):
                item["carNumber"] = str(c["n"]).strip()
            if c.get("v"):
                item["variant"] = str(c["v"]).strip()
            formation.append(item)

        notes = str((raw_la.get(t_num) or {}).get("notes") or "")
        consists[t_num] = {
            "trainNumber": t_num,
            "locomotiveModel": _detect_loco_model(notes),
            "formation": formation,
            "totalCars": len(formation),
            "source": "reported",
        }

    for trip in timetable:
        t_id = trip["id"]
        t_num = trip["number"]
        cat = trip["category"]
        name = trip["name"].lower()
        is_prameks = "prameks" in name or "prambanan" in name
        force_standard = cat in ("highspeed", "commuter", "airport") or is_prameks

        if preserving_existing and t_num in consists:
            continue

        digits = "".join(c for c in t_num if c.isdigit())
        if not force_standard and (t_num in consists or (digits and digits in consists) or t_id in consists):
            if t_num not in consists:
                fallback_src = consists.get(digits) or consists.get(t_id)
                if fallback_src:
                    consists[t_num] = {**fallback_src, "trainNumber": t_num}
            continue

        if cat == "highspeed":
            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": "CR400AF Whoosh",
                "locomotivePlate": "KCIC CR400AF EMU-8",
                "locomotiveDepot": "TGRD",
                "formation": [
                    {"kind": "VIP", "label": "First Class (Kereta 1)"},
                    {"kind": "K1", "label": "Second Class (Kereta 2)"},
                    {"kind": "K1", "label": "Second Class (Kereta 3)"},
                    {"kind": "K1", "label": "Second Class (Kereta 4)"},
                    {"kind": "M1", "label": "Restorasi (Kereta 5)"},
                    {"kind": "K1", "label": "Second Class (Kereta 6)"},
                    {"kind": "K1", "label": "Second Class (Kereta 7)"},
                    {"kind": "VIP", "label": "First Class (Kereta 8)"},
                ],
                "totalCars": 8,
                "source": "official_gapeka",
            }
        elif cat == "commuter":
            num_cars = 10 if "rangkas" not in name else 12
            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": "KRL Commuter Line",
                "locomotivePlate": f"JR 205 / Tokyo Metro ({num_cars} SF)",
                "formation": [{"kind": "KRL", "label": f"KRL Kereta {i+1}"} for i in range(num_cars)],
                "totalCars": num_cars,
                "source": "standard_formation",
            }
        elif cat == "airport":
            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": "KRDE Bandara",
                "locomotivePlate": "KRDE INKA EA201",
                "formation": [{"kind": "KRDE", "label": f"Kereta Bandara {i+1}"} for i in range(6)],
                "totalCars": 6,
                "source": "standard_formation",
            }
        elif is_prameks:
            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": "KRDE Prameks",
                "locomotivePlate": "KRDE INKA ME201 / ME204",
                "formation": [{"kind": "KRDE", "label": f"Kereta Prameks {i+1}"} for i in range(4)],
                "totalCars": 4,
                "source": "standard_formation",
            }
        elif cat == "local":
            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": "CC 201 / CC 203",
                "formation": [
                    {"kind": "K3", "label": f"Ekonomi Lokal K3-{i+1}"} for i in range(5)
                ] + [
                    {"kind": "MP3", "label": "Kereta Makan & Pembangkit MP3"},
                ],
                "totalCars": 6,
                "source": "standard_formation",
            }
        else:
            if any(w in name for w in [
                "argo", "anggrek", "lawu", "dwipangga", "bromo", "wilis",
                "sembrani", "manahan", "turangga", "gajayana", "taksaka",
                "brawijaya", "parahyangan", "pandalungan",
            ]):
                formation = [
                    {"kind": "P", "label": "Kereta Pembangkit"},
                    {"kind": "K1", "label": "Eksekutif New Generation 1"},
                    {"kind": "K1", "label": "Eksekutif New Generation 2"},
                    {"kind": "K1", "label": "Eksekutif New Generation 3"},
                    {"kind": "M1", "label": "Kereta Makan / Restorasi"},
                    {"kind": "K1", "label": "Eksekutif New Generation 4"},
                    {"kind": "K1", "label": "Eksekutif New Generation 5"},
                    {"kind": "K1", "label": "Eksekutif New Generation 6"},
                    {"kind": "K1", "label": "Eksekutif New Generation 7"},
                ]
                loco = "CC 206"
            elif any(w in name for w in [
                "jayabaya", "lodaya", "harina", "malabar", "singasari",
                "brantas", "kertajaya", "matarmaja", "progo", "sangkuriang", "pandawa",
            ]):
                formation = [
                    {"kind": "P", "label": "Kereta Pembangkit"},
                    {"kind": "K1", "label": "Eksekutif 1"},
                    {"kind": "K1", "label": "Eksekutif 2"},
                    {"kind": "K1", "label": "Eksekutif 3"},
                    {"kind": "M1", "label": "Kereta Makan / Restorasi"},
                    {"kind": "K3", "label": "Ekonomi Premium 1"},
                    {"kind": "K3", "label": "Ekonomi Premium 2"},
                    {"kind": "K3", "label": "Ekonomi Premium 3"},
                    {"kind": "K3", "label": "Ekonomi Premium 4"},
                ]
                loco = "CC 206"
            elif any(w in name for w in ["majapahit", "jaka tingkir"]):
                formation = [
                    {"kind": "P", "label": "Kereta Pembangkit"},
                    {"kind": "M1", "label": "Kereta Makan / Restorasi"},
                    {"kind": "K3", "label": "Ekonomi New Generation 1"},
                    {"kind": "K3", "label": "Ekonomi New Generation 2"},
                    {"kind": "K3", "label": "Ekonomi New Generation 3"},
                    {"kind": "K3", "label": "Ekonomi New Generation 4"},
                    {"kind": "K3", "label": "Ekonomi New Generation 5"},
                    {"kind": "K3", "label": "Ekonomi New Generation 6"},
                ]
                loco = "CC 206"
            else:
                formation = [
                    {"kind": "MP3", "label": "Kereta Makan & Pembangkit"},
                    {"kind": "K3", "label": "Ekonomi 1"},
                    {"kind": "K3", "label": "Ekonomi 2"},
                    {"kind": "K3", "label": "Ekonomi 3"},
                    {"kind": "K3", "label": "Ekonomi 4"},
                    {"kind": "K3", "label": "Ekonomi 5"},
                    {"kind": "K3", "label": "Ekonomi 6"},
                ]
                loco = "CC 201 / CC 203"

            consists[t_num] = {
                "trainNumber": t_num,
                "locomotiveModel": loco,
                "formation": formation,
                "totalCars": len(formation),
                "source": "standard_formation",
            }

    write_json_atomic(out_path, consists, ensure_ascii=False)
    print(f"Generated consists.json: {len(consists)} train consists.")


def build_alerts(source_dir: Path, output_dir: Path) -> None:
    """Generate `alerts.json` from operational disruption notices."""
    raw_alerts = load_optional_seed(source_dir, "info_lintas.json")
    out_path = output_dir / "alerts.json"
    if raw_alerts is None:
        print(f"Skipping alerts.json: optional seed not found in {source_dir} (keeping existing file).")
        return

    alerts = []
    for idx, a in enumerate(raw_alerts, 1):
        desc = a.get("description") or ""
        cleaned_desc = "\n".join(line.strip() for line in desc.splitlines() if line.strip())

        cat = a.get("category", "gangguan")
        if cat not in ["gangguan", "keterlambatan", "rekayasa", "perawatan"]:
            cat = "gangguan"

        sev = a.get("severity", "info")
        if sev not in ["info", "warning", "emergency"]:
            sev = "info"

        alerts.append({
            "id": f"alert-{a.get('id', idx)}",
            "title": a.get("title", "Pemberitahuan Perjalanan"),
            "description": cleaned_desc,
            "location": a.get("location", "Lintas Jawa"),
            "category": cat,
            "severity": sev,
            "timestampWib": a.get("created_at", "2026-11-20 18:00:00"),
            "active": bool(a.get("is_active", True)),
            "source": a.get("reporter_name", "KAI Operational Feed"),
        })

    write_json_atomic(out_path, alerts, ensure_ascii=False, indent=2)
    print(f"Generated alerts.json: {len(alerts)} alerts.")


def update_metadata_hashes(output_dir: Path) -> None:
    """Refresh 12-char SHA-256 `fileHashes` in `metadata.json` for auxiliary JSON files."""
    meta_path = output_dir / "metadata.json"
    if not meta_path.is_file():
        return

    with meta_path.open("r", encoding="utf-8") as f:
        meta = json.load(f)
    hashes = meta.setdefault("fileHashes", {})
    for aux_name in ("depots.json", "consists.json", "alerts.json"):
        aux_path = output_dir / aux_name
        if aux_path.is_file():
            hashes[aux_name] = hashlib.sha256(aux_path.read_bytes()).hexdigest()[:12]
    write_json_atomic(meta_path, meta, indent=2)
    print("Updated fileHashes in metadata.json for auxiliary files.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build auxiliary railway JSON datasets for KAIStream.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(os.environ.get("KAISTREAM_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR),
        help="Target data directory (default: <repo>/public/data or KAISTREAM_OUTPUT_DIR).",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path(os.environ.get("KAISTREAM_AUX_SOURCE_DIR") or DEFAULT_SOURCE_DIR),
        help="Optional directory with seed JSON files (default: <repo>/.cache/aux_sources or KAISTREAM_AUX_SOURCE_DIR).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir: Path = args.output_dir.resolve()
    source_dir: Path = args.source_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    build_depots(source_dir, output_dir)
    build_consists(source_dir, output_dir)
    build_alerts(source_dir, output_dir)
    update_metadata_hashes(output_dir)


if __name__ == "__main__":
    main()
