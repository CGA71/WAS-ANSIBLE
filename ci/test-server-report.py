#!/usr/bin/env python3
"""The server report without a server: fake WAS, IHS and plugin trees with
processes that look like theirs, read by the module was_server_info; then the
playbook on a small inventory - a server, one that does not answer, an
environment without any - and the filters of the page (node).

    python3 ci/test-server-report.py [--keep DIR]     DIR receives the page"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COL = os.path.join(ROOT, "ansible_collections", "wasevo", "websphere")
sys.path.insert(0, os.path.join(COL, "plugins", "modules"))
sys.path.insert(0, os.path.join(COL, "roles", "traditional", "server_report", "files"))
import render  # noqa: E402
import was_server_info as info  # noqa: E402

WORK = tempfile.mkdtemp(prefix="server-report-test-")
FAILED, PROCESSES = [], []
NOW = time.time()
DAY = 86400


def check(label, condition, shown=None):
    print("  %s  %s%s" % ("ok  " if condition else "FAIL", label, "" if condition else "   got: %r" % (shown,)))
    if not condition:
        FAILED.append(label)


def write(path, text, when=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    if when:
        os.utime(path, (when, when))
    return path


def command(path, text):
    os.chmod(write(path, "#!/bin/sh\n" + text), 0o755)


def stamp(when, french=False):
    return time.strftime("[%d/%m/%y %H:%M:%S:000 CET]" if french else "[%m/%d/%y %H:%M:%S:000 CET]", time.localtime(when))


def log(path, events, french=False):
    """A log of dated lines; its file is as old as the last one."""
    write(path, "".join("%s 00000001 Server        A   %s\n\tat a.line.without.date\n" % (stamp(w, french), m)
                        for w, m in events), events[-1][0])


def fake(*args):
    """A process whose command line is args - in truth a sleeping Python."""
    PROCESSES.append(subprocess.Popen([args[0], "-c", "import time;time.sleep(300)"] + list(args[1:]),
                                      executable=sys.executable))


def profile(home, name, cell, node, servers):
    path = os.path.join(home, "profiles", name)
    write(path + "/bin/setupCmdLine.sh", 'WAS_HOME="%s"\nWAS_CELL=%s\nexport WAS_NODE=%s\n' % (home, cell, node))
    node_dir = "%s/config/cells/%s/nodes/%s" % (path, cell, node)
    write(node_dir + "/serverindex.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n<serverindex:ServerIndex xmlns:xmi="http://www.omg.org/XMI" '
          'xmlns:serverindex="http://www.ibm.com/websphere/appserver/schemas/5.0/serverindex.xmi" hostName="h">\n%s'
          '</serverindex:ServerIndex>\n' % "".join(
              '  <serverEntries xmi:id="S_%s" serverName="%s" serverType="%s"/>\n' % (s, s, t) for s, t in servers))
    return path, node_dir


def websphere(profile_path, cell, node, server):
    fake("/x/java/bin/java", "-Dpassword=hidden", "com.ibm.ws.runtime.WsServer", profile_path + "/config", cell, node, server)


def javacore(path, profile_path, server, when):
    write(path, "0SECTION       TITLE subcomponent dump routine\n1CICMDLINE     /x/java com.ibm.ws.runtime.WsServer "
                "%s/config CellT NodeT %s\n" % (profile_path, server), when)


# The pipeline's image has neither ps nor ssh. When missing: a ps that reads
# /proc, and an ssh that fails as the real one does when nobody answers.
if not shutil.which("ssh"):
    command(WORK + "/bin/ssh", 'echo "ssh: connect to host: Connection refused" >&2; exit 255\n')
    os.environ["PATH"] = WORK + "/bin" + os.pathsep + os.environ["PATH"]
if not shutil.which("ps"):
    command(WORK + "/bin/ps", """exec "%s" - <<'PY'
