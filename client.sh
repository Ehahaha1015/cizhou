#!/usr/bin/env bash
set -u
port=$1 state=$2
shift 2
umask 077
if [[ -z ${LINGO_PROFILE_FILE:-} ]]; then
    profile_file=$state/profile
else
    profile_file=$LINGO_PROFILE_FILE
fi
(
    flock -x 8 || exit 1
    if [[ ! -s $profile_file ]]; then
        python3 -c 'import secrets; print(secrets.token_hex(16))' > "$profile_file.tmp" &&
            mv -f -- "$profile_file.tmp" "$profile_file"
    fi
) 8>"$profile_file.lock" || exit 1
IFS= read -r profile < "$profile_file" || exit 1
if [[ ! $profile =~ ^[0-9a-f]{32}$ ]]; then
    printf '%s\n' '档案标识无效，请检查档案文件。' >&2
    exit 1
fi
if ! { exec 3<>"/dev/tcp/127.0.0.1/$port"; } 2>/dev/null; then
    printf '无法连接 127.0.0.1:%s。请启动服务。\n' "$port" >&2
    exit 1
fi

tab=$'\t'
dir=en-zh
role=访客
color= reset=
if [[ -t 1 && -z ${NO_COLOR:-} ]]; then
    color=$'\e[1;36m'
    reset=$'\e[0m'
fi

