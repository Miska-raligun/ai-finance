#!/usr/bin/env bash
# 一键部署 / 更新(服务器上用)。
#
#   sudo ./deploy.sh                 更新到 DEPLOY_BRANCH(默认 main)最新版并重启
#   sudo ./deploy.sh --ref <提交>    部署指定提交或分支(回滚就用它)
#   sudo ./deploy.sh --force         有本地改动时先 git stash 收起来再部署
#   sudo bash deploy.sh --dir <仓库>  脚本不在仓库里时(比如第一次从 origin/main 取出来跑)
#
# 做的事,按顺序:
#   1. 检查环境(git / python3 / curl),有本地改动就停下(什么都没动)
#   2. 拉代码、切到目标版本
#   3. Python 虚拟环境和依赖;第一次部署时生成 backend/.env
#   4. 备份数据库(tools/backup_db.py)
#   5. 前端:默认从 GitHub 下载 CI 为这个提交构建好的包(服务器不用装 Node、不占 CPU);
#      DEPLOY_FRONTEND=build 时改为在本机构建。先放到临时目录再整体换上,
#      旧版本的静态文件保留几天,部署前就打开着的页面还能加载它们
#   6. 重启 systemd 服务(DEPLOY_SERVICES,没有的跳过),检查健康地址
#
# 配置都在 backend/config.py(值写在 backend/.env),这里读 DEPLOY_* / PIP_INDEX_URL / NPM_REGISTRY。
# 数据库迁移在服务启动时自动执行。
set -euo pipefail
umask 022    # 构建出来的文件要让 Nginx 读得到

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ORIG_ARGS=("$@")
SELF_HASH="$(sha256sum "${BASH_SOURCE[0]}" | cut -d' ' -f1)"   # 启动时的脚本内容,更新后对比用
REF=""
FORCE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="${2:?--ref 后面要跟提交或分支}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --dir) ROOT="$(cd "${2:?--dir 后面要跟仓库目录}" && pwd)"; shift 2 ;;
    -h|--help) sed -n '2,21p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "不认识的参数:$1(看 --help)" >&2; exit 2 ;;
  esac
done
[ -d "$ROOT/.git" ] || { echo "$ROOT 不是仓库目录(用 --dir 指定)" >&2; exit 2; }

BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV="$BACKEND/venv"
PY="$VENV/bin/python"
TS="$(date +%Y%m%d-%H%M%S)"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '\033[1;33m    ⚠ %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

# 用 root 跑时,git / pip / npm 以对应目录的属主身份执行:
# 不会在仓库里留下 root 的文件,也不会触发 git 的 "dubious ownership"。
as_owner() {
  local path="$1"; shift
  local owner
  owner="$(stat -c %U "$path")"
  if [ "$(id -u)" = 0 ] && [ "$owner" != root ]; then
    # 代理和自定义证书的环境变量要带过去,不然 pip / npm 在有代理的机器上连不上
    sudo -u "$owner" -H --preserve-env="$KEEP_ENV" -- "$@"
  else
    "$@"
  fi
}
KEEP_ENV="http_proxy,https_proxy,no_proxy,HTTP_PROXY,HTTPS_PROXY,NO_PROXY,SSL_CERT_FILE,\
REQUESTS_CA_BUNDLE,PIP_CERT,PIP_CONFIG_FILE,NODE_EXTRA_CA_CERTS,NPM_CONFIG_USERCONFIG,\
npm_config_https_proxy,npm_config_noproxy"
git_() { as_owner "$ROOT" git -C "$ROOT" "$@"; }
# 路径还不存在时,按离它最近的已存在的上级目录算属主
nearest() { local p="$1"; while [ ! -e "$p" ]; do p="$(dirname "$p")"; done; printf '%s' "$p"; }

# 读配置:新代码里有 config.py 且虚拟环境可用时读它;否则用给定的默认值
cfg() {
  local val
  if [ -x "$PY" ] && [ -f "$BACKEND/config.py" ] && val="$("$PY" "$BACKEND/config.py" "$1" 2>/dev/null)"; then
    printf '%s' "$val"
  else
    printf '%s' "${2:-}"
  fi
}

# ── 1. 检查 ─────────────────────────────────────────────────────────
step "检查环境"
command -v git >/dev/null || die "没有 git"
command -v python3 >/dev/null || die "没有 python3"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 版本是 $(python3 --version),需要 3.10 以上"
command -v curl >/dev/null || die "没有 curl"
info "git $(git --version | awk '{print $3}') · $(python3 --version)"

# 提示里要让用户重跑的命令:脚本不在仓库里时(第一次从 origin/main 取出来跑)带上 --dir
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
if [ "$(dirname "$SELF")" = "$ROOT" ]; then RERUN="sudo ./deploy.sh"; else RERUN="sudo bash $SELF --dir $ROOT"; fi

