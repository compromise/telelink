#!/usr/bin/env python3
"""TeleLink P0 subscription generator (stdlib only).

Stable entry + freshness + measured ranking + UR fallback:
  fetch VPNGate mirrors -> telecom-affinity score (same weights as PWA, /68)
  -> TCP probe top candidates (measured RTT/loss, re-rank)
  -> write docs/sub/{clash.yaml,singbox.json,nodes.json,README.md}
UR fallback: only when UR_HOST/UR_TOKEN/UR_HTTP_PORT env are set (local/private
use). The token is a personal credential: never commit a generated file that
contains it to the public repo. Public subscription = VPNGate only.

Run: python3 tools/gen_subscription.py [--top 20] [--probe 40] [--no-probe]
"""
import argparse, base64, concurrent.futures, json, os, re, socket, sys, time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SOURCES = [
    "https://cdn.jsdelivr.net/gh/GeorgeXie2333/vpngate-list-mirror@latest/data/vpngate.csv",
    "https://fastly.jsdelivr.net/gh/GeorgeXie2333/vpngate-list-mirror@latest/data/vpngate.csv",
    "https://raw.githubusercontent.com/GeorgeXie2333/vpngate-list-mirror/main/data/vpngate.csv",
    "https://cdn.jsdelivr.net/gh/fdciabdul/Vpngate-Scraper-API@main/json/data.json",
    "https://raw.githubusercontent.com/fdciabdul/Vpngate-Scraper-API/main/json/data.json",
]
T1 = {"JP", "HK", "TW", "SG", "KR", "MO"}
T2 = {"US", "CA", "AU", "NZ", "MY", "TH", "VN"}
PORTS = {443, 995, 993, 8443, 80, 465}
# 219.100.37.0/24: whole segment times out on China Telecom (user phone
# 2026-12-15/16, all TL nodes) though TCP-probe OK from GitHub Actions.
# Probe vantage != user network, so hard-exclude known-dead segments.
BLOCKED_PREFIXES = ("219.100.37.",)
MAX_PER_24 = 2  # one operator segment must not flood the subscription
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "sub"


def score(n):
    region = 24 if n["cc"] in T1 else 15 if n["cc"] in T2 else 6
    mbps = n["speed"] / 1e6
    sp = 18 if mbps >= 100 else 14 if mbps >= 40 else 10 if mbps >= 15 else 6 if mbps >= 5 else 2
    pg = 14 if 1 <= n["ping"] <= 40 else 10 if n["ping"] <= 100 else 6 if n["ping"] <= 180 else 2
    tcp = (8 if n["port"] in PORTS else 4) if n["proto"] == "TCP" else 0
    return min(68, region + sp + pg + tcp)


def parse_ovpn(b64):
    try:
        text = base64.b64decode(b64).decode("utf-8", "ignore")
    except Exception:
        return None
    host, port, proto = "", 443, "TCP"
    for line in text.splitlines():
        p = line.strip().split()
        if not p:
            continue
        if p[0] == "proto" and len(p) > 1:
            proto = "UDP" if "udp" in p[1].lower() else "TCP"
        if p[0] == "remote" and len(p) > 1:
            host = p[1]
            if len(p) > 2 and p[2].isdigit() and 0 < int(p[2]) < 65536:
                port = int(p[2])
            if len(p) > 3:
                proto = "UDP" if "udp" in p[3].lower() else "TCP"
    return (host, port, proto, text) if host else None


def _node(host, ip, port, proto, country, cc, ping, speed, sessions, op, b64, ovpn):
    n = dict(host=host or ip, ip=ip, port=port, proto=proto, country=country or cc,
             cc=(cc or "--").upper(), ping=int(ping or 999), speed=int(speed or 0),
             sessions=int(sessions or 0), op=op or "Volunteer", b64=b64, ovpn=ovpn)
    n["score"] = score(n)
    return n


