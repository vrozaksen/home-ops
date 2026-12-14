#!/usr/bin/env python3
"""Generate docs/CODEMAP.md: names and paths only, never secret values.

Stdlib only; YAML is read through `yq -o json`, recipes through `just --dump`.
Run from anywhere: `just codemap` or `python3 -I tools/codemap.py`.
"""
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
K8S = ROOT / "kubernetes"
LAYERS = ("core", "platform", "apps")
OUT = ROOT / "docs" / "CODEMAP.md"
GATEWAYS = {"envoy-internal": "int", "envoy-external": "ext"}


def rel(p):
    return Path(p).resolve().relative_to(ROOT).as_posix()


def load(files):
    """{file: [docs]} for YAML files; a file yq cannot parse is skipped."""
    out = defaultdict(list)
    files = sorted(str(f) for f in files)

    def run(batch):
        r = subprocess.run(["yq", "-o", "json", "-I0", '{"f": filename, "d": .}', *batch],
                           capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            if len(batch) == 1:
                return
            mid = len(batch) // 2
            run(batch[:mid])
            run(batch[mid:])
            return
        for line in r.stdout.splitlines():
            if line.strip():
                rec = json.loads(line)
                if isinstance(rec.get("d"), dict):
                    out[rel(ROOT / rec["f"])].append(rec["d"])

    for i in range(0, len(files), 150):
        run(files[i:i + 150])
    return out


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


def cell(items, sep=", "):
    items = [str(i) for i in items if i]
    return sep.join(items) if items else "-"


# --- collect -------------------------------------------------------------------

yaml_files = [p for p in K8S.rglob("*.yaml") if ".archive" not in p.parts]
docs = load(yaml_files)

kss = []  # one entry per Flux Kustomization
for f in sorted(docs):
    parts = Path(f).parts
    if Path(f).name != "ks.yaml" or parts[1] not in LAYERS:
        continue
    for d in docs[f]:
        if d.get("kind") != "Kustomization" or "kustomize.toolkit.fluxcd.io" not in d.get("apiVersion", ""):
            continue
        spec = d.get("spec") or {}
        comps = sorted(re.sub(r"^(\.\./)+components/", "", c) for c in spec.get("components") or [])
        kss.append({
            "name": d["metadata"]["name"],
            "layer": parts[1],
            "nsdir": parts[2],
            "ns": spec.get("targetNamespace") or parts[2],
            "dir": Path(f).parent.as_posix(),
            "path": os.path.normpath(spec.get("path", "")).lstrip("./"),
            "local": (spec.get("sourceRef") or {}).get("name") == "flux-system",
            "components": comps,
            "deps": sorted(x.get("name", "") for x in spec.get("dependsOn") or []),
            "subst": {k: v for k, v in ((spec.get("postBuild") or {}).get("substitute") or {}).items()
                      if isinstance(v, str)},
            "routes": [], "gates": set(), "hr": [],
        })


def owner(f):
    best = None
    for k in kss:
        if k["local"] and f.startswith(k["path"] + "/") and (best is None or len(k["path"]) > len(best["path"])):
            best = k
    return best


def subst(s, k):
    return re.sub(r"\$\{(\w+)(?::=[^}]*)?\}", lambda m: k["subst"].get(m.group(1), m.group(0)), s)


kanidm_clients, kanidm_groups, errors = [], {}, []
secrets, push_secrets, models, vkeys, netpols = [], [], defaultdict(list), [], []

for f in sorted(docs):
    k = owner(f)
    for d in docs[f]:
        kind, meta = d.get("kind"), d.get("metadata") or {}
        name, spec = meta.get("name", ""), d.get("spec") or {}
        if k and kind in ("HTTPRoute", "GRPCRoute", "TLSRoute"):
            gws = sorted(GATEWAYS.get(p.get("name"), p.get("name")) for p in spec.get("parentRefs") or [])
            for h in spec.get("hostnames") or []:
                k["routes"].append((subst(h, k), cell(gws, "+")))
        if k and kind == "HelmRelease":
            k["hr"].append(json.dumps(d))
            for node in walk(spec.get("values") or {}):
                host = node.get("host")
                hosts = node.get("hostnames") if isinstance(node.get("hostnames"), list) else (
                    [host.get("name")] if isinstance(host, dict) else [host] if isinstance(host, str) else None)
                if hosts and isinstance(node.get("parentRefs"), list):
                    gws = sorted(GATEWAYS.get(p.get("name"), p.get("name")) for p in node["parentRefs"]
                                 if isinstance(p, dict))
                    for h in hosts:
                        if isinstance(h, str):
                            h = h.replace("{{ .Release.Name }}", name)
                            k["routes"].append((subst(h, k), cell(gws, "+")))
        if k and kind == "SecurityPolicy":
            for g in ("oidc", "jwt", "apiKeyAuth", "basicAuth", "extAuth", "authorization"):
                if g in spec:
                    k["gates"].add({"apiKeyAuth": "api-key", "authorization": "authz"}.get(g, g))
        if kind == "ConfigMap" and "kanidm" in f:
            data = d.get("data") or {}
            for key, raw in data.items():
                if not key.endswith(".json"):
                    continue
                try:
                    j = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                for c, v in ((j.get("systems") or {}).get("oauth2") or {}).items():
                    kanidm_clients.append((c, data.get("targetNamespace", "-"), v.get("present", True),
                                           "k8s" in v, sorted((v.get("scopeMaps") or {}).keys())))
                for g, v in (j.get("groups") or {}).items():
                    kanidm_groups[g] = v.get("present", True)
        if kind == "InfisicalSecret":
            scope = ((spec.get("authentication") or {}).get("universalAuth") or {}).get("secretsScope") or {}
            for ref in spec.get("managedKubeSecretReferences") or []:
                tpl = ref.get("template") or {}
                body = json.dumps(tpl.get("data") or {})
                keys = set(re.findall(r"\{\{-?\s*\.([A-Za-z0-9_]+)", body)) | set(re.findall(r'index \. \\"([^\\"]+)', body))
                for bad in sorted(set(re.findall(r"\{\{-?\s*\.([A-Za-z0-9_]+)\s*-?\}\}", body))):
                    errors.append(f"{f}: {{{{ .{bad} }}}} renders the whole object; use {{{{ .{bad}.Value }}}}")
                if tpl.get("includeAllSecrets"):
                    keys.add("(all)")
                sub_ = (lambda x: subst(x, k)) if k else (lambda x: x)
                secrets.append((sub_(ref.get("secretName", name)), sub_(ref.get("secretNamespace", "-")),
                                scope.get("secretsPath", "-"), sorted(keys), f))
        if kind == "InfisicalPushSecret":
            src = ((spec.get("push") or {}).get("secret") or {})
            push_secrets.append((src.get("secretName", name), src.get("secretNamespace", "-"),
                                 (spec.get("destination") or {}).get("secretsPath", "-"), f))
        if kind == "LiteLLMModel":
            p = spec.get("params") or {}
            order = ((p.get("additional") or {}).get("order"))
            models[spec.get("modelName", name)].append((order if isinstance(order, int) else 99, p.get("model", "?")))
        if kind == "LiteLLMVirtualKey":
            vkeys.append((spec.get("keyAlias") or name, sorted(spec.get("models") or [])))
        if kind in ("CiliumNetworkPolicy", "CiliumClusterwideNetworkPolicy", "NetworkPolicy"):
            netpols.append((f, kind, name, spec))

for k in kss:
    blob = " ".join(k["hr"])
    names = {k["name"]} | {json.loads(h)["metadata"]["name"] for h in k["hr"]}
    if "idm.vzkn.eu" in blob or names & {c[0] for c in kanidm_clients}:
        k["gates"].add("kanidm")


# --- render --------------------------------------------------------------------

L = []
w = L.append
w("# home-ops code map")
w("")
w("Generated by `tools/codemap.py` (`just codemap`); do not edit by hand. Names and paths only.")
w("Conventions and commands: [CLAUDE.md](../CLAUDE.md). Gateways: `int` = envoy-internal, `ext` = envoy-external.")
w("Gate: `oidc`/`jwt`/`api-key`/`authz` = Envoy SecurityPolicy, `kanidm` = app's own Kanidm OIDC.")
w("")
w("## 1. Applications (Flux Kustomizations)")
w("")
w("| layer/ns | app | path | hosts | gate | components | dependsOn |")
w("|---|---|---|---|---|---|---|")
for k in sorted(kss, key=lambda k: (LAYERS.index(k["layer"]), k["nsdir"], k["name"])):
    hosts = sorted({f"{h} ({g})" for h, g in k["routes"]})
    w(f"| {k['layer']}/{k['ns']} | {k['name']} | `{k['dir']}` | {cell(hosts)} | {cell(sorted(k['gates']))} | "
      f"{cell(k['components'])} | {cell(k['deps'])} |")
w("")
w("## 2. Hostname → app")
w("")
w("| host | gw | app (ns) |")
w("|---|---|---|")
idx = sorted({(h, g, f"{k['name']} ({k['ns']})") for k in kss for h, g in k["routes"]})
for h, g, a in idx:
    w(f"| {h} | {g} | {a} |")

w("")
w("## 3. Secrets (InfisicalSecret → Secret; key names only)")
w("")
w("Infisical project `vzkn-eu-v2-zn`, env `prod`. Missing key renders `<no value>`.")
w("")
w("| Secret | ns | Infisical path | Infisical keys | file |")
w("|---|---|---|---|---|")
for s, ns, path, keys, f in sorted(secrets):
    w(f"| {s} | {ns} | `{path}` | {cell(keys)} | `{f}` |")
if push_secrets:
    w("")
    w("Pushed back to Infisical (InfisicalPushSecret): " + "; ".join(
        f"{s} ({ns}) → `{p}`" for s, ns, p, _ in sorted(push_secrets)) + ".")

w("")
w("## 4. Kanidm (`kubernetes/platform/security/kanidm/provisioning/`)")
w("")
w("OAuth2 clients (`k8s` = provisioner writes the client Secret into the namespace):")
w("")
w("| client | ns | present | k8s | scope groups |")
w("|---|---|---|---|---|")
for c, ns, present, k8s, groups in sorted(kanidm_clients):
    w(f"| {c} | {ns} | {'yes' if present else 'no'} | {'yes' if k8s else '-'} | {cell(groups)} |")
w("")
w("Groups: " + ", ".join(g if p else f"~~{g}~~" for g, p in sorted(kanidm_groups.items())) + ".")

w("")
w("## 5. LiteLLM (`kubernetes/apps/ai/litellm/`)")
w("")
w("| modelName | deployments (order) |")
w("|---|---|")
for m in sorted(models):
    w(f"| {m} | " + ", ".join(f"{p}" + (f" ({o})" if o != 99 else "") for o, p in sorted(models[m])) + " |")
w("")
w("Virtual keys: " + "; ".join(f"{a} → {cell(ms)}" for a, ms in sorted(vkeys)) + ".")


SHORT = ("app.kubernetes.io/name", "gateway.envoyproxy.io/owning-gateway-name",
         "gateway.networking.k8s.io/gateway-name", "k8s-app", "actions.github.com/scale-set-name")


def labels(ml):
    picked = sorted(str(v) for a, v in ml.items() if a in SHORT)
    return picked or sorted(f"{a}={v}" for a, v in ml.items() if "namespace" not in a)


def peer(rule):
    out = []
    for e in rule.get("fromEndpoints") or rule.get("toEndpoints") or []:
        ml = (e or {}).get("matchLabels") or {}
        ns = ml.get("io.kubernetes.pod.namespace") or ml.get("k8s:io.kubernetes.pod.namespace")
        other = [x for x in labels(ml) if "namespace" not in x]
        out.append((f"ns:{ns}" if ns else "same-ns") + (f"[{','.join(other)}]" if other else ""))
    out += [f"entity:{x}" for x in rule.get("fromEntities") or rule.get("toEntities") or []]
    out += [f"cidr:{x}" for x in rule.get("fromCIDR") or rule.get("toCIDR") or []]
    for e in rule.get("from") or rule.get("to") or []:  # plain NetworkPolicy
        ns = (((e or {}).get("namespaceSelector") or {}).get("matchLabels") or {}).get("kubernetes.io/metadata.name")
        out.append(f"ns:{ns}" if ns else "selector")
    ports = sorted({str(p.get("port")) for tp in rule.get("toPorts") or [] for p in tp.get("ports") or []}
                   | {str(p.get("port")) for p in rule.get("ports") or []})
    return cell(sorted(set(out)) or ["any"]) + (f" :{','.join(ports)}" if ports else "")


w("")
w("## 6. Network policies (ingress allow-lists; egress open via `allow-cluster-egress` unless opted out)")
w("")
w("| ns | policy | selects | ingress from → ports | egress | file |")
w("|---|---|---|---|---|---|")
for f, kind, name, spec in sorted(netpols, key=lambda x: (x[0], x[2])):
    k = owner(f)
    ns = ("(cluster)" if kind == "CiliumClusterwideNetworkPolicy" else "(component)" if "/components/" in f
          else k["ns"] if k else Path(f).parts[2])
    sel = spec.get("endpointSelector") or spec.get("podSelector") or {}
    sel = cell(labels(sel.get("matchLabels") or {}) or (["expr"] if sel.get("matchExpressions") else ["all"]))
    ing = "; ".join(dict.fromkeys(peer(r) for r in spec.get("ingress") or [])) or "-"
    eg = "; ".join(dict.fromkeys(peer(r) for r in spec.get("egress") or [])) or "-"
    w(f"| {ns} | {name} | {sel} | {ing} | {eg} | `{f}` |")

w("")
w("## 7. Operations")
w("")
dump = json.loads(subprocess.run(["just", "--dump", "--dump-format", "json"], capture_output=True,
                                 text=True, check=True, cwd=ROOT).stdout)


def recipes(mod, prefix):
    for n, r in sorted((mod.get("recipes") or {}).items()):
        if r.get("private") or n.startswith("_") or n == "default":
            continue
        args = " ".join(p["name"] for p in r.get("parameters") or [])
        yield f"`just {prefix}{n}{(' ' + args) if args else ''}`: {r.get('doc') or '-'}"
    for m, sub in sorted((mod.get("modules") or {}).items()):
        yield from recipes(sub, f"{prefix}{m} ")


w("Recipes (`justfile` and its modules):")
w("")
for line in recipes(dump, ""):
    w(f"- {line}")


def first_comment(p):
    for line in p.read_text(errors="replace").splitlines()[1:]:
        s = line.strip()
        if not s or s.startswith(("set ", "#!")) or "shellcheck" in s:
            continue
        if not s.startswith("#"):
            return "-"
        s = s.lstrip("# ").rstrip()
        if re.search(r"[A-Za-z]{3}", s) and not re.fullmatch(r"\w+:", s):
            return s
    return "-"


w("")
w("Scripts: " + "; ".join(f"`{rel(p)}` ({first_comment(p)})" for p in sorted((ROOT / "scripts").rglob("*"))
                           if p.is_file()) + ".")
talos = ROOT / "talos"
nodes = sorted(f"{p.parent.name}/{p.name.split('.')[0]}" for p in (talos / "nodes").rglob("*.yaml.j2"))
patches = sorted(f"{d.name} ({sum(1 for _ in d.glob('*.yaml*'))})" for d in (talos / "patches").iterdir() if d.is_dir())
w("")
w(f"Talos (`talos/`): base `talos/machineconfig.yaml.j2`, nodes {cell(nodes)}; patches {cell(patches)}. "
  "Render: `scripts/render-machine-config.sh`; versions: `kubernetes/core/system-upgrade/tuppr/upgrades/`.")
w("")
w("Workflows (`.github/workflows/`):")
w("")
wf = load(sorted((ROOT / ".github" / "workflows").glob("*.yaml")))
for f in sorted(wf):
    d = wf[f][0]
    on = d.get("on") or d.get(True) or {}
    on = sorted(on) if isinstance(on, dict) else ([on] if isinstance(on, str) else sorted(on))
    w(f"- `{Path(f).name}`: {d.get('name', '-')} (on {cell(on)})")

w("")
w("## 8. Where to look")
w("")
for line in (
    "New app → skill `app-deploy`; pattern `kubernetes/apps/self-hosted/sure` (cnpg + dragonfly + kopiur + Kanidm).",
    "Database or cache → skill `database-add`; components in `kubernetes/components/{cnpg,dragonfly}`.",
    "Backups/restore → skill `backup-restore`; component `kubernetes/components/kopiur` (MIGRATION.md).",
    "Route or SSO gate → skill `ingress-add`; Kanidm clients in section 4, Envoy gates = SecurityPolicy files.",
    "Secret → skill `secret-add`; section 3 maps Secret → Infisical path.",
    "Who serves a hostname → section 2.",
    "Alerts → `PrometheusRule` files, LogsQL rules in `kubernetes/platform/observability/vmalert/app/`, routing in "
    "`kubernetes/platform/observability/kube-prometheus-stack/alertmanagerconfig.yaml`.",
    "Talos change or node reboot → skill `talos-update`, `talos/` and `just talos ...`.",
    "Talos/Kubernetes upgrade → `kubernetes/core/system-upgrade/tuppr/upgrades/`.",
    "Flux root and layer Kustomizations → `kubernetes/flux/cluster/`.",
    "Shared alerts and OCI repos for every namespace → `kubernetes/components/common/`.",
    "Renovate rules → `.renovate/` and `.renovaterc.json5`; PR review → skill `pr-review`.",
    "VPS edge (towonel hub, caddy-l4, crowdsec, gatus) → `docker/bifrost/`, bootstrap `ansible/bifrost/`.",
    "Terraform (garage buckets, forgejo, harbor) → `terraform/`, run by tofu-controller; never `tofu init` locally.",
    "Broken app → skill `debug-app`; Flux stuck → skill `flux-reconcile`.",
):
    w(f"- {line}")

if errors:
    sys.exit("InfisicalSecret template errors:\n" + "\n".join(errors))
text = "\n".join(L).rstrip() + "\n"
if "--check" in sys.argv:
    sys.exit(0 if OUT.exists() and OUT.read_text() == text else 1)
OUT.write_text(text)
print(f"{rel(OUT)}: {len(L)} lines")