split_line() {
    local raw=$1
    fields=()
    while [[ $raw == *"$tab"* ]]; do
        fields+=("${raw%%"$tab"*}")
        raw=${raw#*"$tab"}
    done
    fields+=("$raw")
}

receive() {
    local raw
    if ! IFS= read -r -t "${1:-20}" raw <&3; then
        printf '%s\n' '连接已关闭或响应超时，请重新启动客户端。' >&2
        exit 1
    fi
    split_line "$raw"
}

request() {
    local field
    for field in "$@"; do
        if [[ $field == *[$'\t\r\n']* ]]; then
            printf '%s\n' '字段不能含制表符或换行。' >&2
            return 1
        fi
    done
    local IFS=$'\t'
    printf '%s\n' "$*" >&3 || exit 1
    local timeout=20
    if [[ $1 == TRANSLATE ]]; then timeout=65; fi
    receive "$timeout"
    if [[ ${fields[0]} == ERR ]]; then
        printf '  ! [%s] %s\n' "${fields[1]}" "${fields[2]}" >&2
        return 1
    fi
    if [[ ${fields[0]} != OK ]]; then
        printf '%s\n' '服务响应格式错误。' >&2
        exit 1
    fi
}

translate_encoded() {
    local target=$1 source=$2 encoded=$3 complete='' rows i
    if [[ -z $target || -z $encoded || ${#encoded} -gt 7600 ]]; then
        printf '%s\n' '请输入目标语种和原文，原文最多 5700 个 UTF-8 字节。' >&2
        return 1
    fi
    request TRANSLATE "$source" "$target" "$encoded" || return 1
    rows=${fields[2]:-}
    if [[ ${fields[1]:-} != TRANSLATE || ! $rows =~ ^[1-6]$ ]]; then
        printf '%s\n' '翻译响应格式错误，请重新连接。' >&2
        exit 1
    fi
    for ((i=0; i<rows; i++)); do
        receive
        if [[ ${fields[0]} != ROW || ${#fields[@]} != 2 ]]; then
            printf '%s\n' '译文分帧格式错误，请重新连接。' >&2
            exit 1
        fi
        complete+=${fields[1]}
    done
    printf '%s' "$complete" | base64 --decode || return 1
    printf '\n'
}

translate_text() {
    local encoded
    encoded=$(printf '%s' "$2" | head -c 5701 | base64 -w0) || return 1
    translate_encoded "$1" "${3:-auto}" "$encoded"
}

translate_file() {
    local encoded
    if [[ ! -f $2 || ! -r $2 ]]; then
        printf '%s\n' '原文文件不可读取。' >&2
        return 1
    fi
    encoded=$(set -o pipefail; head -c 5701 -- "$2" | base64 -w0) || return 1
    translate_encoded "$1" "${3:-auto}" "$encoded"
}

translate_command() {
    local input=$1 target original='' line=''
    if [[ -z $input ]]; then
        printf '%s\n' '用法：/translate 目标语 [原文]，例如 /translate ja 你好。'
        return 1
    fi
    target=${input%% *}
    if [[ $input == *' '* && -n ${input#* } ]]; then
        translate_text "$target" "${input#* }"
        return $?
    fi
    printf '%s\n' '输入多行原文，单独输入 .end 提交，输入 .cancel 取消。'
    while IFS= read -r line; do
        case "$line" in
            .end) translate_text "$target" "${original%$'\n'}"; return $? ;;
            .cancel) return 0 ;;
        esac
        original+="$line"$'\n'
        if (( ${#original} > 5701 )); then
            printf '%s\n' '原文超长，已取消。' >&2
            return 1
        fi
    done
    return 0
}

label() {
    case "$1" in
        zh-en) printf 汉英 ;;
        zh-zh) printf 汉汉 ;;
        en-zh) printf 英汉 ;;
        en-en) printf 英英 ;;
    esac
}

print_entry() {
    printf '\n  %s%s%s  [%s]\n  %s\n' "$color" "${fields[2]}" "$reset" \
        "$(label "${fields[1]}")" "${fields[3]}"
    if [[ -n ${fields[4]} ]]; then printf '  例  %s\n' "${fields[4]}"; fi
}

lookup() {
    request LOOKUP "$dir" "$1" || return 1
    if [[ ${fields[2]} == 0 ]]; then
        printf '  未找到「%s」。可用 /prefix 查看联想。\n' "$1"
    else
        receive
        print_entry
    fi
}

prefix() {
    request PREFIX "$dir" "$1" 8 || return 1
    local total=${fields[2]}
    printf '  联想结果（%s 条）\n' "$total"
    for (( i=0; i<total; i++ )); do
        receive
        printf '  %-22s %s\n' "${fields[2]}" "${fields[3]}"
    done
}

history() {
    local limit=$1 raw=$2
    request HISTORY "$limit" || return 1
    local total=${fields[2]} status
    if [[ $raw == 1 ]]; then
        printf 'utc_time\tdirection\tterm\thit\n'
    else
        printf '  最近 %s 条精确查询（UTC）\n' "$total"
    fi
    for (( i=0; i<total; i++ )); do
        receive
        if [[ $raw == 1 ]]; then
            printf '%s\t%s\t%s\t%s\n' "${fields[@]:1}"
        else
            status=未命中
            if [[ ${fields[4]} == 1 ]]; then status=命中; fi
            printf '  %s  %-5s  %s  %s\n' "${fields[1]}" "${fields[2]}" "${fields[3]}" "$status"
        fi
    done
}

export_history() (
    local target=$1 tmp
    if [[ -z $target || -d $target || $target == */ ]]; then
        printf '%s\n' '用法：/export 文件名.tsv' >&2
        exit 1
    fi
    tmp=$(mktemp -- "$(dirname -- "$target")/.lingo-export.XXXXXXXX") || exit 1
    trap 'rm -f -- "$tmp"' EXIT
    history 100 1 > "$tmp" && ln -T -- "$tmp" "$target" &&
        printf '  已导出到 %s\n' "$target"
)

stats() {
    request STATS || return 1
    printf '  汉英 %s  │  汉汉 %s  │  英汉 %s  │  英英 %s\n' "${fields[@]:2}"
}

batch() {
    local file=$1 term count=0 failures=0
    if [[ ! -f $file || ! -r $file ]]; then
        printf '%s\n' '批量文件不可读取。' >&2
        return 1
    fi
    while IFS= read -r term || [[ -n $term ]]; do
        term=${term%$'\r'}
        [[ -n $term ]] || continue
        if (( count == 100 )); then
            printf '%s\n' '  已处理前 100 个非空词条。'
            break
        fi
        ((count+=1))
        lookup "$term" || ((failures+=1))
    done < "$file"
    printf '  批量结束，读取 %s 个非空词条，其中 %s 个请求失败。\n' "$count" "$failures"
    (( failures == 0 ))
}

set_direction() {
    if [[ $1 =~ ^(zh-en|zh-zh|en-zh|en-en)$ ]]; then
        dir=$1
        return 0
    fi
    printf '%s\n' '词典方向须为 zh-en、zh-zh、en-zh 或 en-en。' >&2
    return 1
}

help_text() {
    cat <<'HELP'
  输入词条                      精确查询，可包含空格
  /mode zh-en|zh-zh|en-zh|en-en   切换汉英、汉汉、英汉、英英
  /prefix 前缀                  查看最多 8 条联想
  /batch 文件名                 UTF-8 文本，每行一词，最多 100 条
  /history [数量]               最近查询，默认 10 条
  /export 文件名.tsv            导出最近 100 条，目标须为新文件
  /stats                        查看各词典词条数
  /translate 目标语 [原文]       DeepSeek 翻译，省略原文可输入多行
  /login  /logout               进入或退出管理员身份
  /put  /delete                 录入、更新或删除词条
  /help  /quit                  查看命令或退出
HELP
}

request HELLO "$profile" || exit 1
if (( $# )); then
    action=$1
    shift
    case "$action:$#" in
        lookup:2|prefix:2|batch:2)
            set_direction "$1" || exit 2
            "$action" "$2"
            exit $?
            ;;
        history:0|history:1) history "${1:-10}" 0; exit $? ;;
        export:1) export_history "$1"; exit $? ;;
        stats:0) stats; exit $? ;;
        translate:2|translate:3) translate_text "$@"; exit $? ;;
        translate-file:2|translate-file:3) translate_file "$@"; exit $? ;;
        *) printf '%s\n' '命令模式：lookup/prefix/batch 方向 参数，history/export/stats，或 translate/translate-file 目标语 原文或文件 [源语言]。' >&2; exit 2 ;;
    esac
fi

printf '\n%s词舟  /  LINGO%s\n' "$color" "$reset"
printf '四向词典  ·  127.0.0.1:%s  ·  /help 查看命令\n\n' "$port"
stats
while true; do
    printf '\n%s%s%s · %s > ' "$color" "$(label "$dir")" "$reset" "$role"
    IFS= read -r text || break
    argument=
    if [[ $text == *' '* ]]; then argument=${text#* }; fi
    case "${text%% *}" in
        /quit) request QUIT; break ;;
        /help) help_text ;;
        /mode) set_direction "$argument" ;;
        /prefix) prefix "$argument" ;;
        /history) history "${argument:-10}" 0 ;;
        /export) export_history "$argument" ;;
        /batch) batch "$argument" ;;
        /stats) stats ;;
        /translate) translate_command "$argument" ;;
        /login)
            if [[ $role == 管理员 ]]; then printf '  当前已登录。\n'; continue; fi
            printf '管理员口令：'
            IFS= read -rs password || break
            printf '\n'
            role=访客
            if [[ -n $password ]]; then
                request LOGIN "$password" && role=管理员 && printf '  已登录。\n'
            fi
            unset password
            ;;
        /logout) request LOGOUT && role=访客 && printf '  已退出管理员。\n' ;;
        /put)
            if [[ $role != 管理员 ]]; then printf '  请先使用 /login。\n'; continue; fi
            printf '  当前词典：%s\n' "$(label "$dir")"
            IFS= read -rp '  词条：' term && IFS= read -rp '  释义：' definition &&
                IFS= read -rp '  例句（可空）：' example || break
            request PUT "$dir" "$term" "$definition" "$example" && printf '  已保存。\n'
            ;;
        /delete)
            if [[ $role != 管理员 ]]; then printf '  请先使用 /login。\n'; continue; fi
            IFS= read -rp '  要删除的词条：' term &&
                IFS= read -rp '  输入 y 确认：' confirmation || break
            if [[ $confirmation == y ]] && request DELETE "$dir" "$term"; then
                printf '  已删除 %s 条。\n' "${fields[2]}"
            fi
            ;;
        /*) printf '  未知命令。输入 /help 查看列表。\n' ;;
        '') ;;
        *) lookup "$text" ;;
    esac
done