def parse_csv(text):
    out, seen = [], set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "*#":
            continue
        c = line.split(",", 14)
        if len(c) < 15:
            continue
        parsed = parse_ovpn(c[14].strip())
        if not parsed:
            continue
        host, port, proto, ovpn = parsed
        key = f"{host}_{port}_{proto}"
        if key in seen:
            continue
        seen.add(key)
        out.append(_node(c[0], host, port, proto, c[5] or c[6], c[6],
                         _int(c[3], 999), _int(c[4]), _int(c[7]), c[12], c[14].strip(), ovpn))
    return out


def parse_json(text):
    try:
        data = json.loads(text)
    except Exception:
        return []
    arr = data if isinstance(data, list) else data.get("servers", [])
    if arr and isinstance(arr[0], dict) and isinstance(arr[0].get("servers"), list):
        arr = [s for x in arr for s in x.get("servers", [])]
    out, seen = [], set()
    for c in arr:
        b64 = c.get("openvpn_configdata_base64") or c.get("OpenVPN_ConfigData_Base64") or ""
        parsed = parse_ovpn(b64) if b64 else None
        if not parsed:
            continue
        host, port, proto, ovpn = parsed
        key = f"{host}_{port}_{proto}"
        if key in seen:
            continue
        seen.add(key)
        out.append(_node(c.get("hostname"), host, port, proto,
                         c.get("country_long") or c.get("countrylong"),
                         c.get("country_short") or c.get("countryshort"),
                         _int(c.get("ping"), 999), _int(c.get("speed")),
                         _int(c.get("num_vpn_sessions") or c.get("numvpnsessions")),
                         c.get("operator"), b64, ovpn))
    return out


def _int(v, default=0):
    try:
        return int(float(v))
    except Exception:
        return default


def fetch():
    errors = []
    for url in SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TeleLink-sub/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                text = r.read().decode("utf-8", "ignore")
            nodes = parse_json(text) if text.lstrip()[:1] in "[{" else parse_csv(text)
            if nodes:
                print(f"source ok: {url} -> {len(nodes)} nodes")
                return sorted(nodes, key=lambda n: -n["score"]), url
            errors.append(f"{url}: empty")
        except Exception as e:  # mirror down/blocked: try next, never stall
            errors.append(f"{url}: {e}")
    raise SystemExit("all sources failed:\n" + "\n".join(errors))


def probe_one(n, tries=3, timeout=3.0):
    """Measured ranking: TCP connect RTT + loss. UDP nodes are not probed."""
    if n["proto"] != "TCP":
        return n
    rtts = []
    for _ in range(tries):
        t0 = time.monotonic()
        try:
            with socket.create_connection((n["ip"], n["port"]), timeout=timeout):
                rtts.append((time.monotonic() - t0) * 1000)
        except Exception:
            pass
    n["probe_tries"] = tries
    n["probe_ok"] = len(rtts)
    n["probe_rtt_ms"] = round(min(rtts), 1) if rtts else None
    n["probe_loss"] = round(1 - len(rtts) / tries, 2)
    return n


def rerank(nodes, probe_n):
    probe_n = max(probe_n, len(nodes))  # probe all: top-40 pool was one segment
    head, tail = nodes[:probe_n], nodes[probe_n:]
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
        head = list(ex.map(probe_one, head))
    rtts = sorted(n["probe_rtt_ms"] for n in head if n.get("probe_rtt_ms"))
    if rtts and rtts[len(rtts) // 2] < 2:
        # A local egress proxy is accepting every connect (seen on the dev VM:
        # 0.1ms to JP). Measured ranking would be fiction: keep score order.
        print(f"WARNING: median probe RTT {rtts[len(rtts)//2]}ms <2ms, probe vantage "
              "unreliable (proxy intercept?); keeping estimated-score order")
        for n in head:
            n["probe_suspect"] = True
        # still apply load tier: overloaded AUTH_FAILED regardless of RTT
        return sorted(head, key=lambda n: (0 if n.get("sessions",0)<=30 else 1 if n.get("sessions",0)<=50 else 2, -n["score"])) + tail
    def key(n):
        # reachable first; overloaded nodes (sessions>50) AUTH_FAILED in
        # 2026-12-16 laptop dial test despite low RTT, so load tier beats RTT.
        load = 0 if n.get("sessions", 0) <= 30 else 1 if n.get("sessions", 0) <= 50 else 2
        return (0 if n.get("probe_ok") else 1, load, n.get("probe_loss", 1),
                n.get("probe_rtt_ms") or 99999, -n["score"])
    return sorted(head, key=key) + tail


def ovpn_block(text, tag):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.S)
    return m.group(1).strip() if m else ""


