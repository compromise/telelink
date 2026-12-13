import Foundation

/// Fetches the public VPNGate node list (same endpoints as Android).
/// Network whitelist: vpngate.net / download.vpngate.jp only.
enum VpnGateService {
    static let urls = [
        "https://www.vpngate.net/api/iphone/",
        "https://download.vpngate.jp/api/iphone/"
    ]

    static func fetchNodes() async throws -> [VpnNode] {
        var lastError: Error = URLError(.badServerResponse)
        for raw in urls {
            guard let url = URL(string: raw) else { continue }
            do {
                var req = URLRequest(url: url, timeoutInterval: 30)
                req.setValue("TeleLink-iOS/0.1", forHTTPHeaderField: "User-Agent")
                let (data, resp) = try await URLSession.shared.data(for: req)
                guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                      let text = String(data: data, encoding: .utf8) else {
                    lastError = URLError(.badServerResponse); continue
                }
                let nodes = parseCSV(text)
                if !nodes.isEmpty { return nodes }
                lastError = URLError(.cannotParseResponse)
            } catch { lastError = error }
        }
        throw lastError
    }

    static func parseCSV(_ csv: String) -> [VpnNode] {
        var seen = Set<String>()
        var out: [VpnNode] = []
        for rawLine in csv.split(separator: "\n") {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            if line.isEmpty || line.hasPrefix("*") || line.hasPrefix("#") { continue }
            let cols = line.split(separator: ",", omittingEmptySubsequences: false).map(String.init)
            guard cols.count >= 15 else { continue }
            let ip = cols[1].trimmingCharacters(in: .whitespaces)
            let ovpnB64 = cols[14].trimmingCharacters(in: .whitespaces)
            guard !ip.isEmpty, !ovpnB64.isEmpty else { continue }

            let ovpnText = Data(base64Encoded: ovpnB64)
                .flatMap { String(data: $0, encoding: .utf8) } ?? ""
            let (remoteHost, remotePort, proto) = extractRemote(ovpnText, fallback: ip)
            let finalIP = remoteHost.isEmpty ? ip : remoteHost
            let id = "vg_\(finalIP)_\(remotePort)_\(proto)"
            guard seen.insert(id).inserted else { continue }

            let ping = Int(cols[3]) ?? 999
            let speed = Int64(cols[4]) ?? 0
            let countryShort = cols[6].uppercased()
            var node = VpnNode(
                id: id,
                hostName: cols[0].isEmpty ? finalIP : cols[0],
                ip: finalIP, port: remotePort, proto: proto,
                countryLong: cols[5].isEmpty ? countryShort : cols[5],
                countryShort: countryShort.isEmpty ? "--" : countryShort,
                reportedPingMs: ping, reportedSpeedBps: speed,
                sessions: Int(cols[7]) ?? 0,
                operatorName: cols[12].isEmpty ? "Volunteer" : cols[12],
                ovpnBase64: ovpnB64)
            node.provisionalScore = TelecomScorer.provisionalScore(
                countryShort: countryShort, proto: proto, port: remotePort,
                reportedPingMs: ping, reportedSpeedBps: speed)
            out.append(node)
        }
        return out.sorted { $0.provisionalScore > $1.provisionalScore }
    }

    static func extractRemote(_ ovpn: String, fallback: String) -> (String, Int, String) {
        var host = fallback, port = 443, proto = "TCP"
        for rawLine in ovpn.split(separator: "\n") {
            let parts = rawLine.split(whereSeparator: { $0 == " " || $0 == "\t" }).map(String.init)
            guard let head = parts.first?.lowercased() else { continue }
            if head == "proto", parts.count > 1 {
                proto = parts[1].lowercased().contains("udp") ? "UDP" : "TCP"
            } else if head == "remote", parts.count > 1 {
                host = parts[1]
                if parts.count > 2, let p = Int(parts[2]), (1...65535).contains(p) { port = p }
                if parts.count > 3 { proto = parts[3].lowercased().contains("udp") ? "UDP" : "TCP" }
            }
        }
        return (host, port, proto)
    }

    /// Decodes the embedded .ovpn and writes it to a temp file for sharing.
    static func ovpnFile(for node: VpnNode) -> URL? {
        guard let data = Data(base64Encoded: node.ovpnBase64) else { return nil }
        let name = "telelink-\(node.countryShort)-\(node.ip.replacingOccurrences(of: ":", with: "-"))-\(node.port).ovpn"
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(name)
        do { try data.write(to: url, options: .atomic); return url } catch { return nil }
    }
}
