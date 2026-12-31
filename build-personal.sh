#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "--check" ]]; then
  cd "$(dirname "$0")"
  python3 source/check-build-payloads.py
  python3 test-r4.py
  python3 test-r8.py
  exit 0
fi
if [[ "${1:-}" != "--build" ]]; then
  echo '运行 bash build-personal.sh --build 以创建独立分支并启动 GitHub Actions。'
  exit 0
fi
repo=khrastal-cyber/chiaki-personal
old=video/0077-latency-lab
new=video/pace-1.0-p1-l2-early
pin=7f055013788fd2ce15ed8e6c32458fe07e196642
dir=$(cd "$(dirname "$0")" && pwd)
for tool in git gh; do
  command -v "$tool" >/dev/null || { echo "缺少 $tool，请先安装。"; exit 1; }
done
export GH_HOST=github.com
gh auth status --hostname github.com >/dev/null 2>&1 || { echo '先运行 gh auth login 登录 GitHub。'; exit 1; }
visibility=$(gh repo view "$repo" --json visibility --jq .visibility)
echo "仓库 $repo ($visibility) · 新分支 $new"
echo '将上传源码并启动 Windows 构建。公开仓库的源码也会公开。成功后生成 Release 草稿。'
read -r -p '输入 1.0 继续，其他输入取消。 ' confirm
[[ "$confirm" == 1.0 ]] || exit 0
if command -v python3 >/dev/null; then
  (cd "$dir" && python3 source/check-build-payloads.py)
fi
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
function project_git79() {
  git -c http.version=HTTP/1.1 -c protocol.version=1 -c credential.helper= -c 'credential.helper=!gh auth git-credential' "$@"
}
project_git79 clone --depth=1 --no-tags --single-branch --branch "$old" "https://github.com/$repo.git" "$temp/repo"
cd "$temp/repo"
[[ "$(git rev-parse HEAD)" == "$pin" ]] || { echo '0077 的分支头与核验版本不同，未上传。'; exit 1; }
existing=$(project_git79 ls-remote --heads origin "refs/heads/$new")
[[ -z "$existing" ]] || { echo 'Chiaki Pace P1 分支已存在，未改动。请在 Actions 中查看该分支。'; exit 1; }
git checkout -b "$new"
mkdir -p source/v20 reference branding/personal-0071 .github/workflows licenses/upstream
files=(.gitattributes .github/workflows/xbox-personal-73.yml .gitignore LICENSE R8-notes.md README.md THIRD-PARTY-NOTICES.md analyze-r8.py branding/chiaki-wordmark-87a63b0c401aafab.png branding/personal-0071/assets.zip branding/personal-scene.png branding/ps5-pro-card-f5eb700fe0346fe6.png build-personal.sh licenses/upstream/AGPL-3.0-only-OpenSSL.txt licenses/upstream/COPYING reference/0046-workflow.yml.txt reference/R8-changes.diff reference/R9-changes.diff reference/file-sha256.json reference/payload-hashes.json render-r8.cpp.in source/check-build-payloads.py source/gpu.py source/msvc-vla.patch source/pairing.py source/registration.py source/stage-dlls.py source/stream-interface.py source/stream.py source/uwp-app.py source/v20/apply.py source/v20/ecdh.c source/v20/ecdh.h source/v20/gkcrypt.c source/v20/gkcrypt.h source/v20/transport.patch source/v20/verify.py source/verify-package.py test-r4.py test-r8.py)
for f in "${files[@]}"; do cp "$dir/$f" "$f"; done
if command -v python3 >/dev/null; then python3 source/check-build-payloads.py; fi
git add -- "${files[@]}"
login=$(gh api user --jq .login)
uid=$(gh api user --jq .id)
git -c user.name="$login" -c user.email="$uid+$login@users.noreply.github.com" commit -m "Chiaki Pace 1.0 P1 L2+ and Early+ (F)"
# Empty expected object means create only, including when another push races this script.
project_git79 push --force-with-lease="refs/heads/$new:" origin "HEAD:refs/heads/$new"
echo "https://github.com/$repo/actions/workflows/xbox-personal-73.yml"
if ! gh workflow run xbox-personal-73.yml --repo "$repo" --ref "$new"; then
  echo "新分支已创建。自动触发失败，请在上述页面手动选择 $new 并运行。"
  exit 1
fi
echo '已请求构建。请等 Actions 完成。'
echo "https://github.com/$repo/releases"