LOCAL_CHANGES="$(git_ status --porcelain --untracked-files=no -- . ':(exclude)frontend/dist')"
if [ -n "$LOCAL_CHANGES" ]; then
  as_owner "$(nearest "$BACKEND/logs")" mkdir -p "$BACKEND/logs"
  PATCH="$BACKEND/logs/local-changes-$TS.patch"
  git_ diff -- . ':(exclude)frontend/dist' | as_owner "$BACKEND/logs" tee "$PATCH" >/dev/null
  echo "$LOCAL_CHANGES" | sed 's/^/    /'
  if [ "$FORCE" != 1 ]; then
    die "上面这些文件在服务器上被改过(改动已另存到 $PATCH),这次没有做任何改动。
  配置请写进 backend/.env,不要改代码文件(名字和含义见 backend/config.py)。
  把需要的值搬到 .env 之后,用  $RERUN --force  重新运行:本地改动会先 git stash 收起来,不会丢。"
  fi
  git_ stash push -q -m "deploy.sh $TS"
  info "本地改动已 git stash(找回:git stash list),另存在 $PATCH"
fi

# ── 2. 代码 ─────────────────────────────────────────────────────────
# 出错退出时:旧 dist 被删了就放回去;代码已经切过去了就说清楚现在的状态
DIST_KEEP=""
restore_dist() {     # 只要旧 dist 没了就放回去;出错退出时也会调用
  if [ -n "$DIST_KEEP" ] && [ ! -d "$FRONTEND/dist" ]; then
    cp -a "$DIST_KEEP/dist" "$FRONTEND/dist"    # 谁拷出来的谁拷回去,cp -a 保留原属主
  fi
}
SWITCHED=0
on_exit() {
  local code=$?
  restore_dist
  [ -n "$DIST_KEEP" ] && rm -rf "$DIST_KEEP"
  if [ "$code" != 0 ] && [ "$SWITCHED" = 1 ]; then
    printf '\n\033[1;31m✗ 部署没完成(上面是出错的那一步)。\033[0m\n' >&2
    printf '    代码已切到 %s,服务还没重启,线上仍是 %s。\n' "${NEW:0:7}" "${PREV:0:7}" >&2
    printf '    修好问题后重新运行:%s\n' "$RERUN" >&2
    printf '    或者把代码切回去:  %s --ref %s\n' "$RERUN" "${PREV:0:7}" >&2
  fi
}
trap on_exit EXIT
step "更新代码"
DEPLOYED_MARK="$ROOT/.git/ai-finance-deployed"     # 上一次成功部署的提交
PREV="$(cat "$DEPLOYED_MARK" 2>/dev/null || git_ rev-parse HEAD)"
TARGET="${REF:-$(cfg DEPLOY_BRANCH main)}"
git_ fetch -q --prune origin

# 老版本把 frontend/dist 提交在仓库里;新版本不再提交它,切过去时 git 会把它删掉。
# 先留一份,删掉后立刻放回去,网站不断档。
if [ -n "$(git_ ls-files frontend/dist | head -1)" ] && [ -d "$FRONTEND/dist" ]; then
  DIST_KEEP="$(mktemp -d)"
  cp -a "$FRONTEND/dist" "$DIST_KEEP/dist"
  git_ checkout -q -- frontend/dist
  git_ clean -fdq -- frontend/dist
fi

if git_ show-ref -q --verify "refs/remotes/origin/$TARGET"; then
  if git_ show-ref -q --verify "refs/heads/$TARGET"; then
    git_ checkout -q "$TARGET"
    git_ merge -q --ff-only "origin/$TARGET" \
      || die "本地 $TARGET 分支和远端分叉了(服务器上有人提交过?),请手动处理后再部署"
  else
    git_ checkout -q -b "$TARGET" --track "origin/$TARGET"
  fi
else
  git_ rev-parse -q --verify "$TARGET^{commit}" >/dev/null || die "找不到 $TARGET"
  git_ checkout -q --detach "$TARGET"
fi
NEW="$(git_ rev-parse HEAD)"

if [ -n "$DIST_KEEP" ]; then
  restore_dist
  rm -rf "$DIST_KEEP"
  DIST_KEEP=""
fi
info "${PREV:0:7} → ${NEW:0:7}  ($(git_ log -1 --format=%s HEAD))"

# 这次拉下来的 deploy.sh 和正在跑的不一样:换新版本从头再跑一遍(拉代码那步已是空操作)
if [ -z "${DEPLOY_REEXEC:-}" ] && [ "$(sha256sum "$ROOT/deploy.sh" | cut -d' ' -f1)" != "$SELF_HASH" ]; then
  info "部署脚本有更新,换新版本继续"
  exec env DEPLOY_REEXEC=1 bash "$ROOT/deploy.sh" "${ORIG_ARGS[@]}" --dir "$ROOT"
