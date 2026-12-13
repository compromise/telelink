import SwiftUI

/// Minimal spike UI — validates the three gates:
/// 1) installs & opens  2) NWConnection probe returns numbers
/// 3) .ovpn share sheet can hand off to OpenVPN Connect
@MainActor
final class NodeStore: ObservableObject {
    @Published var nodes: [VpnNode] = []
    @Published var loading = false
    @Published var probingID: String? = nil
    @Published var errorText: String? = nil

    /// Auto-search: fetch + score + probe top 10, no tap needed.
    func load(autoProbe: Bool = true) async {
        loading = true; errorText = nil
        do {
            nodes = try await VpnGateService.fetchNodes()
            loading = false
            if autoProbe { await probeTop(10) }
        } catch {
            errorText = "自动搜寻失败（检查网络后下拉重试）：\(error.localizedDescription)"
            loading = false
        }
    }

    func probe(_ node: VpnNode) async {
        probingID = node.id
        let result = await ProbeEngine.probe(node: node)
        if let i = nodes.firstIndex(where: { $0.id == node.id }) {
            nodes[i].probe = result
            nodes.sort { $0.displayScore > $1.displayScore }
        }
        probingID = nil
    }

    /// Probe top-N by provisional score, sequentially (spike-simple).
    func probeTop(_ n: Int = 10) async {
        for node in Array(nodes.prefix(n)) { await probe(node) }
    }
}

struct ContentView: View {
    @StateObject private var store = NodeStore()

    var body: some View {
        NavigationStack {
            List(store.nodes) { node in
                NodeRow(node: node, probing: store.probingID == node.id) {
                    Task { await store.probe(node) }
                }
            }
            .navigationTitle("TeleLink")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("测前10") { Task { await store.probeTop() } }
                        .disabled(store.nodes.isEmpty || store.probingID != nil)
                }
            }
            .overlay {
                if store.loading { ProgressView("拉取 VPNGate 节点…") }
                else if let e = store.errorText {
                    VStack(spacing: 12) {
                        Text(e).multilineTextAlignment(.center)
                        Button("重试") { Task { await store.load() } }
                    }.padding()
                }
            }
            .safeAreaInset(edge: .bottom) {
                Text("VPNGate 为志愿者节点，流量经他人服务器，重要账号勿走。本 App 不是 VPN，只筛选/探活/导出。")
                    .font(.caption2).foregroundStyle(.secondary)
                    .padding(8)
            }
        }
        .task {
            if store.nodes.isEmpty { await store.load() }
            // Long-term: re-search every 15 min while open.
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 15 * 60 * 1_000_000_000)
                if !Task.isCancelled { await store.load() }
            }
        }
        .refreshable { await store.load() }
    }
}

struct NodeRow: View {
    let node: VpnNode
    let probing: Bool
    let onProbe: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("\(node.countryShort) · \(node.countryLong)").font(.headline)
                Spacer()
                Text("\(node.displayScore)").font(.title3.bold())
                    .foregroundStyle(node.probe == nil ? .secondary : .primary)
            }
            Text("\(node.ip):\(node.port) \(node.proto) · 报告 \(node.reportedPingMs)ms · \(String(format: "%.0f", node.speedMbps))Mbps · 会话 \(node.sessions)")
                .font(.caption).foregroundStyle(.secondary)
            if let p = node.probe {
                Text(p.reachable
                     ? "实测 avg \(p.avgRttMs ?? 0)ms · 抖动 \(p.jitterMs ?? 0)ms · 丢包 \(p.lossPercent)% · 样本 \(p.samplesMs.map(String.init).joined(separator: "/"))"
                     : "实测不可达（\(p.attempts) 次全失败）")
                    .font(.caption)
                    .foregroundStyle(p.reachable ? .green : .red)
            }
            HStack(spacing: 16) {
                Button(probing ? "探活中…" : "TCP 探活", action: onProbe)
                    .disabled(probing)
                if let file = VpnGateService.ovpnFile(for: node) {
                    ShareLink(item: file) { Text("导出 .ovpn") }
                }
            }
            .font(.subheadline)
        }
        .padding(.vertical, 2)
    }
}