import os
ticks, up = os.sysconf("SC_CLK_TCK"), float(open("/proc/uptime").read().split()[0])
print("PID ELAPSED COMMAND")
for pid in filter(str.isdigit, os.listdir("/proc")):
    try:
        args = open("/proc/%%s/cmdline" %% pid).read().replace("\\0", " ")
        age = max(0, int(up - int(open("/proc/%%s/stat" %% pid).read().rsplit(")", 1)[1].split()[19]) / ticks))
    except OSError:
        continue
    print("%%s %%d-%%02d:%%02d:%%02d %%s" %% (pid, age // 86400, age // 3600 %% 24, age // 60 %% 60, age %% 60, args))
PY
""" % sys.executable)
    os.environ["PATH"] = WORK + "/bin" + os.pathsep + os.environ["PATH"]

# --- one server ---------------------------------------------------------------
BASE = os.path.join(WORK, "srv")
WAS, IHS, PLG, LOGS = BASE + "/WebSphere9/AppServer", BASE + "/IHS9", BASE + "/Plugins9", BASE + "/applogs"
write(WAS + "/bin/startServer.sh", "")
write(WAS + "/properties/version/WAS.product", "<product>\n<id>ND</id>\n<version>9.0.5.21</version></product>")
command(WAS + "/java/8.0/bin/java", 'echo "java version \\"1.8.0_401\\"" >&2; echo "JRE (build 8.0.8.45 - pxa64)" >&2\n')
dmgr, _ = profile(WAS, "Dmgr", "CellT", "DmgrT", [("dmgr", "DEPLOYMENT_MANAGER")])
node, node_dir = profile(WAS, "NodeT", "CellT", "NodeT", [
    ("nodeagent", "NODE_AGENT"), ("JVM_01", "APPLICATION_SERVER"), ("JVM_02", "APPLICATION_SERVER"),
    ("JVM_03", "APPLICATION_SERVER"), ("webserver1", "WEB_SERVER")])
# LOG_ROOT moved on the node; JVM_01 writes its javacores to a directory of its own.
write(node_dir + "/variables.xml", '<v:VariableMap xmlns:v="v"><entries symbolicName="LOG_ROOT" value="%s"/></v:VariableMap>' % LOGS)
write(node_dir + "/servers/JVM_01/server.xml",
      '<p:Server xmlns:p="p"><processDefinitions><environment name="IBM_JAVACOREDIR" '
      'value="${LOG_ROOT}/cores"/></processDefinitions></p:Server>')

# dmgr: running, nothing known of a former life.
log(dmgr + "/logs/dmgr/SystemOut.log", [(NOW + 5, "WSVR0001I: Server dmgr open for e-business")])
# JVM_01: running; its previous life ended two days ago, in a rotated file.
log(LOGS + "/JVM_01/SystemOut_old.log", [(NOW - 9 * DAY + i, "SRVE0242I: line %d" % i) for i in range(5000)]
    + [(NOW - 2 * DAY, "WSVR0024I: Server JVM_01 stopped")])
log(LOGS + "/JVM_01/SystemOut.log", [(NOW + 5, "WSVR0001I: Server JVM_01 open for e-business"), (NOW + 9, "x")])
# JVM_02: killed, no stop message; dates as a French JVM writes them.
log(LOGS + "/JVM_02/SystemOut.log", [(NOW - 5 * DAY, "WSVR0001I: Server JVM_02 open for e-business"),
                                      (NOW - 3 * DAY, "last words")], french=True)
# JVM_03: never started. nodeagent: running, seen by its pid file only.
javacore(LOGS + "/cores/javacore.1.txt", node, "JVM_01", NOW - 4 * DAY)
javacore(LOGS + "/cores/javacore.2.txt", node, "JVM_01", NOW - 3 * DAY)
javacore(node + "/javacore.3.txt", node, "JVM_02", NOW - 3 * DAY)
write(node + "/javacore.4.txt", "cut short")

for name, product in (("SITEA", True), ("SITEB", False)):
    write("%s/%s/bin/apachectl" % (IHS, name), "")
    if product:
        write("%s/%s/properties/version/IHS.product" % (IHS, name), "<product><id>IHS</id><version>9.0.5.20</version></product>")
    else:
        command("%s/%s/bin/versionInfo.sh" % (IHS, name), "cat <<X\nName     IBM SDK\nVersion  8.0.8.45\nID       IBMJAVA8\n"
                "Name     IBM HTTP Server\nVersion  9.0.5.14\nID       IHS\nX\n")
os.makedirs(IHS + "/logs")
APACHE = "[%a %b %d %H:%M:%S.123456 %Y]"
write(IHS + "/SITEB/conf/httpd.conf", 'ServerRoot x\nErrorLog "|%s/SITEB/bin/rotatelogs -l %s/logs/siteb.%%Y%%m%%d 86400"\n' % (IHS, IHS))
write(IHS + "/logs/siteb.20260101", "%s [mpm_worker:notice] AH00292: resuming normal operations\n%s [mpm_worker:notice] "
      "AH00169: caught SIGTERM, shutting down\n" % (time.strftime(APACHE, time.localtime(NOW - 7 * DAY)),
                                                    time.strftime(APACHE, time.localtime(NOW - 6 * DAY))))
write(PLG + "/properties/version/PLG.product", "<product><id>PLG</id><version>9.0.5.19</version></product>")


def near(value, when):
    return bool(value) and abs(time.mktime(time.strptime(value, "%Y-%m-%d %H:%M:%S")) - when) <= 3


try:
    websphere(dmgr, "CellT", "DmgrT", "dmgr")
    websphere(node, "CellT", "NodeT", "JVM_01")
    fake("/x/java/bin/java", "a.command.line.cut.short")
    write(LOGS + "/nodeagent/nodeagent.pid", str(PROCESSES[-1].pid))
    fake(IHS + "/SITEA/bin/httpd", "-d", IHS + "/SITEA")
    time.sleep(1)

    print("one server")
    params = {"was_home": WAS, "profiles_dir": "", "log_root": "", "ihs_home": IHS, "plugin_home": PLG,
              "sdk_subdir": "java/8.0/bin"}
    ps = subprocess.run(["ps", "-eo", "pid,etime,args"], capture_output=True, text=True, check=True).stdout
    rows, warnings = info.read_server(params, info.parse_ps(ps, time.time()), lambda c: subprocess.run(
        c, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, check=False).stdout)
    by = dict((r["process"] or r["component"], r) for r in rows)
    check("the processes, and no web server entry", sorted(r["process"] for r in rows if r["process"]) ==
          ["JVM_01", "JVM_02", "JVM_03", "dmgr", "ihs SITEA", "ihs SITEB", "nodeagent"], sorted(by))
    check("versions", [by[k]["version"] for k in ("dmgr", "SDK", "ihs SITEA", "ihs SITEB", "PLG")] ==
          ["9.0.5.21", "8.0.8.45", "9.0.5.20", "9.0.5.14", "9.0.5.19"], rows)
    check("running: since when", by["dmgr"]["state"] == "running" and near(by["dmgr"]["started"], NOW), by["dmgr"])
    check("no former life known: no stop time", by["dmgr"]["stopped"] == "", by["dmgr"])
    check("the previous stop, in a rotated log", near(by["JVM_01"]["stopped"], NOW - 2 * DAY), by["JVM_01"])
    check("killed: last start and last line, French dates", by["JVM_02"]["state"] == "stopped"
          and near(by["JVM_02"]["started"], NOW - 5 * DAY) and near(by["JVM_02"]["stopped"], NOW - 3 * DAY), by["JVM_02"])
    check("never started: no times", (by["JVM_03"]["state"], by["JVM_03"]["started"], by["JVM_03"]["stopped"]) ==
          ("stopped", "", ""), by["JVM_03"])
    check("a command line cut short: the pid file says it runs", by["nodeagent"]["state"] == "running", by["nodeagent"])
    check("javacores go to the server they name", [by[k]["javacores"] for k in ("JVM_01", "JVM_02", "JVM_03", "PLG")] ==
          [2, 1, 0, None], rows)
    check("the last javacore", near(by["JVM_01"]["javacore_last"], NOW - 3 * DAY), by["JVM_01"])
    check("a javacore naming no server is reported", any("1 javacore(s) that name no server" in w for w in warnings), warnings)
    check("Apache running", by["ihs SITEA"]["state"] == "running" and near(by["ihs SITEA"]["started"], NOW), by["ihs SITEA"])
    check("Apache stopped, piped error log", by["ihs SITEB"]["state"] == "stopped"
          and near(by["ihs SITEB"]["started"], NOW - 7 * DAY) and near(by["ihs SITEB"]["stopped"], NOW - 6 * DAY), by["ihs SITEB"])
    check("no command line in the result", "hidden" not in json.dumps([rows, warnings]))
    check("ps etime", [info.elapsed(x) for x in ("05:03", "01:00:00", "2-01:00:01")] == [303, 3600, 176401])

    print("the playbook")
    out = os.path.join(WORK, "out")
    os.makedirs(out)
    local = {"ansible_connection": "local", "ansible_python_interpreter": sys.executable, "ansible_become": False}
    inventory = {"all": {"vars": {
        "server_report_environments": [{"name": "ONE", "groups": ["envone([0-9]{2})?"]}, {"name": "TWO", "groups": ["envtwo"]},
                                       {"name": "THREE", "groups": ["envthree"]}],
        "discover_report_dir": out}, "children": {
            "envone": {"hosts": {"srv1": dict(local, was_home=WAS, ihs_home=IHS, plugin_home=PLG, ansible_host="machine1"),
                                 "srv1-dmgr": dict(local, ansible_host="machine1")}},
            "envone02": {"hosts": {"srvx": {"ansible_host": "127.0.0.1", "ansible_port": 9, "ansible_ssh_retries": 0}}},
            "envtwo": {"hosts": {"srv2": dict(local)}},
            "discover_report": {"hosts": {"reporthost": dict(local)}}}}}
    hosts = write(os.path.join(WORK, "inv", "hosts.json"), json.dumps(inventory))
    # The escalation of playbooks/group_vars asks for sudo: this account stays itself.
    run = subprocess.run(["ansible-playbook", "-i", hosts, os.path.join(COL, "playbooks", "traditional_server_report.yml"),
                          "-e", '{"ansible_become": false}'],
                         capture_output=True, text=True, cwd=ROOT, check=False,
                         env=dict(os.environ, ANSIBLE_COLLECTIONS_PATH=ROOT + os.pathsep + os.environ.get(
                                      "ANSIBLE_COLLECTIONS_PATH", "~/.ansible/collections:/usr/share/ansible/collections"),
                                  ANSIBLE_CONFIG=write(os.path.join(WORK, "ansible.cfg"), ""), ANSIBLE_NOCOLOR="1"))
    page = os.path.join(out, "rapport-serveurs.html")
    check("a server that does not answer does not fail the job", run.returncode == 0, run.stdout[-3000:] + run.stderr[-1500:])
    check("the page is delivered", os.path.isfile(page), run.stdout[-3000:])
    with open(page, encoding="utf-8") as handle:
        html = handle.read()
    data = json.loads(re.search(r'id="data">(.*?)</script>', html, re.S).group(1))
    tabs = dict((e["name"], e) for e in data["environments"])
    check("a tab per environment, in order", [e["name"] for e in data["environments"]] == ["ONE", "TWO", "THREE"])
    check("one machine once, whatever its entries", tabs["ONE"]["servers"] == 2, tabs["ONE"]["servers"])
    check("the unreachable server is named", [r["server"] for r in tabs["ONE"]["rows"] if "injoignable" in r["problem"]] ==
          ["127.0.0.1"], tabs["ONE"]["rows"])
    check("the seven processes of the server", sum(1 for r in tabs["ONE"]["rows"] if r["process"]) == 7, tabs["ONE"]["rows"])
    # Not through the playbook: every host there is this machine, its processes seen by all.
    said = [r["problem"] for r in render.flat({"name": "X", "servers": [
        {"name": "a", "rows": []}, {"name": "b", "rows": [], "error": "no\n ps"}]})["rows"]]
    check("a server with nothing on it, or not readable, says so", "aucun composant" in said[0] and said[1].endswith("no ps"), said)
    check("an environment the inventory lacks: an empty tab", (tabs["THREE"]["servers"], tabs["THREE"]["rows"]) == (0, []))
    check("nothing fetched from elsewhere", not re.search(r'(src|href)=|https?://', html))
    if "--keep" in sys.argv:
        shutil.copy(page, sys.argv[sys.argv.index("--keep") + 1])

    print("the filters")
    script = html[html.index("const fold"):html.index("const active")]
    tests = """
const t = [
  passes("JVM_01", {op: "contains", a: "jvm"}, "text"), !passes("dmgr", {op: "contains", a: "jvm"}, "text"),
  passes("dmgr", {op: "excludes", a: "jvm"}, "text"), !passes("x", {op: "contains", a: "", values: new Set(["y"])}, "text"),
  passes("9.0.5.9", {op: "lt", a: "9.0.5.21"}, "version"), !passes("9.0.5.21", {op: "lt", a: "9.0.5.21"}, "version"),
  passes("9.0.5.21", {op: "ge", a: "9.0.5.21"}, "version"), !passes("", {op: "lt", a: "9"}, "version"),
  passes("2026-12-30 08:00:00", {op: "between", a: "2026-12-30T00:00", b: "2026-12-30T08:00"}, "date"),
  !passes("2026-12-30 08:01:00", {op: "between", a: "", b: "2026-12-30T08:00"}, "date"),
  passes("2026-12-30 08:01:00", {op: "after", a: "2026-12-30T08:00"}, "date"), !passes("", {op: "before", a: "2026-12-30T08:00"}, "date"),
  passes("", {op: "empty"}, "date"), !passes("", {op: "filled"}, "date")];
if (!t.every(Boolean)) { console.log("wrong: " + t.map((x, i) => x ? "" : i).filter(String)); process.exit(1); }"""
    result = subprocess.run(["node", "-e", script + tests], capture_output=True, text=True, check=False)
    check("text, version and date conditions", result.returncode == 0, result.stdout + result.stderr)
finally:
    for process in PROCESSES:
        process.kill()
        process.wait()
    shutil.rmtree(WORK, ignore_errors=True)

print("FAILED: %d" % len(FAILED) if FAILED else "ALL CHECKS PASSED")
sys.exit(1 if FAILED else 0)
