"""พิมพ์ขนาดโปรแกรมที่ build แล้ว: โฟลเดอร์ระดับบน + ไฟล์ใหญ่สุด (ใช้ใน GitHub Actions)"""
import os, sys
from collections import Counter
root = sys.argv[1]
files = []
for dp, _, fs in os.walk(root):
    for f in fs:
        p = os.path.join(dp, f)
        try:
            files.append((os.path.getsize(p), os.path.relpath(p, root)))
        except OSError:
            pass
tot = sum(s for s, _ in files)
print(f"SIZE total {tot/1e6:.1f} MB in {len(files)} files")
grp = Counter()
for s, r in files:
    parts = r.replace("\\", "/").split("/")
    key = "/".join(parts[:3]) if parts[0] in ("_internal", "Contents") else "/".join(parts[:2])
    grp[key] += s
for k, s in grp.most_common(30):
    print(f"SIZE dir {s/1e6:8.1f} MB  {k}")
for s, r in sorted(files, reverse=True)[:40]:
    print(f"SIZE file {s/1e6:8.1f} MB  {r}")
