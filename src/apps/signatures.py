"""Signature set for application 2, the CPU-bound workload."""

from __future__ import annotations

import re
from typing import List, Tuple

SQLI: List[Tuple[str, str]] = [
    ("sqli_union_select",   r"(?i)union(?:[\s+]|%20)+(?:all(?:[\s+]|%20)+)?select"),
    ("sqli_or_equals",      r"(?i)(?:'|%27)(?:[\s+]|%20)*or(?:[\s+]|%20)+(?:'|%27)?\d"),
    ("sqli_or_1_1",         r"(?i)\bor(?:[\s+]|%20)+1(?:[\s+]|%20)*=(?:[\s+]|%20)*1\b"),
    ("sqli_select_from",    r"(?i)\bselect\b.{0,60}?\bfrom\b"),
    ("sqli_insert_into",    r"(?i)\binsert(?:[\s+]|%20)+into\b"),
    ("sqli_drop_table",     r"(?i)\bdrop(?:[\s+]|%20)+(?:table|database)\b"),
    ("sqli_update_set",     r"(?i)\bupdate\b.{0,40}?\bset\b.{0,20}?="),
    ("sqli_delete_from",    r"(?i)\bdelete(?:[\s+]|%20)+from\b"),
    ("sqli_comment_tail",   r"(?:--(?:[\s+]|%20)|#|/\*).{0,10}$"),
    ("sqli_sleep",          r"(?i)\b(?:sleep|pg_sleep|waitfor(?:[\s+]|%20)+delay)(?:[\s+]|%20)*\("),
    ("sqli_benchmark",      r"(?i)\bbenchmark(?:[\s+]|%20)*\((?:[\s+]|%20)*\d"),
    ("sqli_information_s",  r"(?i)\binformation_schema\b"),
    ("sqli_load_file",      r"(?i)\bload_file(?:[\s+]|%20)*\("),
    ("sqli_into_outfile",   r"(?i)\binto(?:[\s+]|%20)+(?:out|dump)file\b"),
    ("sqli_concat_ws",      r"(?i)\b(?:group_)?concat(?:_ws)?(?:[\s+]|%20)*\("),
    ("sqli_hex_literal",    r"(?i)\b0x[0-9a-f]{16,}\b"),
    ("sqli_char_fn",        r"(?i)\bchar(?:[\s+]|%20)*\((?:[\s+]|%20)*\d{2,3}(?:[\s+]|%20)*,"),
    ("sqli_cast_convert",   r"(?i)\b(?:cast|convert)(?:[\s+]|%20)*\(.{0,30}?\bas\b"),
    ("sqli_having_group",   r"(?i)\bhaving(?:[\s+]|%20)+\d+(?:[\s+]|%20)*="),
    ("sqli_order_by_num",   r"(?i)\border(?:[\s+]|%20)+by(?:[\s+]|%20)+\d{1,3}(?:--|%23|#)"),
    ("sqli_stacked_query",  r"(?i);(?:[\s+]|%20)*(?:select|insert|update|drop|exec)\b"),
    ("sqli_xp_cmdshell",    r"(?i)\bxp_cmdshell\b"),
    ("sqli_quote_quote",    r"(?:'|%27){2,}(?:[\s+]|%20)*(?:or|and)\b"),
    ("sqli_null_byte",      r"%00(?:'|%27|\bor\b)"),
    ("sqli_version_probe",  r"(?i)@@version|\bversion\(\)"),
]