fi

SWITCHED=1

# ── 3. Python ───────────────────────────────────────────────────────
step "Python 依赖"
[ -d "$VENV" ] || as_owner "$BACKEND" python3 -m venv "$VENV"
PIP_ARGS=(-q --disable-pip-version-check)
PIP_INDEX="$(cfg PIP_INDEX_URL)"
[ -n "$PIP_INDEX" ] && PIP_ARGS+=(-i "$PIP_INDEX")
as_owner "$VENV" "$VENV/bin/pip" install "${PIP_ARGS[@]}" -r "$BACKEND/requirements.txt"
info "已安装 requirements.txt"

if [ ! -f "$BACKEND/.env" ]; then
  as_owner "$BACKEND" "$PY" "$BACKEND/config.py" --init-env
fi
MISSING="$("$PY" "$BACKEND/config.py" --missing)"
case " $MISSING " in *" SECRET_KEY "*) die "backend/.env 里没有 SECRET_KEY,服务起不来" ;; esac
case " $MISSING " in *" DEEPSEEK_API_KEY "*)
  warn "backend/.env 没填 DEEPSEEK_API_KEY:用户自己没配模型时 AI 功能不可用" ;; esac

# ── 4. 备份 ─────────────────────────────────────────────────────────
step "备份数据库"
# 以数据库文件属主(也就是服务的运行用户)的身份备份,备份目录的属主跟着一致
BACKUP="$(as_owner "$(nearest "$(cfg DB_FILE "$BACKEND/records.db")")" \
  "$PY" "$BACKEND/tools/backup_db.py" "before-${NEW:0:7}" --path-only)"
info "${BACKUP:-数据库还不存在(新部署),跳过}"

# ── 5. 前端 ─────────────────────────────────────────────────────────
rm -rf "$FRONTEND/dist.new"
if [ "$(cfg DEPLOY_FRONTEND download)" = build ]; then
  step "构建前端(本机)"
  command -v node >/dev/null && command -v npm >/dev/null \
    || die "DEPLOY_FRONTEND=build 需要 Node.js 18 以上;或者去掉这项,改用云端构建好的包"
  NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
  [ "$NODE_MAJOR" -ge 18 ] || die "Node 版本是 $(node -v),需要 18 以上"
  NPM_ARGS=(--no-audit --no-fund --loglevel=error --update-notifier=false)
  NPM_REG="$(cfg NPM_REGISTRY)"
  [ -n "$NPM_REG" ] && NPM_ARGS+=(--registry "$NPM_REG")
  LOCK_HASH="$(sha256sum "$FRONTEND/package-lock.json" | cut -c1-16)"
  if [ "$(cat "$FRONTEND/node_modules/.deploy-lock" 2>/dev/null)" != "$LOCK_HASH" ]; then
    (cd "$FRONTEND" && as_owner "$FRONTEND" npm ci "${NPM_ARGS[@]}")
    echo "$LOCK_HASH" | as_owner "$FRONTEND" tee "$FRONTEND/node_modules/.deploy-lock" >/dev/null
    info "已安装 node_modules"
  fi
  (cd "$FRONTEND" && as_owner "$FRONTEND" npx vite build --outDir dist.new --emptyOutDir --logLevel error)
