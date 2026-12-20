from pathlib import Path
import hashlib, csv
root = Path(__file__).resolve().parent
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
checks = {}
for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
    h, p = line.split("  ", 1)
    assert p not in checks
    q = (root / p).resolve()
    assert q.is_relative_to(root) and q.is_file(), p
    assert digest(q) == h, p
    checks[p] = h
assert set(checks) == {str(p.relative_to(root)).replace(chr(92), "/") for p in root.rglob("*") if p.is_file() and p.name != "SHA256SUMS"}, "Unexpected or missing files"
with (root / "EVIDENCE-MANIFEST.csv").open(newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
assert len({r["path"] for r in rows}) == len(rows)
for r in rows:
    p = root / r["path"]
    assert checks[r["path"]] == r["sha256"]
    assert p.stat().st_size == int(r["bytes"])
print(f"Verified {len(checks)} checksums and {len(rows)} evidence records.")