XSS: List[Tuple[str, str]] = [
    ("xss_script_open",     r"(?i)<(?:%3c)?\s*script\b"),
    ("xss_script_encoded",  r"(?i)%3c(?:%2f)?script"),
    ("xss_javascript_uri",  r"(?i)javascript(?::|%3a)"),
    ("xss_vbscript_uri",    r"(?i)vbscript(?::|%3a)"),
    ("xss_data_uri_html",   r"(?i)data(?::|%3a)text/html"),
    ("xss_onerror",         r"(?i)\bonerror(?:[\s+]|%20)*="),
    ("xss_onload",          r"(?i)\bonload(?:[\s+]|%20)*="),
    ("xss_onmouseover",     r"(?i)\bon(?:mouse|key|focus|blur)\w*(?:[\s+]|%20)*="),
    ("xss_iframe",          r"(?i)<(?:%3c)?\s*iframe\b"),
    ("xss_object_embed",    r"(?i)<(?:%3c)?\s*(?:object|embed|applet)\b"),
    ("xss_svg_onload",      r"(?i)<svg\b[^>]{0,40}on\w+="),
    ("xss_img_src_js",      r"(?i)<img\b[^>]{0,40}src\s*=\s*['\"]?\s*j"),
    ("xss_eval_call",       r"(?i)\beval(?:[\s+]|%20)*\("),
    ("xss_alert_call",      r"(?i)\balert(?:[\s+]|%20)*\((?:[\s+]|%20)*(?:\d|['\"])"),
    ("xss_document_cookie", r"(?i)\bdocument\s*\.\s*cookie\b"),
    ("xss_window_location", r"(?i)\bwindow\s*\.\s*location\b"),
    ("xss_fromcharcode",    r"(?i)\bstring\s*\.\s*fromcharcode\b"),
    ("xss_expression_css",  r"(?i)\bexpression(?:[\s+]|%20)*\("),
    ("xss_base64_html",     r"(?i)base64(?:[\s+]|%20)*,(?:[A-Za-z0-9+/]{40,})"),
    ("xss_angle_encoded",   r"(?:%253c|&#x3c;|&lt;)\s*\w"),
]

TRAVERSAL: List[Tuple[str, str]] = [
    ("lfi_dotdot_slash",    r"(?:\.\.(?:/|%2f|\\|%5c)){2,}"),
    ("lfi_dotdot_encoded",  r"(?i)(?:%2e%2e(?:%2f|%5c)){2,}"),
    ("lfi_double_encoded",  r"(?i)(?:%252e%252e%252f){1,}"),
    ("lfi_etc_passwd",      r"(?i)/etc/(?:passwd|shadow|group)\b"),
    ("lfi_etc_hosts",       r"(?i)/etc/(?:hosts|resolv\.conf|crontab)\b"),
    ("lfi_proc_self",       r"(?i)/proc/self/(?:environ|cmdline|maps)\b"),
    ("lfi_win_ini",         r"(?i)(?:boot\.ini|win\.ini|system32\\)"),
    ("lfi_php_filter",      r"(?i)php://(?:filter|input|data)"),
    ("lfi_file_scheme",     r"(?i)\bfile(?::|%3a)//(?:/|%2f)"),
    ("lfi_null_truncate",   r"(?i)\.(?:php|jsp|asp)%00"),
    ("lfi_backslash_trav",  r"(?:\.\.\\){2,}"),
    ("lfi_absolute_var",    r"(?i)/var/(?:log|www)/[a-z0-9_./-]{4,}"),
]

