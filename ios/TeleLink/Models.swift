import Foundation

struct VpnNode: Identifiable, Hashable {
    let id: String
    let hostName: String
    let ip: String
    let port: Int
    let proto: String            // "TCP" / "UDP"
    let countryLong: String
    let countryShort: String
    let reportedPingMs: Int
    let reportedSpeedBps: Int64
    let sessions: Int
    let operatorName: String
    let ovpnBase64: String
    var provisionalScore: Int = 0
    var probe: ProbeResult? = nil

    var speedMbps: Double { Double(reportedSpeedBps) / 1_000_000 }
    var displayScore: Int { probe?.measuredScore ?? provisionalScore }
}

struct ProbeResult: Hashable {
    let samplesMs: [Int]         // successful TCP connect times
    let attempts: Int
    var reachable: Bool { !samplesMs.isEmpty }
    var avgRttMs: Int? {
        guard !samplesMs.isEmpty else { return nil }
        return samplesMs.reduce(0, +) / samplesMs.count
    }
    var jitterMs: Int? {
        guard samplesMs.count > 1 else { return samplesMs.isEmpty ? nil : 0 }
        let diffs = zip(samplesMs.dropFirst(), samplesMs).map { abs($0 - $1) }
        return diffs.reduce(0, +) / diffs.count
    }
    var lossPercent: Int {
        attempts > 0 ? (attempts - samplesMs.count) * 100 / attempts : 100
    }
    var measuredScore: Int = 0
}
