/**
 * Builds the Windows runtime that ships inside the installer:
 *   runtime/python   - the official embeddable CPython for Windows
 *   runtime/app      - the Excel Intelligence backend package
 *   runtime/wheels   - the win_amd64 wheels that were unpacked (kept for auditing)
 * Everything is downloaded from python.org and PyPI; nothing is compiled here.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const PY_VERSION = process.env.EI_PY_VERSION || "3.10.11";
const PY_TAG = "310";
const root = path.resolve(import.meta.dirname, "..");
const runtime = path.join(root, "runtime");
const pyDir = path.join(runtime, "python");
const appDir = path.join(runtime, "app");
const sitePkgs = path.join(pyDir, "Lib", "site-packages");
const wheels = path.join(runtime, "wheels");

const PACKAGES = [
  "fastapi", "uvicorn", "python-multipart", "pandas", "numpy", "openpyxl", "xlsxwriter",
  "scipy", "scikit-learn", "duckdb", "xlrd", "joblib", "pydantic", "starlette", "anyio",
  "sniffio", "idna", "h11", "click", "typing-extensions", "python-dateutil", "pytz",
  "tzdata", "six", "et-xmlfile", "threadpoolctl", "colorama", "h11",
];

const sh = (cmd, args, opts = {}) => execFileSync(cmd, args, { stdio: "inherit", ...opts });
const exists = (p) => fs.existsSync(p);

async function download(url, dest) {
  process.stdout.write(`downloading ${url}\n`);
  const res = await fetch(url, { redirect: "follow" });
  if (!res.ok) throw new Error(`GET ${url} -> ${res.status}`);
  fs.writeFileSync(dest, Buffer.from(await res.arrayBuffer()));
  process.stdout.write(`  saved ${(fs.statSync(dest).size / 1e6).toFixed(1)} MB -> ${dest}\n`);
}

fs.mkdirSync(runtime, { recursive: true });

// 1. embeddable Python
if (!exists(path.join(pyDir, "python.exe"))) {
  const zip = path.join(runtime, `python-${PY_VERSION}-embed-amd64.zip`);
  if (!exists(zip)) await download(`https://www.python.org/ftp/python/${PY_VERSION}/python-${PY_VERSION}-embed-amd64.zip`, zip);
  fs.mkdirSync(pyDir, { recursive: true });
  sh("python3", ["-m", "zipfile", "-e", zip, pyDir]);
  process.stdout.write("python runtime unpacked\n");
} else {
  process.stdout.write("python runtime already present\n");
}

// 2. windows wheels
fs.mkdirSync(wheels, { recursive: true });
const haveWheels = fs.readdirSync(wheels).filter((f) => f.endsWith(".whl"));
if (haveWheels.length === 0) {
  sh("python3", [
    "-m", "pip", "download", "--only-binary=:all:", "--platform", "win_amd64",
    "--python-version", PY_TAG, "--implementation", "cp", "--dest", wheels, ...PACKAGES,
  ]);
}
const whl = fs.readdirSync(wheels).filter((f) => f.endsWith(".whl"));
process.stdout.write(`${whl.length} wheels\n`);

// 3. unpack wheels into site-packages
fs.mkdirSync(sitePkgs, { recursive: true });
for (const w of whl) {
  try {
    sh("python3", ["-m", "zipfile", "-e", path.join(wheels, w), sitePkgs]);
  } catch (e) {
    process.stderr.write(`failed to unpack ${w}: ${e.message}\n`);
    throw e;
  }
}
process.stdout.write(`unpacked ${whl.length} wheels into ${sitePkgs}\n`);

// 4. the backend package
const src = path.join(root, "..", "backend", "excel_intelligence");
fs.rmSync(appDir, { recursive: true, force: true });
fs.mkdirSync(appDir, { recursive: true });
fs.cpSync(src, path.join(appDir, "excel_intelligence"), {
  recursive: true,
  filter: (p) => !p.includes("__pycache__"),
});
process.stdout.write("backend copied\n");

// 5. path file: python zip, cwd, site-packages, the app folder
fs.writeFileSync(path.join(pyDir, `python${PY_TAG}._pth`), ["python" + PY_TAG + ".zip", ".", "Lib\\site-packages", "..\\app", ""].join("\n"));

// 6. a marker so the build can fail loudly if the runtime is half-built
fs.writeFileSync(path.join(runtime, "RUNTIME.json"), JSON.stringify({
  python: PY_VERSION, platform: "win_amd64", wheels: whl.length, packages: PACKAGES, built_at: new Date().toISOString(),
}, null, 2));
process.stdout.write("runtime ready\n");