RCE: List[Tuple[str, str]] = [
    ("rce_semicolon_cmd",   r"(?i)(?:;|%3b)(?:[\s+]|%20)*(?:cat|ls|id|whoami|uname|wget|curl|nc|bash|sh)\b"),
    ("rce_pipe_cmd",        r"(?i)(?:\||%7c)(?:[\s+]|%20)*(?:cat|ls|id|whoami|wget|curl|nc)\b"),
    ("rce_backtick",        r"(?i)(?:`|%60)[^`]{1,40}(?:`|%60)"),
    ("rce_dollar_paren",    r"(?i)\$\((?:[\s+]|%20)*\w+"),
    ("rce_amp_chain",       r"(?i)(?:&&|%26%26)(?:[\s+]|%20)*(?:cat|ls|id|curl|wget)\b"),
    ("rce_wget_http",       r"(?i)\bwget(?:[\s+]|%20)+https?(?::|%3a)"),
    ("rce_curl_pipe_sh",    r"(?i)\bcurl\b.{0,60}?\|(?:[\s+]|%20)*(?:ba)?sh\b"),
    ("rce_nc_listener",     r"(?i)\bnc(?:[\s+]|%20)+-[a-z]*e[a-z]*(?:[\s+]|%20)"),
    ("rce_bash_tcp",        r"(?i)/dev/tcp/\d"),
    ("rce_python_c",        r"(?i)\bpython\d?(?:[\s+]|%20)+-c(?:[\s+]|%20)"),
    ("rce_perl_e",          r"(?i)\bperl(?:[\s+]|%20)+-e(?:[\s+]|%20)"),
    ("rce_php_system",      r"(?i)\b(?:system|passthru|shell_exec|popen|proc_open)(?:[\s+]|%20)*\("),
    ("rce_base64_decode",   r"(?i)\bbase64_decode(?:[\s+]|%20)*\("),
    ("rce_cmd_exe",         r"(?i)\bcmd(?:\.exe)?(?:[\s+]|%20)+/c(?:[\s+]|%20)"),
    ("rce_powershell_enc",  r"(?i)\bpowershell\b.{0,30}-enc(?:odedcommand)?\b"),
]

EXPOSURE: List[Tuple[str, str]] = [
    ("exp_dot_git",         r"/\.git(?:/|$)"),
    ("exp_dot_env",         r"/\.env(?:\.|/|$)"),
    ("exp_dot_svn",         r"/\.svn(?:/|$)"),
    ("exp_dot_ssh",         r"/\.ssh/(?:id_rsa|authorized_keys|known_hosts)"),
    ("exp_ds_store",        r"/\.DS_Store\b"),
    ("exp_backup_ext",      r"(?i)\.(?:bak|old|orig|save|swp|tmp)(?:\?|$)"),
    ("exp_sql_dump",        r"(?i)\.(?:sql|sql\.gz|dump)(?:\?|$)"),
    ("exp_config_file",     r"(?i)/(?:config|settings|secrets)\.(?:ya?ml|json|ini|php)\b"),
    ("exp_wp_config",       r"(?i)/wp-config\.php"),
    ("exp_web_inf",         r"(?i)/WEB-INF/(?:web\.xml|classes)"),
    ("exp_phpinfo",         r"(?i)/phpinfo\.php\b"),
    ("exp_server_status",   r"(?i)/server-(?:status|info)\b"),
    ("exp_actuator",        r"(?i)/actuator/(?:env|heapdump|health)\b"),
    ("exp_aws_metadata",    r"169\.254\.169\.254"),
    ("exp_docker_sock",     r"(?i)/var/run/docker\.sock"),
]

SCANNER: List[Tuple[str, str]] = [
    ("scan_sqlmap",         r"(?i)\bsqlmap\b"),
    ("scan_nikto",          r"(?i)\bnikto\b"),
    ("scan_nmap_nse",       r"(?i)\bnmap(?:[\s+]|%20|/)"),
    ("scan_acunetix",       r"(?i)\bacunetix\b"),
    ("scan_nessus",         r"(?i)\bnessus\b"),
    ("scan_masscan",        r"(?i)\bmasscan\b"),
    ("scan_wpscan",         r"(?i)\bwpscan\b"),
    ("scan_dirbuster",      r"(?i)\b(?:dirbuster|gobuster|ffuf|feroxbuster)\b"),
    ("scan_burp",           r"(?i)\bburp(?:suite|collaborator)\b"),
    ("scan_zgrab",          r"(?i)\bzgrab\b"),
    ("scan_hydra",          r"(?i)\bthc-hydra\b"),
    ("scan_generic_tool",   r"(?i)\b(?:havij|pangolin|w3af|arachni)\b"),
]

