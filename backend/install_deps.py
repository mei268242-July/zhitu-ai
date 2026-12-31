import subprocess, sys

PACKAGES = [
    "pytest-asyncio==1.4.0",
    "fastapi==0.136.1",
    "uvicorn[standard]==0.46.0",
    "python-dotenv",
    "python-multipart",
    "py2neo==2021.2.4",
    "neo4j==6.2.0",
    "pymysql",
    "requests",
    "python-jose[cryptography]==3.5.0",
    "passlib[bcrypt]==1.7.4",
    "pydantic==2.13.3",
    "openai==2.33.0",
    "jieba==0.42.1",
    "numpy==2.3.5",
]

for pkg in PACKAGES:
    print(f"=== Installing {pkg} ===", flush=True)
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", pkg],
        capture_output=True, text=True,
    )
    tail = (r.stdout + r.stderr).strip().splitlines()
    print("\n".join(tail[-3:]), flush=True)
    if r.returncode != 0:
        print(f"FAILED: {pkg}", flush=True)
        sys.exit(1)
print("ALL DONE", flush=True)