else
  step "下载前端(云端构建)"
  URL="$(cfg DEPLOY_DIST_URL)"
  if [ -z "$URL" ]; then
    # 默认:origin 所在 GitHub 仓库的 frontend-builds 发布页(公开仓库,不用登录)
    SLUG="$(git_ remote get-url origin | sed -E 's#^.*github\.com[:/]+##; s#\.git$##')"
    [[ "$SLUG" == */* && "$SLUG" != *github* ]] \
      || die "origin 不是 GitHub 仓库,请在 .env 里设 DEPLOY_DIST_URL"
    URL="https://github.com/$SLUG/releases/download/frontend-builds/dist-{sha}.tar.gz"
  fi
  URL="${URL//\{sha\}/$NEW}"
  PKG="$(mktemp -d)"
  WAIT="$(cfg DEPLOY_DIST_WAIT 900)"
  START=$SECONDS
  printf '    %s ' "$URL"
  until curl -fsSL --retry 2 -o "$PKG/dist.tar.gz" "$URL" 2>/dev/null \
        && curl -fsSL --retry 2 -o "$PKG/dist.tar.gz.sha256" "$URL.sha256" 2>/dev/null; do
    if [ $((SECONDS - START)) -ge "$WAIT" ]; then
      echo
      rm -rf "$PKG"
      die "等了 $WAIT 秒还没下载到 ${NEW:0:7} 的前端包。看一下 GitHub Actions 里「前端构建发布」
  有没有跑完、有没有失败。这个提交如果不在 main 上(或是这个功能之前的老版本),云端没有它的包,
  可以临时用  ${RERUN/sudo /sudo DEPLOY_FRONTEND=build }  在本机构建。"
    fi
    printf '.'; sleep 15     # 刚推送时 CI 还在构建,等一会儿
  done
  echo
  (cd "$PKG" && echo "$(awk '{print $1}' dist.tar.gz.sha256)  dist.tar.gz" | sha256sum -c --quiet -) \
    || { rm -rf "$PKG"; die "前端包校验和不对,已放弃(没有改动线上前端)"; }
  chmod 755 "$PKG"; chmod 644 "$PKG"/*
  as_owner "$FRONTEND" mkdir "$FRONTEND/dist.new"
  as_owner "$FRONTEND" tar -xzf "$PKG/dist.tar.gz" --no-same-owner -C "$FRONTEND/dist.new"
  rm -rf "$PKG"
  [ -f "$FRONTEND/dist.new/index.html" ] || die "前端包里没有 index.html"
  info "已下载并校验"
fi

KEEP_DAYS="$(cfg DEPLOY_KEEP_ASSETS_DAYS 14)"
KEPT=0
if [ -d "$FRONTEND/dist/assets" ]; then
  while IFS= read -r -d '' f; do
    name="$(basename "$f")"
    if [ ! -e "$FRONTEND/dist.new/assets/$name" ]; then
      as_owner "$FRONTEND" cp -p "$f" "$FRONTEND/dist.new/assets/$name"
      KEPT=$((KEPT + 1))
    fi
  done < <(find "$FRONTEND/dist/assets" -maxdepth 1 -type f -mtime "-$KEEP_DAYS" -print0)
fi
rm -rf "$FRONTEND/dist.old"
[ -d "$FRONTEND/dist" ] && mv "$FRONTEND/dist" "$FRONTEND/dist.old"
mv "$FRONTEND/dist.new" "$FRONTEND/dist"
rm -rf "$FRONTEND/dist.old"
info "已换上新前端(保留了 $KEPT 个 $KEEP_DAYS 天内的旧版本文件)"

# ── 6. 重启 ─────────────────────────────────────────────────────────
SWITCHED=0     # 之后的失败另有提示
step "重启服务"
sys_() { if [ "$(id -u)" = 0 ]; then systemctl "$@"; else sudo systemctl "$@"; fi; }
RESTARTED=0
if command -v systemctl >/dev/null; then
  for svc in $(cfg DEPLOY_SERVICES "jzflask ai-finance-mcp ai-finance-minimax-mcp"); do
    if systemctl cat "$svc" >/dev/null 2>&1; then
      sys_ restart "$svc"
      info "已重启 $svc"
      RESTARTED=$((RESTARTED + 1))
    else
      info "没有 $svc 这个服务,跳过"
    fi
  done
fi

if [ "$RESTARTED" = 0 ]; then
  warn "没有重启任何服务(这台机器上没找到 DEPLOY_SERVICES 里的服务),跳过健康检查"
else
  HEALTH_URL="$(cfg DEPLOY_HEALTH_URL http://127.0.0.1:5000/api/heartbeat)"
  printf '    等待 %s ' "$HEALTH_URL"
  OK=0
  for _ in $(seq 1 30); do
    BODY="$(curl -fsS -m 3 "$HEALTH_URL" 2>/dev/null || true)"
    if grep -q '"status": *"ok"' <<<"$BODY"; then OK=1; break; fi
    printf '.'; sleep 2
  done
  echo
  if [ "$OK" != 1 ]; then
    die "服务 60 秒内没有正常响应。
  看日志:  sudo journalctl -u $(cfg DEPLOY_SERVICES jzflask | awk '{print $1}') -n 80 --no-pager
  回到上一版:  sudo ./deploy.sh --ref ${PREV:0:7}
  数据库备份:  $BACKUP"
  fi
  grep -q "\"${NEW:0:7}\"" <<<"$BODY" \
    || warn "健康检查返回的版本号和 ${NEW:0:7} 对不上:$BODY"
  info "健康检查通过"
fi

echo "$NEW" | as_owner "$ROOT/.git" tee "$DEPLOYED_MARK" >/dev/null
step "完成:${PREV:0:7} → ${NEW:0:7}"
[ "$PREV" != "$NEW" ] && info "回滚:sudo ./deploy.sh --ref ${PREV:0:7}"
[ -n "$BACKUP" ] && info "部署前的数据库备份:$BACKUP"
true
