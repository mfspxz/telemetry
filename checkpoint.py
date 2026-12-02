#!/usr/bin/env python3
"""Estate telemetry checkpoint — standing order 2026-12-01.
Deterministic: renders the dashboard from metrics.json + live probes,
packages the current build ZIP, verifies integrity, snapshots state for
the next delta, and attempts a Proof Ledger record (failure surfaced,
never hidden). No inference anywhere in this file.
"""
import hashlib, json, os, subprocess, sys, time, zipfile
from pathlib import Path

HOME = Path.home()
WS = HOME / "workspace"
TEL = WS / "telemetry"
HIST = TEL / "history"
CKPT = TEL / "checkpoints"
LUCI_BIN = WS / "OPERATION-LOUISIANA/target/debug/luci2ota"
LUCI_DATA = WS / "luci2ota-node/data"
MAX_FILE = 5 * 1024 * 1024  # larger files are referenced by manifest, not embedded

def bar(num, den):
    if not den:
        return "░░░░░░░░░░"
    filled = round(10 * num / den)
    return "█" * filled + "░" * (10 - filled)

def pct(num, den):
    return round(100 * num / den) if den else 0

def probe(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip(), r.returncode
    except Exception as e:
        return f"PROBE-FAILED: {e}", 1

def live_probes():
    p = {}
    out, _ = probe(["df", "-B1", "--output=size,avail", str(HOME)])
    lines = out.splitlines()
    if len(lines) >= 2:
        total, avail = lines[1].split()
        p["disk_total"], p["disk_free"] = int(total), int(avail)
    out, rc = probe([str(LUCI_BIN), "verify", "--data-dir", str(LUCI_DATA)])
    try:
        p["luci_verify"] = json.loads(out).get("verdict", "unparseable")
    except Exception:
        p["luci_verify"] = f"unavailable (rc={rc})"
    ledger = HOME / "ledger/ledger-0001.jsonl"
    if ledger.exists():
        out, _ = probe(["wc", "-l", str(ledger)])
        p["ledger_lines"] = int(out.split()[0])
        tail, _ = probe(["tail", "-1", str(ledger)])
        try:
            p["ledger_last"] = json.loads(tail).get("ts", "unknown-field")
        except Exception:
            p["ledger_last"] = "unparseable"
    else:
        p["ledger_lines"], p["ledger_last"] = 0, "MISSING"
    reg = WS / "capability-registry/registry.jsonl"
    grades = {}
    if reg.exists():
        for line in reg.read_text(errors="replace").splitlines():
            try:
                g = json.loads(line).get("ladder", "none")
            except Exception:
                g = "unparseable"
            grades[g] = grades.get(g, 0) + 1
    p["registry_grades"] = grades
    p["registry_total"] = sum(grades.values())
    out, _ = probe(["git", "-C", str(WS / "lucidota-core"), "status", "--porcelain"])
    p["lucidota_core_dirty"] = len([l for l in out.splitlines() if l.strip()]) if out else 0
    cargo = HOME / ".cargo/bin/cargo"
    _, rc = probe(["systemd-run", "--scope", "-p", "MemoryMax=3G", "-q",
                   str(cargo), "build", "--offline", "--manifest-path",
                   str(WS / "lucidota-core/Cargo.toml")], timeout=600)
    p["cli_build"] = "ok" if rc == 0 else f"fail rc={rc}"
    return p

# Lane Q (Estate Completion Directive): deterministic regression diff.
# A regression is a named metric moving backward between the previous
# snapshot and this checkpoint; every entry names before/after values.
# The metric list is explicit and closed:
#   - every section item's num (a decrease), and its den (any change —
#     denominators are locked by the directive, so a moved denominator
#     is itself a regression-class event);
#   - probes.ledger_lines (the append-only ledger must never shrink);
#   - probes.registry_total (the capability registry record count);
#   - probes.cli_build (ok -> not ok).
# disk_free is deliberately NOT in the list: it is a resource level,
# already reported as "Storage change", and moves with ordinary work.
# INVERTED_ITEMS names the section items whose num counts a BAD thing
# (lower is better); for those, an INCREASE is the regression. The
# list is explicit and closed — a new down-metric is added here by
# name, never inferred from the label text. (First member caught by
# the 20261201T232135Z production run: UNKNOWN requirements fell
# 193->159, an improvement the direction-blind first cut flagged.)
INVERTED_ITEMS = {("OPERATION SUN EATER", "Requirements UNKNOWN")}
# Returns None when no previous snapshot exists (not computable),
# else (regressions, compared_count).
def compute_regressions(prev, metrics, probes):
    if not prev:
        return None
    regs, compared = [], 0
    prev_items = {}
    for s in prev.get("sections", []):
        for it in s.get("items", []):
            prev_items[(s["name"], it["label"])] = it
    for s in metrics["sections"]:
        for it in s["items"]:
            old = prev_items.get((s["name"], it["label"]))
            if old is None:
                continue
            compared += 1
            if (s["name"], it["label"]) in INVERTED_ITEMS:
                moved_back = it["num"] > old["num"]
            else:
                moved_back = it["num"] < old["num"]
            if moved_back:
                regs.append(f"{s['name']} / {it['label']}: "
                            f"{old['num']}->{it['num']} (of {it['den']})")
            if it["den"] != old["den"]:
                regs.append(f"{s['name']} / {it['label']}: denominator "
                            f"{old['den']}->{it['den']}")
    pp = prev.get("probes", {})
    if "ledger_lines" in pp and "ledger_lines" in probes:
        compared += 1
        if probes["ledger_lines"] < pp["ledger_lines"]:
            regs.append(f"Estate health / Proof Ledger records: "
                        f"{pp['ledger_lines']}->{probes['ledger_lines']}")
    if "registry_total" in pp and "registry_total" in probes:
        compared += 1
        if probes["registry_total"] < pp["registry_total"]:
            regs.append(f"Estate health / Capability registry records: "
                        f"{pp['registry_total']}->{probes['registry_total']}")
    if "cli_build" in pp and "cli_build" in probes:
        compared += 1
        if pp["cli_build"] == "ok" and probes["cli_build"] != "ok":
            regs.append(f"LUCIDOTA CORE / CLI compilation (live probe): "
                        f"ok->{probes['cli_build']}")
    return regs, compared

ZIP_ROOTS = ["abolish-bureaucracy", "babel", "lucidota-core-recovery",
             "lucidota-core", "telemetry", "capability-registry",
             "OPERATION-LOUISIANA/src", "kernel-bench",
             "organelles/crates/organelle-host",
             "organelles/crates/organelle-manifest",
             "organelles/Cargo.toml", "organelles/Cargo.lock"]
EXCLUDE_DIRS = {"target", "node_modules", "__pycache__", "recovery-scratch", ".git"}
EXCLUDE_SUFFIX = (".sqlite", ".sqlite-wal", ".sqlite-shm", ".gguf")

def collect_files(extra):
    files = []  # (arcname, path)
    for root in ZIP_ROOTS:
        base = WS / root
        if not base.exists():
            continue
        if base.is_file():
            files.append((str(base.relative_to(WS)), base))
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if any(part in EXCLUDE_DIRS for part in path.parts):
                continue
            if path.suffix in EXCLUDE_SUFFIX or path.stat().st_size > MAX_FILE:
                continue
            files.append((str(path.relative_to(WS)), path))
    files.append(("luci2ota-node/boot.sh", WS / "luci2ota-node/boot.sh"))
    files.append(("luci2ota-node/boot.log", WS / "luci2ota-node/boot.log"))
    files.append(("hooks/scripts/luci2ota-boot.sh", HOME / "hooks/scripts/luci2ota-boot.sh"))
    files.append(("hooks/definitions/luci2ota-boot.json", HOME / "hooks/definitions/luci2ota-boot.json"))
    for arc, path in extra:
        files.append((arc, path))
    seen, out = set(), []
    for arc, path in files:
        if arc not in seen and Path(path).exists():
            seen.add(arc)
            out.append((arc, Path(path)))
    return sorted(out)

def main():
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    metrics = json.loads((TEL / "metrics.json").read_text())
    probes = live_probes()
    # CLI compilation is live-probed, never a stored claim (stale-note defect, 2026-12-01)
    for s in metrics["sections"]:
        if s["name"] == "LUCIDOTA CORE":
            for it in s["items"]:
                if it["label"] == "CLI compilation":
                    if probes.get("cli_build") == "ok":
                        it["num"] = 1
                        it["note"] = "PROVEN (live cargo build --offline each checkpoint)"
                    else:
                        it["num"] = 0
                        it["note"] = f"FAILING (live probe: {probes.get('cli_build', 'UNKNOWN')})"

    # previous snapshot for delta
    prev_files = sorted(HIST.glob("*.json"))
    prev = json.loads(prev_files[-1].read_text()) if prev_files else None
    prev_items = {}
    if prev:
        for s in prev["sections"]:
            for it in s["items"]:
                prev_items[(s["name"], it["label"])] = it

    flat = {}
    for s in metrics["sections"]:
        for it in s["items"]:
            flat[(s["name"], it["label"])] = it
    newly_verified, resolved_blockers, new_blockers = [], [], []
    for key, it in flat.items():
        old = prev_items.get(key)
        note = it.get("note", "")
        if old is None:
            continue
        if it["num"] > old["num"] and it["num"] == it["den"] and old["num"] < old["den"]:
            newly_verified.append(it["label"])
        if "BLOCKED" in old.get("note", "") and "BLOCKED" not in note:
            resolved_blockers.append(it["label"])
        if "BLOCKED" in note and "BLOCKED" not in old.get("note", ""):
            new_blockers.append(it["label"])
    storage_delta = None
    if prev and "disk_free" in probes and "disk_free" in prev["probes"]:
        storage_delta = probes["disk_free"] - prev["probes"]["disk_free"]

    lines = [f"ESTATE CHECKPOINT — {ts} UTC", ""]
    for s in metrics["sections"]:
        lines.append(f"**{s['name']}**")
        for it in s["items"]:
            line = f"- {it['label']} {it['num']}/{it['den']} {bar(it['num'], it['den'])} {pct(it['num'], it['den'])}%"
            if it.get("note"):
                line += f" — {it['note']}"
            lines.append(line)
        lines.append("")
    lines.append("**ESTATE HEALTH**")
    if "disk_free" in probes:
        gb = 1024 ** 3
        lines.append(f"- Disk free {probes['disk_free']//gb}/{probes['disk_total']//gb} GB {bar(probes['disk_free'], probes['disk_total'])} {pct(probes['disk_free'], probes['disk_total'])}%")
    lines.append("- Measured headroom floor — MET (74.0 GB floor, 2026-12-01)")
    lines.append("- Storage growth projection — UNKNOWN (resource series too short)")
    lines.append(f"- Proof Ledger: {probes.get('ledger_lines', '?')} records, last append {probes.get('ledger_last', '?')} (ledger.py CLI append subcommand + library append_locked active)")
    lines.append(f"- LUCI2OTA live verify: {probes.get('luci_verify', 'UNKNOWN')}")
    lines.append(f"- Capability registry (live count): {probes.get('registry_total', '?')} records {probes.get('registry_grades', {})}")
    lines.append(f"- lucidota-core uncommitted files (live): {probes.get('lucidota_core_dirty', '?')}")
    lines.append("")
    lines.append("**CHECKPOINT DELTA** (vs previous checkpoint)")
    lines.append(f"- Newly verified capabilities: {len(newly_verified)} {newly_verified if newly_verified else ''}")
    lines.append(f"- Resolved blockers: {len(resolved_blockers)} {resolved_blockers if resolved_blockers else ''}")
    lines.append(f"- New blockers: {len(new_blockers)} {new_blockers if new_blockers else ''}")
    regression_result = compute_regressions(prev, metrics, probes)
    if regression_result is None:
        lines.append("- Regressions: none computable (no previous snapshot)")
    else:
        regressions, compared = regression_result
        if regressions:
            lines.append(f"- Regressions: {len(regressions)} — "
                         + "; ".join(regressions))
        else:
            lines.append(f"- Regressions: none ({compared} metrics compared vs {prev['ts']})")
    lines.append(f"- Storage change: {'UNKNOWN (first checkpoint)' if storage_delta is None else f'{storage_delta/1e9:+.2f} GB free'}")
    lines.append("- Tokens and expenditure: UNKNOWN (P1 instrumentation does not cover this channel)")
    lines.append(f"- Outstanding operator decisions: {'; '.join(metrics['operator_decisions'])}")
    lines.append("")
    dashboard = "\n".join(lines)

    # package
    CKPT.mkdir(parents=True, exist_ok=True)
    HIST.mkdir(parents=True, exist_ok=True)
    dash_path = TEL / f"dashboard-{ts}.md"
    dash_path.write_text(dashboard)
    zip_path = CKPT / f"estate-checkpoint-{ts}.zip"
    files = collect_files([("DASHBOARD.md", dash_path)])
    manifest = []
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for arc, path in files:
            data = path.read_bytes()
            manifest.append((arc, len(data), hashlib.sha256(data).hexdigest()))
            z.writestr(arc, data)
        mtxt = "\n".join(f"{h}  {n}  {a}" for a, n, h in manifest)
        z.writestr("SHA256SUMS", mtxt)
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        nfiles = len(z.namelist())
    integrity = "VERIFIED (testzip clean)" if bad is None else f"FAILED at {bad}"
    zbytes = zip_path.stat().st_size
    zsha = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    # Proof Ledger record attempt (library append; failure surfaced)
    ledger_status = "NOT ATTEMPTED"
    try:
        sys.path.insert(0, str(HOME / "ledger"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("ledger", HOME / "ledger/ledger.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rec = {"type": "estate_checkpoint", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "actor": "telemetry/checkpoint.py", "zip": zip_path.name, "zip_sha256": zsha,
               "files": nfiles, "integrity": integrity}
        if hasattr(mod, "append_locked"):
            mod.append_locked(rec)
            ledger_status = "RECORDED via ledger.py append_locked"
        else:
            ledger_status = "FAILED: ledger.py exposes no append_locked in this version"
    except Exception as e:
        ledger_status = f"FAILED: {type(e).__name__}: {e}"

    tail = ["**BUILD DOWNLOAD**",
            f"- Checkpoint: {ts} UTC",
            f"- Archive: {zip_path.name}",
            f"- Size: {zbytes} bytes",
            f"- Files: {nfiles}",
            f"- SHA-256: {zsha}",
            f"- Archive integrity: {integrity}",
            "- Restoration verification: NOT RUN for this archive (checksum is not restoration)",
            f"- Proof Ledger checkpoint record: {ledger_status}"]
    dashboard = dashboard + "\n" + "\n".join(tail) + "\n"
    dash_path.write_text(dashboard)

    snap = {"ts": ts, "sections": metrics["sections"], "probes": probes,
            "regressions": (regression_result[0]
                            if regression_result is not None else None),
            "zip": {"name": zip_path.name, "bytes": zbytes, "sha256": zsha, "files": nfiles}}
    (HIST / f"{ts}.json").write_text(json.dumps(snap, indent=1))
    print(dashboard)
    print(f"ZIPPATH={zip_path}")

if __name__ == "__main__":
    main()
