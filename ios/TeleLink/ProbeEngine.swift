import Foundation
import Network

/// On-device TCP connect probe via NWConnection — the core value that
/// only a native app can provide (measures THIS phone's real route).
enum ProbeEngine {
    /// One TCP handshake timing; nil on failure/timeout.
    static func tcpConnectMs(host: String, port: Int, timeout: TimeInterval = 3) async -> Int? {
        guard let nwPort = NWEndpoint.Port(rawValue: UInt16(clamping: port)) else { return nil }
        return await withCheckedContinuation { cont in
            let conn = NWConnection(host: NWEndpoint.Host(host), port: nwPort, using: .tcp)
            let start = Date()
            var finished = false
            let lock = NSLock()
            func finish(_ value: Int?) {
                lock.lock(); defer { lock.unlock() }
                guard !finished else { return }
                finished = true
                conn.cancel()
                cont.resume(returning: value)
            }
            conn.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    finish(Int(Date().timeIntervalSince(start) * 1000))
                case .failed, .cancelled:
                    finish(nil)
                default:
                    break
                }
            }
            conn.start(queue: .global(qos: .userInitiated))
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { finish(nil) }
        }
    }

    /// N attempts (default 5, like Android) → samples / loss / jitter.
    static func probe(node: VpnNode, attempts: Int = 5) async -> ProbeResult {
        var samples: [Int] = []
        for _ in 0..<attempts {
            if let ms = await tcpConnectMs(host: node.ip, port: node.port) {
                samples.append(ms)
            }
        }
        var result = ProbeResult(samplesMs: samples, attempts: attempts)
        result.measuredScore = TelecomScorer.measuredScore(node: node, probe: result)
        return result
    }
}
