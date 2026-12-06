#!/usr/bin/env bash
# 从现有 Chrome profile 生成「裸 profile」：只保留登录态三件套 + 必要配置。
#
# 原理：整份 profile 里 99% 是缓存/历史/书签/扩展/内置模型，网站根本读不到，
# 对指纹毫无帮助；真正需要的是 cookie + localStorage + IndexedDB（登录态配套）。
# 实测：286M / 3731 文件 → 4.8M / 284 文件（60x）。
#
# 前置条件（不满足就退出，不做兜底）：
#   1. 停掉 ui_server / MCP 服务（否则浏览器占用 profile，复制出来不一致）
#   2. 确认没有 chrome 持有 $SRC 这个 user-data-dir
#
# 用法：
#   ./tools/make_bare_profile.sh                    # 默认 src=data/profiles/chrome dst=...chrome.bare
#   ./tools/make_bare_profile.sh <src> <dst>
# 之后：验证 dst 登录态 → mv 旧 profile 备份 → mv dst 到正式路径 → 重启服务。

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${1:-$ROOT/data/profiles/chrome}"
DST="${2:-$ROOT/data/profiles/chrome.bare}"

# 前置检查：有 chrome 占着源 profile 就直接失败，不静默复制
if ps -eo cmd | grep -F "$SRC" | grep -q '/opt/google/chrome/chrome'; then
  echo "错误：仍有 chrome 占用 $SRC，请先停服务并杀掉该 profile 的浏览器" >&2
  exit 1
fi
[ -d "$SRC" ] || { echo "错误：源 profile 不存在: $SRC" >&2; exit 1; }

rm -rf "$DST"
mkdir -p "$DST"

# 保留：Cookies / Local Storage / IndexedDB / Preferences / Local State / 小配置文件
# 删除：缓存 / 历史 / 书签 / 密码库 / 扩展数据 / 内置模型 / 会话恢复 / 过大组件
rsync -a \
  --exclude='Cache/' --exclude='Code Cache/' --exclude='GPUCache/' \
  --exclude='DawnWebGPUCache/' --exclude='DawnGraphiteCache/' \
  --exclude='History*' --exclude='Favicons*' --exclude='Sessions/' \
  --exclude='optimization_guide_model_store/' --exclude='WasmTtsEngine/' \
  --exclude='WidevineCdm/' --exclude='CertificateRevocation/' \
  --exclude='GPUPersistentCache/' --exclude='Safe Browsing/' \
  --exclude='ActorSafetyLists/' --exclude='hyphen-data/' --exclude='ZxcvbnData/' \
  --exclude='OptimizationHints/' --exclude='segmentation_platform/' \
  --exclude='BrowserMetrics*' --exclude='Singleton*' \
  --exclude='Login Data*' --exclude='Web Data*' --exclude='Account Web Data*' \
  --exclude='shared_proto_db/' --exclude='File System/' --exclude='Service Worker/' \
  --exclude='Network Action Predictor/' --exclude='Affiliation Database/' \
  --exclude='DIPS*' --exclude='GCM Store/' --exclude='Shared Dictionary/' \
  --exclude='WebStorage/' \
  "$SRC"/ "$DST"/

echo "裸 profile: $DST"
echo "  大小: $(du -sh "$DST" | cut -f1)   文件数: $(find "$DST" -type f | wc -l)"
echo "  登录态: $(du -sh "$DST/Default/Cookies" "$DST/Default/Local Storage" "$DST/Default/IndexedDB" 2>/dev/null | tr '\n' ' ')"
echo "验证: 用 $DST 打开平台首页，确认输入框不是「点击登录」，再替换正式 profile。"