CVE: List[Tuple[str, str]] = [
    ("cve_log4shell",       r"(?i)\$\{jndi(?::|%3a)(?:ldaps?|rmi|dns|iiop)"),
    ("cve_log4shell_obf",   r"(?i)\$\{(?:lower|upper|env|sys)(?::|%3a)[^}]{0,20}j"),
    ("cve_shellshock",      r"\(\s*\)\s*\{\s*:?\s*;\s*\}\s*;"),
    ("cve_struts_ognl",     r"(?i)%\{.{0,40}?(?:ognl|getRuntime)"),
    ("cve_spring4shell",    r"(?i)class\.module\.classLoader"),
    ("cve_confluence_ognl", r"(?i)/\$\{.{0,30}?\}/"),
    ("cve_proxyshell",      r"(?i)/autodiscover/autodiscover\.json"),
    ("cve_f5_bigip",        r"(?i)/tmui/login\.jsp.{0,40}\.\."),
    ("cve_citrix_netsc",    r"(?i)/vpns?/portal/scripts/"),
    ("cve_drupalgeddon",    r"(?i)#post_render|\[#type\]"),
    ("cve_jenkins_cli",     r"(?i)/(?:cli|script)\?remoting=true"),
    ("cve_php_cgi_argv",    r"(?i)\?-d\+allow_url_include"),
]

SHELL: List[Tuple[str, str]] = [
    ("shell_cmd_param",     r"(?i)[?&](?:cmd|exec|command|run)=\S"),
    ("shell_c99_r57",       r"(?i)\b(?:c99|r57|wso|b374k|anonghost)\b"),
    ("shell_upload_php",    r"(?i)/(?:uploads?|files?|tmp)/[\w.-]{1,30}\.(?:php|phtml|jsp)\b"),
    ("shell_double_ext",    r"(?i)\.(?:jpg|png|gif|pdf)\.(?:php|jsp|asp)x?\b"),
    ("shell_eval_post",     r"(?i)\beval\s*\(\s*\$_(?:POST|GET|REQUEST)"),
    ("shell_assert_req",    r"(?i)\bassert\s*\(\s*\$_"),
    ("shell_preg_e_mod",    r"(?i)\bpreg_replace\s*\(.{0,30}/e['\"]"),
    ("shell_create_fn",     r"(?i)\bcreate_function\s*\("),
    ("shell_include_http",  r"(?i)\b(?:include|require)(?:_once)?\s*\(\s*['\"]?https?://"),
    ("shell_webshell_ua",   r"(?i)\b(?:antsword|behinder|godzilla)\b"),
]

CATEGORIES = [
    ("sqli", SQLI), ("xss", XSS), ("traversal", TRAVERSAL), ("rce", RCE),
    ("exposure", EXPOSURE), ("scanner", SCANNER), ("cve", CVE), ("shell", SHELL),
]


def _interleave() -> List[Tuple[str, str, str]]:
    """Round-robin across categories so any prefix is a representative mix."""
    out: List[Tuple[str, str, str]] = []
    depth = max(len(items) for _, items in CATEGORIES)
    for i in range(depth):
        for cat, items in CATEGORIES:
            if i < len(items):
                name, pattern = items[i]
                out.append((cat, name, pattern))
    return out

ORDER: List[Tuple[str, str, str]] = _interleave()

TOTAL = len(ORDER)


def pattern_sources(n: int) -> List[str]:
    """The first `n` pattern strings, in knob order."""
    if n < 1:
        raise ValueError(f"sig_rules must be >= 1, got {n}")
    if n > TOTAL:
        raise ValueError(f"sig_rules={n} exceeds the {TOTAL} patterns available")
    return [p for _, _, p in ORDER[:n]]


def compile_rules(n: int) -> List["re.Pattern[str]"]:
    return [re.compile(p) for p in pattern_sources(n)]

if __name__ == "__main__":
    import sys
    bad = []
    for cat, name, pat in ORDER:
        try:
            re.compile(pat)
        except re.error as exc:
            bad.append(f"{cat}/{name}: {exc}")
    print(f"{TOTAL} patterns across {len(CATEGORIES)} categories")
    for cat, items in CATEGORIES:
        print(f"  {cat:10} {len(items):>3}")
    if bad:
        print("\nINVALID:")
        for b in bad:
            print("  " + b)
        sys.exit(1)
    print("\nall patterns compile")