def ovpn_field(text, name):
    m = re.search(rf"^{name}\s+(\S+)", text, re.M)
    return m.group(1) if m else ""


def node_name(n, i):
    rtt = f"-{int(n['probe_rtt_ms'])}ms" if n.get("probe_rtt_ms") and not n.get("probe_suspect") else ""
    return f"TL{i:02d}-{n['cc']}-{n['proto']}{n['port']}{rtt}-{n['ip']}"


def ur_fallback():
    """UR fallback proxies from env only; returns [] when unset (public build)."""
    url = os.environ.get("UR_PROXY_URL", "")
    if url:  # UR Proxies page HTTPS hosted proxy: URL itself is the credential
        from urllib.parse import urlparse, unquote
        u = urlparse(url)
        if u.hostname:
            # UR hosted HTTPS proxy: https://<token>.<host>:<port>, token is in
            # the hostname (sent via TLS SNI), there is no username/password.
            print("WARNING: UR proxy URL present -> generated files are PRIVATE, do not commit/publish")
            return [dict(name="UR-fallback-HTTPS", type="http", server=u.hostname,
                         port=u.port or 443, username="", password="",
                         tls=True, sni=u.hostname)]
    host, token = os.environ.get("UR_HOST", ""), os.environ.get("UR_TOKEN", "")
    http_port, socks_port = os.environ.get("UR_HTTP_PORT", ""), os.environ.get("UR_SOCKS_PORT", "")
    if not (host and token and (http_port or socks_port)):
        return []
    print("WARNING: UR token present -> generated files are PRIVATE, do not commit/publish")
    out = []
    if http_port:
        out.append(dict(name="UR-fallback-HTTP", type="http", server=host,
                        port=int(http_port), username=token, password="x"))
    if socks_port:
        out.append(dict(name="UR-fallback-SOCKS5", type="socks5", server=host,
                        port=int(socks_port), username=token, password="x", udp=True))
    return out


