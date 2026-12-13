import Foundation

/// Scoring mirrors Android `TelecomScorer.kt` exactly (same weights),
/// so both ends rank identically. Keep in sync via docs/scoring.md.
enum TelecomScorer {
    static let tier1Asia: Set<String> = ["JP", "HK", "TW", "SG", "KR", "MO"]
    static let tier2Pacific: Set<String> = ["US", "CA", "AU", "NZ", "MY", "TH", "VN"]
    static let antiQosTcpPorts: Set<Int> = [443, 995, 993, 8443, 80, 465]

    static func provisionalScore(countryShort: String, proto: String, port: Int,
                                 reportedPingMs: Int, reportedSpeedBps: Int64) -> Int {
        let code = countryShort.uppercased()
        let regionPts = tier1Asia.contains(code) ? 24 : (tier2Pacific.contains(code) ? 15 : 6)
        let mbps = Double(reportedSpeedBps) / 1_000_000
        let speedPts = mbps >= 100 ? 18 : mbps >= 40 ? 14 : mbps >= 15 ? 10 : mbps >= 5 ? 6 : 2
        let pingPts: Int
        switch reportedPingMs {
        case 1...40: pingPts = 14
        case 41...100: pingPts = 10
        case 101...180: pingPts = 6
        default: pingPts = 2
        }
        let tcpBonus = proto == "TCP" ? (antiQosTcpPorts.contains(port) ? 8 : 4) : 0
        return min(max(regionPts + speedPts + pingPts + tcpBonus, 0), 68)
    }

    static func measuredScore(node: VpnNode, probe: ProbeResult) -> Int {
        guard probe.reachable, let avg = probe.avgRttMs, probe.lossPercent < 100 else { return 0 }
        let lossPts = max(42.0 * (1.0 - Double(min(probe.lossPercent, 60)) / 60.0), 0)
        let rttPts: Double
        switch avg {
        case ...55: rttPts = 30
        case ...120: rttPts = 30 - Double(avg - 55) / 65.0 * 8
        case ...220: rttPts = 22 - Double(avg - 120) / 100.0 * 12
        case ...380: rttPts = 10 - Double(avg - 220) / 160.0 * 8
        default: rttPts = 1
        }
        let jitter = probe.jitterMs ?? 0
        let jitterPts: Double
        switch jitter {
        case ...5: jitterPts = 14
        case ...20: jitterPts = 14 - Double(jitter - 5) / 15.0 * 6
        case ...60: jitterPts = 8 - Double(jitter - 20) / 40.0 * 7
        default: jitterPts = 0
        }
        let code = node.countryShort.uppercased()
        let regionPts = tier1Asia.contains(code) ? 6.0 : (tier2Pacific.contains(code) ? 3.0 : 0)
        let tcpBonus = node.proto == "TCP" ? (antiQosTcpPorts.contains(node.port) ? 4.0 : 2.0) : 0
        let bwPts = node.speedMbps >= 60 ? 4.0 : node.speedMbps >= 20 ? 2.5 : node.speedMbps >= 5 ? 1.0 : 0
        return min(max(Int((lossPts + rttPts + jitterPts + regionPts + tcpBonus + bwPts).rounded()), 1), 100)
    }
}
