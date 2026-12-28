#!/usr/bin/env python3
"""
package_mobile_prebuilt.py - Assemble the self-contained, esbuild-split
DeepSeek Harness mobile runtime bundle (dsh-mobile-prebuilt-v<VERSION>.tar.zst).

Moves the heavy runtime assembly, dependency resolution, mobile shims,
quick-win patches, esbuild --splitting pass, and pruning into the upstream
deepseek-harness prebuild CI so DeepSeek-App only needs to inject ABI-specific
native binaries (pty.node) and launcher wrappers.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)

# Packages that are either workspace-internal, native/platform-specific,
# or intentionally excluded from mobile ESM bundling.
SKIP_NPM_INSTALL = {
    "node-pty",
    "koffi",
    "sharp",
    "@vscode/ripgrep",
    "electron",
    "playwright",
    "playwright-core",
    "chromium-bidi",
    "@browserbasehq/stagehand",
    "sherpa-onnx-node",
    "@opentelemetry/api-logs",
    "@opentelemetry/core",
    "@opentelemetry/otlp-exporter-base",
    "@opentelemetry/otlp-transformer",
    "@opentelemetry/resources",
    "@opentelemetry/sdk-logs",
}

ESBUILD_EXTERNALS = [
    "node:*",
    "node-pty",
    "@img/*",
    "@emnapi/*",
    "koffi",
    "*.node",
    "*.wasm",
    "internal/*",
    "@opentelemetry/api-logs",
    "@opentelemetry/core",
    "@opentelemetry/otlp-exporter-base",
    "@opentelemetry/otlp-transformer",
    "@opentelemetry/resources",
    "@opentelemetry/sdk-logs",
    "@browserbasehq/stagehand",
    "@xterm/*",
    "playwright",
    "playwright-core",
    "chromium-bidi",
    "electron",
    "sharp",
    "@vscode/ripgrep",
    "sherpa-onnx-node",
]


def run(cmd, cwd=None, check=True):
    print(f"[*] Running: {' '.join(cmd) if isinstance(cmd, list) else cmd}")
    res = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), check=check)
    return res.returncode == 0


def copy_tree_files(src_dir: str, dst_dir: str):
    for root, dirs, files in os.walk(src_dir):
        rel = os.path.relpath(root, src_dir)
        target_dir = os.path.join(dst_dir, rel) if rel != "." else dst_dir
        os.makedirs(target_dir, exist_ok=True)
        for f in files:
            src_f = os.path.join(root, f)
            dst_f = os.path.join(target_dir, f)
            if os.path.islink(src_f):
                link_target = os.readlink(src_f)
                if os.path.lexists(dst_f):
                    os.remove(dst_f)
                os.symlink(link_target, dst_f)
            else:
                shutil.copy2(src_f, dst_f)


def find_esbuild_pkg(iso_dir: str | None = None) -> str | None:
    candidates = []
    esbuild_bin = shutil.which("esbuild")
    if esbuild_bin:
        real_bin = os.path.realpath(esbuild_bin)
        pkg_dir = os.path.dirname(os.path.dirname(real_bin))
        if os.path.isfile(os.path.join(pkg_dir, "package.json")):
            candidates.append(pkg_dir)
    try:
        npm_root = subprocess.check_output(
            ["npm", "root", "-g"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        if npm_root:
            candidates.append(os.path.join(npm_root, "esbuild"))
    except Exception:
        pass
    if iso_dir:
        candidates.append(os.path.join(iso_dir, "node_modules", "esbuild"))
    local_esbuild = os.path.join(REPO_ROOT, "node_modules", "esbuild")
    if os.path.isdir(local_esbuild):
        candidates.append(local_esbuild)
    for c in candidates:
        if os.path.isfile(os.path.join(c, "package.json")):
            return c
    return None


def link_cli_node_modules(work_dir: str, cli_dir: str):
    root_nm = os.path.join(work_dir, "node_modules")
    cli_nm = os.path.join(cli_dir, "node_modules")
    os.makedirs(cli_nm, exist_ok=True)
    linked = 0
    for item in os.listdir(root_nm):
        if item.startswith(".") or item == "@deepseek-ai":
            continue
        src_item = os.path.join(root_nm, item)
        if item.startswith("@") and os.path.isdir(src_item):
            scope_dir = os.path.join(cli_nm, item)
            os.makedirs(scope_dir, exist_ok=True)
            for sub in os.listdir(src_item):
                dst_sub = os.path.join(scope_dir, sub)
                if not os.path.lexists(dst_sub):
                    os.symlink(os.path.join("../../../node_modules", item, sub), dst_sub)
                    linked += 1
        else:
            dst_item = os.path.join(cli_nm, item)
            if not os.path.lexists(dst_item):
                os.symlink(os.path.join("../../node_modules", item), dst_item)
                linked += 1
    print(f"[OK] Symlinked {linked} third-party entries into apps/cli/node_modules.")


def apply_mobile_runtime_quick_wins(work_dir: str):
    """Apply safe, targeted startup & stability patches to the assembled JS/YAML tree."""
    # 1. Defer Error stack allocation in Cordis ReflectService.handler.get until throw paths.
    cordis_js = os.path.join(work_dir, "vendor", "cordis", "lib", "index.js")
    if os.path.isfile(cordis_js):
        src = open(cordis_js, "r", encoding="utf-8").read()
        old_get = (
            '\t\t\tconst error = /* @__PURE__ */ new Error(`cannot get property "${prop}" without inject`);\n'
            '\t\t\ttry {\n'
            '\t\t\t\tconst def = target.reflect.props[prop];\n'
            '\t\t\t\tif (def?.type === "accessor") return def.get.call(ctx, ctx[symbols.receiver], error);\n'
            '\t\t\t\tconst defSite = ctx[symbols.shadow] ?? ctx;\n'
            '\t\t\t\tif (!defSite.fiber.runtime) return ctx.reflect.get(prop, false);\n'
            '\t\t\t\treturn ctx.events.waterfall("internal/get", ctx, prop, error, () => {\n'
            '\t\t\t\t\tconst result = locate(defSite, prop);\n'
            '\t\t\t\t\tif (!result) throw error;\n'
            '\t\t\t\t\tif (result.impl) return getTraceable(ctx, result.impl.value);\n'
            '\t\t\t\t\terror.message = `cannot get required service "${prop}" in inactive context`;\n'
            '\t\t\t\t\tthrow error;\n'
            '\t\t\t\t});\n'
            '\t\t\t} catch (e) {\n'
            '\t\t\t\tthrow e === error ? enhanceError(e) : e;\n'
            '\t\t\t}'
        )
        new_get = (
            '\t\t\tlet error;\n'
            '\t\t\ttry {\n'
            '\t\t\t\tconst def = target.reflect.props[prop];\n'
            '\t\t\t\tif (def?.type === "accessor") {\n'
            '\t\t\t\t\terror = new Error(`cannot get property "${prop}" without inject`);\n'
            '\t\t\t\t\treturn def.get.call(ctx, ctx[symbols.receiver], error);\n'
            '\t\t\t\t}\n'
            '\t\t\t\tconst defSite = ctx[symbols.shadow] ?? ctx;\n'
            '\t\t\t\tif (!defSite.fiber.runtime) return ctx.reflect.get(prop, false);\n'
            '\t\t\t\treturn ctx.events.waterfall("internal/get", ctx, prop, void 0, () => {\n'
            '\t\t\t\t\tconst result = locate(defSite, prop);\n'
            '\t\t\t\t\tif (!result) throw (error = new Error(`cannot get property "${prop}" without inject`));\n'
            '\t\t\t\t\tif (result.impl) return getTraceable(ctx, result.impl.value);\n'
            '\t\t\t\t\tthrow (error = new Error(`cannot get required service "${prop}" in inactive context`));\n'
            '\t\t\t\t});\n'
            '\t\t\t} catch (e) {\n'
            '\t\t\t\tthrow e === error ? enhanceError(e) : e;\n'
            '\t\t\t}'
        )
        if old_get in src:
            open(cordis_js, "w", encoding="utf-8").write(src.replace(old_get, new_get, 1))
            print("[OK] Patched Cordis ReflectService.handler.get for lazy Error allocation.")

    # 2. Replace recursive [...this.entries()] in EntryTree.getTasks() with iterative collection.
    loader_js = os.path.join(work_dir, "vendor", "loader", "lib", "index.js")
    if os.path.isfile(loader_js):
        src = open(loader_js, "r", encoding="utf-8").read()
        old_tasks = (
            '\tgetTasks() {\n'
            '\t\treturn [...this.entries()].map((entry) => entry._initTask || entry.fiber?.inertia).filter(isNonNullable);\n'
            '\t}'
        )
        new_tasks = (
            '\tgetTasks() {\n'
            '\t\tconst tasks = [];\n'
            '\t\tconst stack = [this];\n'
            '\t\twhile (stack.length) {\n'
            '\t\t\tconst store = stack.pop().store;\n'
            '\t\t\tfor (const key in store) {\n'
            '\t\t\t\tconst entry = store[key];\n'
            '\t\t\t\tconst task = entry._initTask || entry.fiber?.inertia;\n'
            '\t\t\t\tif (task != null) tasks.push(task);\n'
            '\t\t\t\tif (entry.subtree) stack.push(entry.subtree);\n'
            '\t\t\t}\n'
            '\t\t}\n'
            '\t\treturn tasks;\n'
            '\t}'
        )
        if old_tasks in src:
            open(loader_js, "w", encoding="utf-8").write(src.replace(old_tasks, new_tasks, 1))
            print("[OK] Patched Loader EntryTree.getTasks() to avoid recursive generator spreads.")

    # 3. Guard socket.ping() inside RemoteStreamMuxServer.startHeartbeat() against dead sockets.
    gw_js = os.path.join(work_dir, "packages", "api", "gateway", "lib", "index.js")
    if os.path.isfile(gw_js):
        src = open(gw_js, "r", encoding="utf-8").read()
        old_ping = "\t\t\t\tthis.missedHeartbeats.set(socket, missed + 1);\n\t\t\t\tsocket.ping();"
        new_ping = "\t\t\t\tthis.missedHeartbeats.set(socket, missed + 1);\n\t\t\t\ttry { socket.ping(); } catch { try { socket.terminate(); } catch {} }"
        if old_ping in src:
            open(gw_js, "w", encoding="utf-8").write(src.replace(old_ping, new_ping, 1))
            print("[OK] Guarded RemoteStreamMuxServer heartbeat ping against half-dead sockets.")

    # 4. Disable dsh-otel and session-telemetry-otel in mobile base cordis.patch.yml
    base_patch = os.path.join(work_dir, "packages", "bundle", "base", "cordis.patch.yml")
    if os.path.isfile(base_patch):
        src = open(base_patch, "r", encoding="utf-8").read()
        changed = False
        for row in (
            "    - id: otel\n      name: '@deepseek-ai/dsh-otel'",
            "    - id: session-telemetry-otel\n      name: '@deepseek-ai/dsh-session-telemetry-otel'",
        ):
            if row in src and f"{row}\n      disabled: true" not in src:
                src = src.replace(row, f"{row}\n      disabled: true", 1)
                changed = True
        if changed:
            open(base_patch, "w", encoding="utf-8").write(src)
            print("[OK] Disabled otel / session-telemetry-otel in mobile cordis.patch.yml.")


def bundle_workspace_esm_splitting(work_dir: str, cli_dir: str, esbuild_pkg: str | None):
    """Run a single multi-entry esbuild --splitting --format=esm pass over the CLI/boot/bundle
    closure, preserving import.meta.* paths and pruning bundled third-party packages."""
    if not esbuild_pkg or not os.path.isdir(esbuild_pkg):
        print("[!] esbuild package not found; skipping ESM splitting pass.")
        return

    adj = {}
    for root, dirs, files in os.walk(work_dir):
        if "node_modules" in root.split(os.sep):
            continue
        if "package.json" in files:
            try:
                pj = json.load(open(os.path.join(root, "package.json"), "r", encoding="utf-8"))
            except Exception:
                continue
            name = pj.get("name")
            if not name:
                continue
            deps = set()
            for k in ("dependencies", "peerDependencies", "optionalDependencies"):
                deps.update((pj.get(k) or {}).keys())
            adj[name] = (os.path.relpath(root, work_dir), pj, deps)

    roots = [
        n for n, (rel, _, _) in adj.items()
        if rel == "apps/cli" or rel.startswith(("packages/boot/", "packages/bundle/"))
    ]
    seen, q = set(), list(roots)
    while q:
        cur = q.pop()
        if cur in seen or cur not in adj:
            continue
        seen.add(cur)
        for d in adj[cur][2]:
            if d.startswith("@deepseek-ai/") and d not in seen:
                q.append(d)

    entries = set()
    bundled_pkg_dirs = set()
    for n in seen:
        rel, pj, _ = adj[n]
        if rel.startswith(("apps/web", "apps/desktop", "packages/test-support")):
            continue
        bundled_pkg_dirs.add(rel)

        def is_browser_bundle(filename: str) -> bool:
            if filename.endswith(".node.js"):
                return False
            return (
                filename == "client.js"
                or filename.startswith("client.")
                or filename == "browser.js"
                or filename.startswith("browser")
                or filename.endswith(".browser.js")
                or filename == "typert.remote-client.js"
            )

        def collect(v):
            if isinstance(v, str):
                p = os.path.normpath(os.path.join(rel, v))
                bn = os.path.basename(p)
                if (
                    "/types/" not in p
                    and p.endswith((".js", ".mjs"))
                    and not is_browser_bundle(bn)
                    and os.path.isfile(os.path.join(work_dir, p))
                ):
                    entries.add(p)
            elif isinstance(v, dict):
                for k, val in v.items():
                    if k in ("types", "browser"):
                        continue
                    collect(val)

        collect(pj.get("main"))
        collect(pj.get("module"))
        collect(pj.get("bin"))
        collect(pj.get("exports"))

    for extra in (
        "apps/cli/lib/bin.js",
        "apps/cli/lib/profile-boot.js",
        "packages/ptc-runtime/ptc-runtime-node/lib/process.js",
        "packages/experimental/inspector/lib/worker.js",
        "packages/experimental/cua/lib/bridge.js",
    ):
        if os.path.isfile(os.path.join(work_dir, extra)):
            entries.add(extra)

    root_shim_path = os.path.join(work_dir, "_root_url.mjs")
    with open(root_shim_path, "w", encoding="utf-8") as f:
        f.write(
            'import { createRequire } from "node:module";\n'
            'import { dirname } from "node:path";\n'
            'import { fileURLToPath } from "node:url";\n'
            'const u = import.meta.url;\n'
            'const rootUrl = u.includes("/chunks/") ? u.slice(0, u.indexOf("/chunks/") + 1) : u.slice(0, u.lastIndexOf("/") + 1);\n'
            'globalThis.__DSH_ROOT_URL ??= rootUrl;\n'
            'globalThis.require ??= createRequire(rootUrl + "package.json");\n'
            'globalThis.__dshUrl ??= (rel) => new URL(rel, rootUrl).href;\n'
            'globalThis.__dshFile ??= (rel) => fileURLToPath(new URL(rel, rootUrl));\n'
            'globalThis.__dshDir ??= (rel) => dirname(fileURLToPath(new URL(rel, rootUrl)));\n'
        )

    tmp_build = tempfile.mkdtemp(prefix="dsh_split_")
    try:
        out_dir = os.path.join(tmp_build, "out")
        entries_json = os.path.join(tmp_build, "entries.json")
        build_js = os.path.join(tmp_build, "build.mjs")
        with open(entries_json, "w", encoding="utf-8") as f:
            json.dump(sorted(entries), f)
        with open(build_js, "w", encoding="utf-8") as f:
            f.write(
                f"""
