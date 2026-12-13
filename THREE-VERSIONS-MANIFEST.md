# TeleLink 三版本入仓清单

仓库 https://github.com/compromise/telelink （后续改进微调以此为准）

## 安卓 v1（大哥第一版 + 自动搜寻修复重编译）
- 源码包：telelink-source.zip（已在仓库根）+ 原始包 workspace/user/files/telelink-2026-12-13-08-07-18_0_z2n9.zip
- APK：TeleLink-debug.apk 20,208,416B SHA256 a461440c433663eab910a2288cc7ba23377f0ff542692118b109396d91280be8（修复版，仓库现有为旧版 dcccf27c 需替换）
- 本地：workspace/telelink/

## 安卓 v2（大哥第二版，含URnetwork集成+镜像解析修复）
- 源码：workspace/telelink-v2/（原始包 telelink-2026-12-13-11-15-40_3_o5m7.zip）
- APK：TeleLink-v2-debug.apk 20,273,952B SHA256 782805f713aa754b673f1f8e5a967bc5fc5a2124a978a5d80be82312d91810c9（未入仓，20MB上传控件失败，分片在 telelink-v2/split/ part00-02）

## iPhone版（SwiftUI）
- 源码：ios/TeleLink/*.swift + ios/project.yml + .github/workflows/ios.yml（已入仓触发编译）
- IPA：TeleLink-unsigned-ipa 76KB Actions Run#4 https://github.com/compromise/telelink/actions/runs/49071380733 artifact，sha256 9e810c5bf7bf91192ba66a4b77a989b92eb172ab3c59e82c22ca4d8a894e863d（未入仓文件区，在Actions产物）

## 待上传缺口
1. v1修复版APK替换仓库旧APK
2. v2源码包 + v2 APK（整包或分片）
3. IPA下载后入仓/挂Release
建议结构：android-v1/ android-v2/ ios/ releases挂APK+IPA