def write_clash(nodes, ur, stamp):
    # Header/DNS/groups mirror erick-hj010/vpngate-auto-sub build_clash.py
    # (verified shape): DoH via the auto group, IP-literal health check,
    # REJECT tail. Import as subscription URL, never paste .ovpn here.
    lines = [f"# TeleLink subscription - generated {stamp} - VPNGate OpenVPN (mihomo/Clash Meta >=1.19.34)",
             "# Ranking: telecom-affinity score + TCP probe from generator host (not China Telecom).",
             "mixed-port: 7890", "allow-lan: false", "mode: rule", "log-level: info", "ipv6: false",
             "dns:", "  enable: true", "  listen: 127.0.0.1:1053", "  ipv6: false",
             "  enhanced-mode: redir-host", "  nameserver:",
             "    - https://8.8.8.8/dns-query#TeleLink-Auto",
             "    - https://1.1.1.1/dns-query#TeleLink-Auto",
             "  proxy-server-nameserver:", "    - 223.5.5.5", "    - 8.8.8.8",
             "  default-nameserver:", "    - 223.5.5.5", "proxies:"]
    names = []
    for i, n in enumerate(nodes, 1):
        name, text = node_name(n, i), n["ovpn"]
        cipher = ovpn_field(text, "cipher") or "AES-128-CBC"
        auth = (ovpn_field(text, "auth") or "SHA1").upper()
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", cipher + auth + str(n['ip'])):
            continue
        lines += [f'  - name: "{name}"', "    type: openvpn", f"    server: {n['ip']}",
                  f"    port: {n['port']}", f"    proto: {n['proto'].lower()}",
                  f"    udp: {str(n['proto'] == 'UDP').lower()}",
                  # vpngate-auto-sub: always vpn/vpn; data-ciphers must list ONLY
                  # the node cipher or mihomo handshakes then blackholes data.
                  '    username: "vpn"', '    password: "vpn"',
                  f"    cipher: {cipher}", f"    data-ciphers: [{cipher}]",
                  f"    data-ciphers-fallback: {cipher}", f"    auth: {auth}",
                  '    comp-lzo: "no"']
        names.append(name)
        for tag in ("ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2"):
            b = ovpn_block(text, tag)
            if b:
                lines.append(f"    {tag}: |")
                lines += ["      " + l for l in b.splitlines()]
        kd = ovpn_field(text, "key-direction")
        if kd.isdigit():
            lines.append(f"    key-direction: {kd}")
    for p in ur:  # UR fallback sits after VPNGate nodes in the url-test pool
        names.append(p["name"])
        lines += [f'  - name: "{p["name"]}"', f"    type: {p['type']}",
                  f"    server: {p['server']}", f"    port: {p['port']}"]
        if p["username"]:
            lines += [f"    username: {p['username']}", f"    password: \"{p['password']}\""]
        if p.get("udp"):
            lines.append("    udp: true")
        if p.get("tls"):
            lines += ["    tls: true", f"    sni: {p.get('sni', p['server'])}"]
    vpn_names, ur_names = names[:len(names)-len(ur)], names[len(names)-len(ur):] if ur else []
    q = lambda xs: ", ".join(f'"{x}"' for x in xs)
    lines += ["proxy-groups:",
              "  - name: TeleLink-Auto", "    type: url-test",
              "    url: https://1.1.1.1/cdn-cgi/trace", "    expected-status: 200",
              "    interval: 180", "    tolerance: 80", "    lazy: false",
              f"    proxies: [{q(vpn_names)}]",
              # fallback: VPNGate pool first, UR only as last resort; no DIRECT
              # (fail-closed, never silently leak to direct when pool is dead)
              "  - name: TeleLink-Fallback", "    type: fallback",
              "    url: https://1.1.1.1/cdn-cgi/trace", "    expected-status: 200",
              "    interval: 180", "    lazy: false",
              f"    proxies: [{q(vpn_names + ur_names + ['REJECT'])}]",
              "  - name: TeleLink", "    type: select",
              f'    proxies: ["TeleLink-Auto", "TeleLink-Fallback", {q(names)}]',
              "rules:", "  - MATCH,TeleLink", ""]
    text_out = "\n".join(lines)
    validate_clash(text_out, names)
    tmp = OUT / "clash.yaml.tmp"
    tmp.write_text(text_out, encoding="utf-8"); tmp.replace(OUT / "clash.yaml")
    return names


def validate_clash(text, names):
    """Stdlib structural gate: refuse to publish a broken subscription.
    Catches .ovpn-as-YAML, missing mihomo openvpn fields, dup names,
    dangling group refs. Full parse is done in CI/tests with PyYAML/mihomo -t."""
    assert "\t" not in text, "tab in YAML"
    assert not re.search(r"^dev\s+tun", text, re.M), ".ovpn leaked into YAML"
    for k in ("proxies:", "proxy-groups:", "rules:", "type: openvpn",
              "data-ciphers:", "comp-lzo:", 'username: "vpn"'):
        assert k in text, f"missing {k}"
    assert len(names) == len(set(names)) and names, "empty/dup proxy names"
    for n in names:
        assert text.count(f'name: "{n}"') == 1, f"name {n} not unique"
    print(f"validate_clash ok: {len(names)} proxies")