import fs from "node:fs";
import path from "node:path";
import {{ createRequire }} from "node:module";
const require = createRequire(import.meta.url);
const esbuild = require(process.argv[2]);

const workDir = fs.realpathSync(process.argv[3]);
const outDir = process.argv[4];
const entries = JSON.parse(fs.readFileSync(process.argv[5], "utf8"));
const rootUrlModule = path.join(workDir, "_root_url.mjs");
const entrySet = new Set(entries.map((rel) => fs.realpathSync(path.join(workDir, rel))));

const rewritePlugin = {{
  name: "dsh-import-meta-preserve",
  setup(build) {{
    build.onResolve({{ filter: /^__dsh_root_shim__$/ }}, () => ({{
      path: rootUrlModule,
      namespace: "file",
    }}));
    build.onLoad({{ filter: /\\.(?:js|mjs)$/ }}, (args) => {{
      let realPath;
      try {{ realPath = fs.realpathSync(args.path); }} catch {{ return undefined; }}
      if (realPath === rootUrlModule) return undefined;
      const rel = path.relative(workDir, realPath).split(path.sep).join("/");
      if (rel.startsWith("..") || rel.startsWith("node_modules/")) return undefined;
      let code = fs.readFileSync(realPath, "utf8");
      if (code.startsWith("#!")) {{
        const nl = code.indexOf("\\n");
        code = nl >= 0 ? code.slice(nl + 1) : "";
      }}
      code = code
        .replace(/\\bimport\\.meta\\.dirname\\b/g, `globalThis.__dshDir(${{JSON.stringify(rel)}})`)
        .replace(/\\bimport\\.meta\\.filename\\b/g, `globalThis.__dshFile(${{JSON.stringify(rel)}})`)
        .replace(/\\bimport\\.meta\\.url\\b/g, `globalThis.__dshUrl(${{JSON.stringify(rel)}})`);
      if (entrySet.has(realPath)) {{
        code = `import "__dsh_root_shim__";\\n` + code;
      }}
      return {{ contents: code, loader: "js" }};
    }});
  }},
}};

