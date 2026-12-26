#!/usr/bin/env python3
"""Verifier for the XAU-Events dataset.

Checks every title/recipe in Data.json against its per-title template:
  1. Data.json parses; every title has Achievements and a template file.
  2. Every replacement step has a known ReplacementType and non-empty Target.
  3. Rendering each recipe through the app's replacement chain produces valid
     JSON with no leftover REPLACE* tokens (the render is the authority: it
     judges splice commas and load-bearing crawler closers in template
     context, never the standalone string).
  4. Metadata f-trees that declare 2+ distinct fields carry Common Schema 4.0
     type codes (int leaves within 0-31). Single-field trees may carry
     semantic values (e.g. 1-based ordinals).

Exit code 0 = clean, 1 = failures found. --report prints the summary only.
"""
import argparse
import json
import os
import re
import sys
from json import JSONDecoder

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DECODER = JSONDecoder()
TOKEN = re.compile(r"REPLACE[A-Z0-9_]*")
def render(template, recipe):
    body = template
    for step in recipe.values():
        if not isinstance(step, dict):
            continue
        rtype = step.get("ReplacementType")
        target = str(step.get("Target", ""))
        if rtype == "Replace":
            body = body.replace(target, str(step.get("Replacement", "")))
        elif rtype in ("RangeInt", "RangeFloat"):
            body = body.replace(target, "1")
        elif rtype == "StupidFuckingLDAPTimestamp":
            body = body.replace(target, "133000000000000000")
        else:
            raise ValueError(f"unknown ReplacementType {rtype!r}")
    return (body.replace("REPLACETIME", "2026-12-26T00:00:00.0000000Z")
                .replace("REPLACESEQ", "1")
                .replace("REPLACEXUID", "1"))


def int_leaves(elem, out):
    if isinstance(elem, dict):
        for v in elem.values():
            int_leaves(v, out)
    elif isinstance(elem, list):
        for v in elem:
            int_leaves(v, out)
    elif isinstance(elem, (int, float)) and not isinstance(elem, bool):
        out.append(elem)


def field_key_names(elem, names):
    if not isinstance(elem, dict):
        return
    for section in ("properties", "measurements"):
        sub = elem.get(section)
        if isinstance(sub, dict) and isinstance(sub.get("f"), dict):
            names.update(sub["f"])
    for v in elem.values():
        if isinstance(v, (dict, list)):
            field_key_names(v, names)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="summary only")
    args = ap.parse_args()

    errors = []
    data_path = os.path.join(ROOT, "Data.json")
    try:
        data = json.load(open(data_path, encoding="utf-8"))
    except Exception as e:
        print(f"FATAL: Data.json does not parse: {e}")
        return 1

    titles = [t for t in data if t != "SupportedTitleIDs"]
    stids = {str(x) for x in data.get("SupportedTitleIDs", [])}

    for t in titles:
        td = data[t]
        if not isinstance(td, dict) or "Achievements" not in td:
            errors.append(f"{t}: entry is not a title object with Achievements")
            continue
        template_path = os.path.join(ROOT, f"{t}.json")
        if not os.path.exists(template_path):
            errors.append(f"{t}: template {t}.json missing")
            continue
        template = open(template_path, encoding="utf-8").read()

        for key, recipe in td["Achievements"].items():
            label = f"{t}/{key}"
            for step_name, step in recipe.items():
                if not isinstance(step, dict):
                    continue
                rtype = step.get("ReplacementType")
                if rtype not in ("Replace", "RangeInt", "RangeFloat",
                                 "StupidFuckingLDAPTimestamp"):
                    errors.append(f"{label}: bad ReplacementType {rtype!r} in {step_name}")
                if rtype == "Replace" and not str(step.get("Target", "")).strip():
                    errors.append(f"{label}: empty Replace target in {step_name}")


            # render check: this is the authority; it validates splice context
            try:
                body = render(template, recipe)
            except ValueError as e:
                errors.append(f"{label}: {e}")
                continue
            try:
                json.loads(body)
            except Exception as e:
                errors.append(f"{label}: rendered event is not valid JSON: {e}")
                continue
            if "REPLACE" in body:
                leftover = sorted(set(TOKEN.findall(body)))
                # a leftover token inside a rendered envelope means the recipe
                # does not cover a placeholder the template carries
                errors.append(f"{label}: rendered event still contains placeholders: {leftover}")

            md = (recipe.get("MetaDataReplacement") or {}).get("Replacement", "")
            if md.strip().startswith("{"):
                obj = None
                try:
                    obj, idx = DECODER.raw_decode(md.strip())
                    if md.strip()[idx:].strip().strip(","):
                        obj = None
                except Exception:
                    obj = None
                if obj is not None:
                    names = set()
                    field_key_names(obj.get("f"), names)
                    if len(names) > 1:
                        leaves = []
                        for section in ("properties", "measurements"):
                            sub = (obj.get("f") or {}).get(section)
                            if isinstance(sub, dict) and isinstance(sub.get("f"), dict):
                                int_leaves(sub["f"], leaves)
                        bad = sorted({v for v in leaves if v < 0 or v > 31})
                        if bad:
                            errors.append(
                                f"{label}: multi-field metadata tree carries non-type-code "
                                f"values {bad} (Common Schema 4.0 field type codes only)")

    orphans = stids - set(titles)
    if orphans:
        errors.append(f"SupportedTitleIDs lists titles without entries: {sorted(orphans)[:5]}")

    if args.report:
        print(f"titles: {len(titles)} | errors: {len(errors)}")
    for e in errors:
        print("ERROR:", e)
    print(f"verify_data: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