def write_singbox(nodes, ur, stamp):
    endpoints, outbounds = [], []
    for i, n in enumerate(nodes, 1):
        text = n["ovpn"]
        ep = {"type": "openvpn-client", "tag": node_name(n, i), "server": n["ip"],
              "server_port": n["port"], "network": n["proto"].lower()}
        if re.search(r"^auth-user-pass", text, re.M):
            ep.update(username="vpn", password="vpn")
        tls = {}
        ca = ovpn_block(text, "ca")
        if ca:
            tls["certificate"] = ca.splitlines()
        cert, key = ovpn_block(text, "cert"), ovpn_block(text, "key")
        if cert:
            tls["client_certificate"] = cert.splitlines()
        if key:
            tls["client_key"] = key.splitlines()
        if tls:
            ep["tls"] = tls
        endpoints.append(ep)
    for p in ur:
        if p["type"] == "socks5":
            ob = {"type": "socks", "tag": p["name"], "server": p["server"],
                  "server_port": p["port"], "version": "5",
                  "username": p["username"], "password": p["password"]}
        else:
            ob = {"type": "http", "tag": p["name"], "server": p["server"],
                  "server_port": p["port"]}
            if p["username"]:
                ob.update(username=p["username"], password=p["password"])
            if p.get("tls"):
                ob["tls"] = {"enabled": True, "server_name": p.get("sni", p["server"])}
        outbounds.append(ob)
    vpn_tags = [e["tag"] for e in endpoints]
    tags = vpn_tags + [o["tag"] for o in outbounds]
    doc = {"_comment": f"TeleLink subscription generated {stamp}; openvpn-client endpoint needs sing-box >=1.14",
           "endpoints": endpoints,
           "outbounds": [{"type": "urltest", "tag": "TeleLink-Auto", "outbounds": vpn_tags,
                          "url": "https://1.1.1.1/cdn-cgi/trace", "interval": "5m"},
                         {"type": "selector", "tag": "TeleLink",
                          "outbounds": ["TeleLink-Auto"] + tags, "default": "TeleLink-Auto"},
                         *outbounds, {"type": "direct", "tag": "direct"}],
           "route": {"final": "TeleLink"}}
    (OUT / "singbox.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20, help="nodes in subscription")
    ap.add_argument("--probe", type=int, default=40, help="candidates to TCP-probe")
    ap.add_argument("--no-probe", action="store_true")
    args = ap.parse_args()
    nodes, source = fetch()
    nodes = [n for n in nodes if not n["ip"].startswith(BLOCKED_PREFIXES)]
    if not args.no_probe:
        nodes = rerank(nodes, args.probe)
    top, per24 = [], {}
    for n in nodes:  # diversify: cap per /24, skip overloaded if possible
        seg = ".".join(n["ip"].split(".")[:3])
        if per24.get(seg, 0) >= MAX_PER_24:
            continue
        per24[seg] = per24.get(seg, 0) + 1
        top.append(n)
        if len(top) >= args.top:
            break
    if len(top) < args.top:  # backfill ignoring cap rather than ship short
        for n in nodes:
            if n not in top:
                top.append(n)
            if len(top) >= args.top:
                break
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ur = ur_fallback()
    OUT.mkdir(parents=True, exist_ok=True)
    names = write_clash(top, ur, stamp)
    write_singbox(top, ur, stamp)
    meta = {"generated_at": stamp, "source": source, "total_nodes": len(nodes),
            "subscription_nodes": len(top), "ur_fallback": bool(ur),
            "ranking": "telecom-affinity score (/68) + TCP probe RTT/loss from generator host; not measured on China Telecom",
            "nodes": [{k: n.get(k) for k in ("cc", "country", "ip", "port", "proto", "ping",
                       "speed", "sessions", "score", "probe_rtt_ms", "probe_loss", "probe_suspect")}
                      | {"name": names[i]} for i, n in enumerate(top)]}
    (OUT / "nodes.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT}/clash.yaml singbox.json nodes.json top={len(top)} ur={bool(ur)} at {stamp}")
    for n in top[:5]:
        print(" ", n["cc"], n["ip"], n["proto"], n["port"], "score", n["score"],
              "probe", n.get("probe_rtt_ms"), "loss", n.get("probe_loss"))


if __name__ == "__main__":
    main()