const result = await esbuild.build({{
  entryPoints: entries.map((e) => path.join(workDir, e)),
  bundle: true,
  splitting: true,
  format: "esm",
  platform: "node",
  target: "node22",
  minifyWhitespace: true,
  minifySyntax: true,
  outbase: workDir,
  outdir: outDir,
  chunkNames: "chunks/[name]-[hash]",
  conditions: ["node", "import"],
  metafile: true,
  logLevel: "error",
  external: {json.dumps(ESBUILD_EXTERNALS)},
  plugins: [rewritePlugin],
}});
console.log("[OK] esbuild --splitting emitted " + Object.keys(result.metafile.outputs).length + " ESM files.");
"""
            )
        run(["node", build_js, esbuild_pkg, work_dir, out_dir, entries_json])

        for rel_pkg in bundled_pkg_dirs:
            lib_dir = os.path.join(work_dir, rel_pkg, "lib")
            if os.path.isdir(lib_dir):
                for r, _, fs_list in os.walk(lib_dir):
                    rel_parts = os.path.relpath(r, lib_dir).split(os.sep)
                    if "types" in rel_parts or "devtools" in rel_parts:
                        continue
                    for fn in fs_list:
                        if (
                            fn.endswith((".js", ".mjs"))
                            and fn != "dsh_boot.mjs"
                            and fn != "typert.remote-client.js"
                            and not (fn == "client.js" or fn.startswith("client.") and not fn.endswith(".node.js"))
                            and not (fn == "browser.js" or fn.startswith("browser") or fn.endswith(".browser.js"))
                        ):
                            os.remove(os.path.join(r, fn))
        copy_tree_files(out_dir, work_dir)
    finally:
        shutil.rmtree(tmp_build, ignore_errors=True)

    root_nm = os.path.join(work_dir, "node_modules")
    cli_nm = os.path.join(cli_dir, "node_modules")
    keep_top = {"@deepseek-ai", "node-pty", "koffi", "@img", "@emnapi", "open", "@xterm", "sharp", "detect-libc", "semver"}
    pruned = 0
    for item in os.listdir(root_nm):
        if item in keep_top or item.startswith("."):
            continue
        p = os.path.join(root_nm, item)
        if os.path.islink(p):
            os.unlink(p)
        elif os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            os.remove(p)
        pruned += 1
    if os.path.isdir(cli_nm):
        for item in os.listdir(cli_nm):
            if item in keep_top or item.startswith("."):
                continue
            p = os.path.join(cli_nm, item)
            if os.path.islink(p) and not os.path.exists(p):
                os.unlink(p)
    print(f"[OK] Pruned {pruned} bundled third-party packages from node_modules/.")


def collect_runtime_external_deps(source_repo: str) -> list[str]:
    """Dynamically collect third-party production dependencies for the CLI/boot/bundle closure."""
    adj = {}
    for root, dirs, files in os.walk(source_repo):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "tests", "benchmarks")]
        if "package.json" in files:
            try:
                pj = json.load(open(os.path.join(root, "package.json"), "r", encoding="utf-8"))
            except Exception:
                continue
            name = pj.get("name")
            if not name:
                continue
            deps = {}
            for k in ("dependencies", "optionalDependencies"):
                deps.update(pj.get(k) or {})
            adj[name] = (os.path.relpath(root, source_repo), pj, deps)

    roots = [
        n for n, (rel, _, _) in adj.items()
        if rel == "apps/cli" or rel.startswith(("packages/boot/", "packages/bundle/"))
    ]
    seen, q = set(), list(roots)
    while q:
        cur = q.pop()
        if cur in seen or cur not in adj:
            continue
        seen.add(cur)
        for d in adj[cur][2]:
            if d.startswith("@deepseek-ai/") and d not in seen:
                q.append(d)

    ext: dict[str, str] = {}
    for n in seen:
        rel, _, deps = adj[n]
        if rel.startswith(("apps/web", "apps/desktop", "packages/test-support")):
            continue
        for d, v in deps.items():
            v_str = str(v)
            if d.startswith("@deepseek-ai/") or v_str.startswith("workspace:") or d in SKIP_NPM_INSTALL:
                continue
            if d not in ext:
                ext[d] = v_str
    return [f"{k}@{v}" for k, v in sorted(ext.items())]


def package_mobile_prebuilt(source_repo: str, out_archive: str):
    work_dir = tempfile.mkdtemp(prefix="dsh_mobile_stage_")
    try:
        print("[*] 1. Copying compiled lib/, apps/web/dist, manifests, and cordis configs...")
        symlinks = {}
        RUNTIME_EXTS = (
            ".json", ".yml", ".yaml", ".sql", ".txt", ".html", ".css", ".svg", ".png", ".ico", ".md"
        )
        for root, dirs, files in os.walk(source_repo):
            skip_dirs = ["node_modules", ".git", ".github", ".agents", "tests", "benchmarks", "src"]
            if root == source_repo:
                skip_dirs.append("docs")
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            rel = os.path.relpath(root, source_repo)
            dest_dir = os.path.join(work_dir, rel) if rel != "." else work_dir

            if "package.json" in files:
                try:
                    with open(os.path.join(root, "package.json"), "r", encoding="utf-8") as f:
                        pj_data = json.load(f)
                        name = pj_data.get("name")
                        if name and name.startswith("@deepseek-ai/"):
                            symlinks[name] = rel
                except Exception:
                    pass

            in_lib_or_web_dist = (
                rel.startswith("apps/web/dist")
                or "/lib" in f"/{rel}"
                or rel.endswith("/lib")
            )
            for f in files:
                if in_lib_or_web_dist:
                    if not f.endswith((".ts", ".tsx", ".map")) or rel.startswith("apps/web/dist"):
                        os.makedirs(dest_dir, exist_ok=True)
                        shutil.copy2(os.path.join(root, f), os.path.join(dest_dir, f))
                elif f.endswith(RUNTIME_EXTS) or f in ("pnpm-workspace.yaml", ".npmrc"):
                    os.makedirs(dest_dir, exist_ok=True)
                    shutil.copy2(os.path.join(root, f), os.path.join(dest_dir, f))

        print(f"[OK] Staged {len(symlinks)} @deepseek-ai workspace packages.")

        print("[*] 2. Creating @deepseek-ai workspace symlinks...")
        root_nm_dsh = os.path.join(work_dir, "node_modules", "@deepseek-ai")
        os.makedirs(root_nm_dsh, exist_ok=True)
        for name, rel in symlinks.items():
            if rel in (".", ""):
                continue
            short_name = name.split("/", 1)[1]
            link_target = os.path.join("../../", rel)
            link_path = os.path.join(root_nm_dsh, short_name)
            if not os.path.exists(link_path) and not os.path.islink(link_path):
                os.symlink(link_target, link_path)

        for parent_dir in ("packages", "apps"):
            parent_nm = os.path.join(work_dir, parent_dir, "node_modules")
            if not os.path.exists(parent_nm) and not os.path.islink(parent_nm):
                try:
                    os.symlink("../node_modules", parent_nm)
                except Exception:
                    pass

        cli_dir = os.path.join(work_dir, "apps", "cli")
        cli_nm_dsh = os.path.join(cli_dir, "node_modules", "@deepseek-ai")
        os.makedirs(cli_nm_dsh, exist_ok=True)
        for name, rel in symlinks.items():
            if rel in (".", "", "apps/cli") or rel.startswith("apps/cli"):
                continue
            short_name = name.split("/", 1)[1]
            link_target = os.path.join("../../../../", rel)
            link_path = os.path.join(cli_nm_dsh, short_name)
            if not os.path.exists(link_path) and not os.path.islink(link_path):
                os.symlink(link_target, link_path)

        print("[*] 3. Installing dynamic production dependencies in isolated temp dir...")
        prod_pkgs = collect_runtime_external_deps(source_repo)
        print(f"[*] Resolved {len(prod_pkgs)} external production packages from workspace closure.")
        iso_dir = tempfile.mkdtemp(prefix="dsh_npm_iso_")
        root_nm = os.path.join(work_dir, "node_modules")
        esbuild_pkg = None
        try:
            run(["npm", "install", "--no-package-lock", "--omit=dev", "--legacy-peer-deps"] + prod_pkgs, cwd=iso_dir)
            iso_nm = os.path.join(iso_dir, "node_modules")
            if os.path.isdir(iso_nm):
                os.makedirs(root_nm, exist_ok=True)
                for item in os.listdir(iso_nm):
                    if item.startswith("."):
                        continue
                    src_item = os.path.join(iso_nm, item)
                    dst_item = os.path.join(root_nm, item)
                    if os.path.isdir(src_item):
                        copy_tree_files(src_item, dst_item)
                    else:
                        shutil.copy2(src_item, dst_item)
            esbuild_pkg = find_esbuild_pkg(iso_dir)
        finally:
            shutil.rmtree(iso_dir, ignore_errors=True)

        print("[*] 4. Injecting Koffi Android fallback stub...")
        koffi_stub_code = """function createKoffiStub() {
  const dummyFn = () => {};
  return {
    LibraryHandle: class {},
    TypeObject: class {},
    Union: class {},
    address: dummyFn,
    alias: (name, type) => type,
    alignof: () => 8,
    alloc: () => 0n,
    array: (t, len) => ({ size: (len || 1) * 2, type: t, length: len }),
    as: (v2) => v2,
    call: dummyFn,
    config: dummyFn,
    decode: () => null,
    disposable: (v2) => v2,
    encode: dummyFn,
    enumeration: dummyFn,
    errno: () => 0,
    extension: dummyFn,
    free: dummyFn,
    in: (v2) => v2,
    inout: (v2) => v2,
    introspect: (spec) => ({ size: (spec && spec.size) || 0, alignment: 8, members: {} }),
    load: (libName) => {
      throw new Error(`Cannot load native library "${libName}": Koffi is not supported on Android`);
    },
    opaque: () => ({ size: 0, alignment: 8 }),
    os: { errno: () => 0 },
    out: (v2) => v2,
    pointer: (type) => ({ size: 8, alignment: 8, type }),
    proto: () => ({ size: 8, alignment: 8 }),
    register: dummyFn,
    reset: dummyFn,
    resolve: (type) => type,
    sizeof: () => 8,
    stats: () => ({}),
    struct: () => ({ size: 8, alignment: 8 }),
    types: {}
  };
}
module.exports = createKoffiStub();
module.exports.default = module.exports;
"""
        k_dir = os.path.join(root_nm, "koffi")
        os.makedirs(k_dir, exist_ok=True)
        with open(os.path.join(k_dir, "index.js"), "w", encoding="utf-8") as f:
            f.write(koffi_stub_code)
        with open(os.path.join(k_dir, "package.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"name": "koffi", "version": "2.9.12", "main": "index.js", "type": "commonjs"}, indent=2))

        print("[*] 5. Installing mobile sharp, @img/sharp-wasm32, @emnapi/runtime, and pure-JS deps...")
        img_dir = os.path.join(root_nm, "@img")
        emnapi_dir = os.path.join(root_nm, "@emnapi")
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(emnapi_dir, exist_ok=True)
        for pkg_dest, pkg_url in (
            (os.path.join(root_nm, "sharp"), "https://registry.npmjs.org/sharp/-/sharp-0.35.5.tgz"),
            (os.path.join(img_dir, "sharp-wasm32"), "https://registry.npmjs.org/@img/sharp-wasm32/-/sharp-wasm32-0.35.5.tgz"),
            (os.path.join(emnapi_dir, "runtime"), "https://registry.npmjs.org/@emnapi/runtime/-/runtime-1.11.3.tgz"),
            (os.path.join(img_dir, "colour"), "https://registry.npmjs.org/@img/colour/-/colour-1.1.0.tgz"),
            (os.path.join(root_nm, "detect-libc"), "https://registry.npmjs.org/detect-libc/-/detect-libc-2.1.2.tgz"),
            (os.path.join(root_nm, "semver"), "https://registry.npmjs.org/semver/-/semver-7.8.6.tgz"),
        ):
            parent = os.path.dirname(pkg_dest)
            os.makedirs(parent, exist_ok=True)
            run(f'curl -fsSL {pkg_url} | tar -xz -C "{parent}"')
            shutil.rmtree(pkg_dest, ignore_errors=True)
            os.rename(os.path.join(parent, "package"), pkg_dest)

        print("[*] 6. Staging patched node-pty base package...")
        node_pty_tmp = tempfile.mkdtemp(prefix="dsh_node_pty_")
        try:
            run(f'curl -fsSL https://registry.npmjs.org/node-pty/-/node-pty-1.2.0-beta.15.tgz | tar -xz -C "{node_pty_tmp}"')
            src_pty_pkg = os.path.join(node_pty_tmp, "package")
            pty_patch = os.path.join(source_repo, "patches", "node-pty@1.2.0-beta.15.patch")
            if os.path.isfile(pty_patch):
                run(f'patch -p1 -i "{pty_patch}"', cwd=src_pty_pkg, check=False)
            for prune_dir in ("src", "third_party", "prebuilds"):
                shutil.rmtree(os.path.join(src_pty_pkg, prune_dir), ignore_errors=True)

            subprocess_local_dir = os.path.join(work_dir, "packages", "subprocess", "subprocess-local")
            for td in (
                os.path.join(root_nm, "node-pty"),
                os.path.join(subprocess_local_dir, "node_modules", "node-pty"),
            ):
                os.makedirs(os.path.dirname(td), exist_ok=True)
                shutil.rmtree(td, ignore_errors=True)
                copy_tree_files(src_pty_pkg, td)
        finally:
            shutil.rmtree(node_pty_tmp, ignore_errors=True)

        link_cli_node_modules(work_dir, cli_dir)

        print("[*] 7. Applying mobile quick-wins & esbuild --splitting ESM pass...")
        apply_mobile_runtime_quick_wins(work_dir)
        bundle_workspace_esm_splitting(work_dir, cli_dir, esbuild_pkg)

        print("[*] 8. Pruning dev/test artifacts...")
        for root, dirs, files in os.walk(work_dir, topdown=False):
            for d in dirs:
                if d in ("tests", "benchmarks", ".git", ".github", "__tests__"):
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)
            rel = os.path.relpath(root, work_dir)
            in_web_dist = rel.startswith("apps/web/dist")
            for f in files:
                if f.endswith((".ts", ".mts", ".cts", ".test.js", ".spec.js", ".tsbuildinfo")) or (
                    f.endswith(".map") and not in_web_dist
                ):
                    try:
                        os.remove(os.path.join(root, f))
                    except Exception:
                        pass

        print(f"[*] 9. Compressing mobile prebuilt archive -> {out_archive}...")
        os.makedirs(os.path.dirname(os.path.abspath(out_archive)), exist_ok=True)
        if os.path.exists(out_archive):
            os.remove(out_archive)
        if out_archive.endswith((".tar.zst", ".tzst")):
            run(f'tar -cf - -C "{work_dir}" . | zstd -19 -T0 -q -o "{out_archive}"')
        else:
            run(["tar", "-czf", out_archive, "-C", work_dir, "."])
        size_mb = os.path.getsize(out_archive) / (1024 * 1024)
        print(f"[OK] Mobile prebuilt archive created: {out_archive} ({size_mb:.2f} MB)")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Package self-contained DeepSeek Harness mobile prebuilt bundle.")
    parser.add_argument("--source", default=REPO_ROOT, help="Path to built deepseek-harness repository")
    parser.add_argument("--out", required=True, help="Output .tar.zst or .tar.gz path")
    args = parser.parse_args()
    package_mobile_prebuilt(os.path.abspath(args.source), os.path.abspath(args.out))
