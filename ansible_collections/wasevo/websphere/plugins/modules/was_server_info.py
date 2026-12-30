#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, CGA
# Apache License 2.0 (see LICENSE or https://www.apache.org/licenses/LICENSE-2.0)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: was_server_info
short_description: Products, processes, start and stop times and javacores of one server
version_added: "0.7.0"
description:
  - Reads what a server carries - WAS, IBM HTTP Server, web server plugin and
    their Java SDK, with their versions - and its processes - deployment
    manager, node agent, application servers, Apache instances.
  - Needs Python 3 on the server.
  - Read-only. No wsadmin session, no WebSphere account, nothing started.
  - The command line of a process is never returned, it can carry a password.
options:
  was_home:
    description: The WAS installation. Installations beside it are read too.
    type: str
    default: ""
  profiles_dir:
    description: A directory of profiles, besides those the installations declare.
    type: str
    default: ""
  log_root:
    description: Directory holding one log directory per process, when LOG_ROOT was moved.
    type: str
    default: ""
  ihs_home:
    description: IBM HTTP Server, or the directory holding one installation per instance.
    type: str
    default: ""
  plugin_home:
    description: The web server plugin, or the directory holding several.
    type: str
    default: ""
  sdk_subdir:
    description: Directory of the C(java) command, relative to a product's home.
    type: str
    default: java/8.0/bin
  command_timeout:
    description: Seconds a version command may take.
    type: int
    default: 60
author:
  - CGA (@CGA71)
"""

EXAMPLES = r"""
- name: Read the server
  wasevo.websphere.was_server_info:
    was_home: /usr/IBM/WebSphere9/AppServer
    ihs_home: /usr/IBM/IHS9
    plugin_home: /usr/IBM/Plugins9
  register: server
"""

RETURN = r"""
rows:
  description:
    - One entry per process, and per product without one. Times are the
      server's local time, C(YYYY-MM-DD HH:MM:SS), empty when unknown.
  returned: always
  type: list
  elements: dict
  sample:
    - component: WAS
      home: /usr/IBM/WebSphere9/AppServer
      version: 9.0.5.21
      process: dmgr
      kind: dmgr
      state: running
      started: "2026-12-30 08:00:00"
      stopped: "2026-12-30 07:55:12"
      javacores: 0
      javacore_last: ""
warnings_read:
  description: What could not be read, and why.
  returned: always
  type: list
  elements: str
"""

import glob
import mmap
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from ansible.module_utils.basic import AnsibleModule

KINDS = {"DEPLOYMENT_MANAGER": "dmgr", "NODE_AGENT": "nodeagent", "APPLICATION_SERVER": "server"}
# [12/31/26 10:00:00:123 CET] - the order of the date follows the JVM's locale.
STAMP = re.compile(br"^\[(\d{1,4})[/.-](\d{1,2})[/.-](\d{1,4}) (\d{1,2}):(\d{2}):(\d{2})", re.M)
ORDERS = {"MDY": (2, 0, 1), "DMY": (2, 1, 0), "YMD": (0, 1, 2)}
APACHE = re.compile(r"^\[\w{3} (\w{3}) +(\d{1,2}) (\d{2}):(\d{2}):(\d{2})(?:\.\d+)? (\d{4})\]")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
VERSION = r"\d+\.\d+\.\d+\.\d+"


def text_time(epoch):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch)) if epoch else ""


def read_text(path, limit=4 * 1024 * 1024):
    with open(path, "rb") as handle:
        return handle.read(limit).decode("utf-8", "replace")


def unique(paths):
    """Existing directories, each real one once, in the order given."""
    seen, out = set(), []
    for path in paths:
        if path and os.path.isdir(path):
            real = os.path.realpath(path)
            if real not in seen:
                seen.add(real)
                out.append(path.rstrip("/") or "/")
    return out


# --- processes ---------------------------------------------------------------

def elapsed(value):
    """ps etime, [[dd-]hh:]mm:ss, in seconds."""
    match = re.match(r"^(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)$", value)
    if not match:
        return None
    days, hours, minutes, seconds = [int(x or 0) for x in match.groups()]
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def parse_ps(output, now):
    """pid -> (start time, arguments)."""
    found = {}
    for line in output.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit():
            seconds = elapsed(parts[1])
            found[int(parts[0])] = (now - seconds if seconds is not None else None, parts[2].split())
    return found


def websphere_processes(processes):
    """(profile, server) -> start time. A WAS JVM's arguments end with
    com.ibm.ws.runtime.WsServer <profile>/config <cell> <node> <server>."""
    found = {}
    for start, args in processes.values():
        if "com.ibm.ws.runtime.WsServer" in args:
            tail = args[args.index("com.ibm.ws.runtime.WsServer") + 1:]
            if len(tail) >= 4:
                profile = re.sub(r"/config/*$", "", tail[0])
                found[(os.path.realpath(profile), tail[3])] = (start, profile)
    return found


# --- versions ----------------------------------------------------------------

def product_version(home, ids, run):
    """The version file of the product, else the block of versionInfo.sh whose
    ID is the product's: that command lists the SDK of the home as well."""
    for product in ids:
        path = os.path.join(home, "properties", "version", product + ".product")
        if os.path.isfile(path):
            match = re.search(r"<version>\s*([^<\s]+)\s*</version>", read_text(path))
            if match:
                return match.group(1)
    for name in ("versionInfo.sh", "versioninfo.sh"):
        path = os.path.join(home, "bin", name)
        if os.path.isfile(path):
            output = run(["sh", path])
            blocks = re.findall(r"^Version[ \t]+(%s)[ \t]*\r?\n^ID[ \t]+(\S+)" % VERSION, output, re.M)
            for version, ident in blocks:
                if ident in ids:
                    return version
            if not blocks:
                match = re.search(r"^Version[ \t]+(%s)" % VERSION, output, re.M)
                if match:
                    return match.group(1)
            return ""
    signature = os.path.join(home, "version.signature")
    if os.path.isfile(signature):
        match = re.search(r"/(%s)" % VERSION, read_text(signature))
        if match:
            return match.group(1)
    return ""


def sdk_version(home, subdir, run):
    """None without an SDK; else what java -version calls its build."""
    java = os.path.join(home, subdir.strip("/"), "java")
    if not os.path.isfile(java):
        return None
    output = run([java, "-version"])
    match = re.search(r"build (%s)" % VERSION, output) or re.search(r'version "([^"]+)"', output)
    return match.group(1) if match else ""


# --- WebSphere logs ----------------------------------------------------------

def stamp_time(match, order):
    parts = [int(x) for x in match.groups()]
    year, month, day = [parts[i] for i in ORDERS[order]]
    if year < 100:
        year += 2000
    if year < 1970 or not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    try:
        return time.mktime((year, month, day, parts[3], parts[4], parts[5], 0, 0, -1))
    except (OverflowError, ValueError):
        return None


class Log(object):
    """A WebSphere text log, read by position: a file of any size costs a few
    reads. Its lines are in the order of time."""

    def __init__(self, path):
        self.mtime = os.path.getmtime(path)
        self.handle = open(path, "rb")
        self.size = os.fstat(self.handle.fileno()).st_size
        self.data = mmap.mmap(self.handle.fileno(), 0, access=mmap.ACCESS_READ) if self.size else b""
        # The file was last written when its last line was: the date order
        # that puts that line nearest to it is the JVM's.
        last = self.before(self.size)
        self.order = None
        if last:
            near = [(abs(self.mtime - when), order) for order in ("MDY", "DMY", "YMD")
                    for when in [stamp_time(last, order)] if when is not None]
            self.order = min(near)[1] if near else None

    def close(self):
        if self.size:
            self.data.close()
        self.handle.close()

    def before(self, position):
        """The last dated line starting before a position."""
        window = 65536
        while position > 0:
            low = max(0, position - window)
            # From the start of a line, so that ^ means one.
            begin = self.data.rfind(b"\n", 0, low) + 1 if low else 0
            found = None
            for found in STAMP.finditer(self.data[begin:position]):
                pass
            if found:
                return STAMP.match(self.data[begin + found.start():begin + found.start() + 64])
            if low == 0:
                return None
            window *= 8
        return None

    def last(self):
        match = self.before(self.size)
        return stamp_time(match, self.order) if match and self.order else None

    def last_before(self, limit):
        """The time of the last line written before a moment."""
        if not self.order:
            return None
        low, high, best = 0, self.size, None
        while high - low > 1:
            middle = (low + high) // 2
            match = self.before(middle)
            when = stamp_time(match, self.order) if match else None
            if when is None or when < limit:
                low = middle
                best = when or best
            else:
                high = middle
        return best

    def last_message(self, code):
        """The time of the last line carrying a message code."""
        position = self.size
        while self.order and position > 0:
            position = self.data.rfind(code, 0, position)
            if position < 0:
                return None
            begin = self.data.rfind(b"\n", 0, position) + 1
            match = STAMP.match(self.data[begin:begin + 64])
            if match:
                return stamp_time(match, self.order)
        return None


def server_logs(directories, warnings):
    """The logs of a process, the newest first."""
    paths = []
    for directory in directories:
        for pattern in ("SystemOut*.log", "TextLog*.log"):
            paths += glob.glob(os.path.join(directory, pattern))
    dated = []
    for path in paths:
        try:
            dated.append((os.path.getmtime(path), path))
        except OSError:
            pass  # rotated away meanwhile
    for dummy, path in sorted(dated, reverse=True):
        try:
            log = Log(path)
        except (IOError, OSError, ValueError) as error:
            warnings.append("%s: %s" % (path, error))
            continue
        try:
            yield log
        finally:
            log.close()


def server_times(directories, running_since, warnings):
    """(started, stopped). Running: ps says since when, and the last line its
    log holds from before is the end of its previous life. Stopped: the last
    line written, and the last "open for e-business" - a process killed or
    lost leaves both, where a stop message would be missing."""
    if running_since:
        for log in server_logs(directories, warnings):
            stopped = log.last_before(running_since)
            if stopped:
                return running_since, stopped
        return running_since, None
    started = stopped = None
    for log in server_logs(directories, warnings):
        stopped = stopped or log.last()
        started = log.last_message(b"WSVR0001I")
        if started:
            break
    return started, stopped


# --- profiles ----------------------------------------------------------------

def local_name(element):
    return element.tag.rsplit("}", 1)[-1]


def setup_value(text, name):
    match = re.search(r"^[ \t]*(?:export[ \t]+)?%s=[\"']?([^\"'\s]*)" % name, text, re.M)
    return match.group(1) if match else ""


def expand(value, variables):
    for dummy in range(5):
        new = re.sub(r"\$[({](\w+)[)}]", lambda m: variables.get(m.group(1), m.group(0)), value)
        if new == value:
            break
        value = new
    return value


def variables_of(path):
    """The WebSphere variables of a variables.xml."""
    found = {}
    if os.path.isfile(path):
        for element in ET.parse(path).iter():
            if local_name(element) == "entries" and element.get("symbolicName"):
                found[element.get("symbolicName")] = element.get("value") or ""
    return found


def profile_dirs(installations, profiles_dir, running):
    paths = [profile for dummy, profile in running.values()]
    for home in installations:
        registry = os.path.join(home, "properties", "profileRegistry.xml")
        if os.path.isfile(registry):
            paths += re.findall(r'<profile [^>]*\bpath="([^"]*)"', read_text(registry))
        paths += sorted(glob.glob(os.path.join(home, "profiles", "*")))
    if profiles_dir:
        paths += sorted(glob.glob(os.path.join(profiles_dir, "*")))
    return [p for p in unique(paths) if os.path.isfile(os.path.join(p, "bin", "setupCmdLine.sh"))]


def javacore_owner(path):
    """The server whose JVM wrote a javacore: the end of its command line."""
    with open(path, "rb") as handle:
        match = re.search(br"^1CICMDLINE\s+(.*)$", handle.read(1024 * 1024), re.M)
    words = match.group(1).decode("utf-8", "replace").split() if match else []
    if "com.ibm.ws.runtime.WsServer" in words:
        tail = words[words.index("com.ibm.ws.runtime.WsServer") + 1:]
        if len(tail) >= 4:
            return tail[3]
    return ""


def javacores(profile, servers, warnings):
    """server -> times of its javacores. servers: name -> its directories."""
    found = dict((name, []) for name in servers)
    seen, orphans = set(), 0
    places = [(profile, None)] + [(d, name) for name, dirs in servers.items() for d in dirs]
    for directory, name in places:
        for path in glob.glob(os.path.join(directory, "javacore*")):
            real = os.path.realpath(path)
            if real in seen or not os.path.isfile(path):
                continue
            seen.add(real)
            try:
                owner = javacore_owner(path)
                when = os.path.getmtime(path)
            except (IOError, OSError) as error:
                warnings.append("%s: %s" % (path, error))
                continue
            # Without a command line, a directory of its own says whose it is.
            if not owner and name and name in directory.split("/"):
                owner = name
            if owner in found:
                found[owner].append(when)
            elif not owner:
                orphans += 1
    if orphans:
        warnings.append("%s: %d javacore(s) that name no server" % (profile, orphans))
    return found


def pid_file_start(directories, name, processes):
    """The start of the java named by a server's pid file. AIX cuts a very
    long command line, and the server's name is at its end: ps alone would
    then take a running JVM for a stopped one."""
    for directory in directories:
        path = os.path.join(directory, name + ".pid")
        if os.path.isfile(path):
            text = read_text(path, 32).strip()
            start, args = processes.get(int(text) if text.isdigit() else 0, (None, []))
            if args and os.path.basename(args[0]) == "java":
                return start
    return None


def read_profile(profile, params, running, processes, warnings):
    """The home of a profile and its processes."""
    setup = read_text(os.path.join(profile, "bin", "setupCmdLine.sh"))
    cell, node = setup_value(setup, "WAS_CELL"), setup_value(setup, "WAS_NODE")
    home = setup_value(setup, "WAS_HOME")
    if not os.path.isdir(home):
        home = os.path.dirname(os.path.dirname(profile))
    node_dir = os.path.join(profile, "config", "cells", cell, "nodes", node)
    entries = []
    for element in ET.parse(os.path.join(node_dir, "serverindex.xml")).iter():
        if local_name(element) == "serverEntries" and element.get("serverType") in KINDS:
            entries.append((element.get("serverName"), KINDS[element.get("serverType")]))

    base = {"USER_INSTALL_ROOT": profile, "WAS_INSTALL_ROOT": home, "LOG_ROOT": profile + "/logs"}
    for path in (os.path.join(profile, "config", "cells", cell), node_dir):
        base.update(variables_of(os.path.join(path, "variables.xml")))

    logs, dumps = {}, {}
    for name, dummy in entries:
        variables = dict(base, WAS_SERVER_NAME=name)
        server_dir = os.path.join(node_dir, "servers", name)
        variables.update(variables_of(os.path.join(server_dir, "variables.xml")))
        variables.setdefault("SERVER_LOG_ROOT", "${LOG_ROOT}/" + name)
        logs[name] = unique([expand("${SERVER_LOG_ROOT}", variables), os.path.join(profile, "logs", name),
                             os.path.join(params["log_root"], name) if params["log_root"] else ""])
        dumps[name] = logs[name] + [os.path.join(d, "dumps") for d in logs[name]]
        server_xml = os.path.join(server_dir, "server.xml")
        if os.path.isfile(server_xml):
            for element in ET.parse(server_xml).iter():
                if local_name(element) == "environment" and element.get("name") == "IBM_JAVACOREDIR":
                    dumps[name].append(expand(element.get("value") or "", variables))
        dumps[name] = unique(dumps[name])

    cores = javacores(profile, dumps, warnings)
    rows = []
    for name, kind in entries:
        live = running.get((os.path.realpath(profile), name))
        since = live[0] if live else pid_file_start(logs[name], name, processes)
        started, stopped = server_times(logs[name], since, warnings)
        rows.append({"process": name, "kind": kind, "state": "running" if live or since else "stopped",
                     "started": text_time(started), "stopped": text_time(stopped),
                     "javacores": len(cores[name]),
                     "javacore_last": text_time(max(cores[name])) if cores[name] else ""})
    return home, rows


# --- IBM HTTP Server ---------------------------------------------------------

def apache_time(line):
    match = APACHE.match(line)
    if not match or match.group(1) not in MONTHS:
        return None
    month, day, hour, minute, second, year = match.groups()
    return time.mktime((int(year), MONTHS.index(month) + 1, int(day), int(hour), int(minute), int(second), 0, 0, -1))


def error_logs(home):
    """The error logs of an instance, the newest first."""
    value = "logs/error_log"
    conf = os.path.join(home, "conf", "httpd.conf")
    if os.path.isfile(conf):
        for line in read_text(conf).splitlines():
            match = re.match(r'\s*ErrorLog\s+(.+?)\s*$', line, re.I)
            if match:
                value = match.group(1).strip('"')
                break
    if value.startswith("|"):
        # Piped to rotatelogs: options, then the file, then when to turn it.
        paths = [w.strip("\"'") for w in value.lstrip("|$ ").split()[1:]]
        value = next((w for w in paths if "/" in w), "logs/error_log")
    pattern = re.sub(r"%.", "*", os.path.join(home, value))
    return sorted(glob.glob(pattern + "*"), key=os.path.getmtime, reverse=True)


def ihs_times(home, running_since, warnings):
    started = stopped = None
    for path in error_logs(home):
        try:
            with open(path, "rb") as handle:
                handle.seek(max(0, os.path.getsize(path) - 16 * 1024 * 1024))
                lines = handle.read().decode("utf-8", "replace").splitlines()
        except (IOError, OSError) as error:
            warnings.append("%s: %s" % (path, error))
            continue
        for line in reversed(lines):
            if not stopped and "shutting down" in line and "caught SIG" in line:
                stopped = apache_time(line)
            elif not started and "resuming normal operations" in line:
                started = apache_time(line)
            if stopped and (started or running_since):
                break
        if stopped and (started or running_since):
            break
    return running_since or started, stopped


def ihs_since(home, processes):
    """The start of the oldest httpd of an instance: the parent."""
    binary = os.path.join(home, "bin", "httpd")
    starts = [start for start, args in processes.values() if args and args[0] == binary]
    return min([s for s in starts if s] or [0]), bool(starts)


# --- the server --------------------------------------------------------------

def homes(root, marks):
    """A home itself, and each installation directly under it."""
    if not root:
        return []
    return [d for d in unique([root] + sorted(glob.glob(os.path.join(root, "*"))))
            if any(os.path.isfile(os.path.join(d, m)) for m in marks)]


def read_server(params, processes, run):
    rows, warnings = [], []

    def add(component, home, version, **process):
        row = {"component": component, "home": home, "version": version, "process": "", "kind": "",
               "state": "", "started": "", "stopped": "", "javacores": None, "javacore_last": ""}
        row.update(process)
        rows.append(row)

    was_home = params["was_home"].rstrip("/")
    running = websphere_processes(processes)
    marks = ["bin/startServer.sh", "properties/profileRegistry.xml"]
    installations = homes(was_home, marks) + (homes(os.path.dirname(was_home), marks) if was_home else [])
    installations = unique(installations)
    by_home = dict((os.path.realpath(home), []) for home in installations)
    names = dict((os.path.realpath(home), home) for home in installations)
    for profile in profile_dirs(installations, params["profiles_dir"], running):
        try:
            home, found = read_profile(profile, params, running, processes, warnings)
        except (IOError, OSError, ET.ParseError) as error:
            warnings.append("%s: %s" % (profile, error))
            continue
        names.setdefault(os.path.realpath(home), home)
        by_home.setdefault(os.path.realpath(home), []).extend(found)
    for real in sorted(by_home):
        version = product_version(names[real], ["WAS", "ND", "BASE"], run)
        for process in by_home[real] or [{}]:
            add("WAS", names[real], version, **process)
        sdk = sdk_version(names[real], params["sdk_subdir"], run)
        if sdk is not None:
            add("SDK", names[real], sdk)

    for component, root, marks in (
            ("IHS", params["ihs_home"], ["bin/apachectl", "bin/httpd", "properties/version/IHS.product"]),
            ("PLG", params["plugin_home"], ["properties/version/PLG.product", "bin/versionInfo.sh"])):
        for home in homes(root, marks):
            process = {}
            if component == "IHS":
                since, live = ihs_since(home, processes)
                started, stopped = ihs_times(home, since, warnings)
                process = {"process": "ihs" if home == root.rstrip("/") else "ihs " + os.path.basename(home),
                           "kind": "ihs", "state": "running" if live else "stopped",
                           "started": text_time(started), "stopped": text_time(stopped)}
            add(component, home, product_version(home, [component], run), **process)
            sdk = sdk_version(home, params["sdk_subdir"], run)
            if sdk is not None:
                add("SDK", home, sdk)
    return rows, warnings


def main():
    module = AnsibleModule(
        argument_spec=dict(
            was_home=dict(type="str", default=""),
            profiles_dir=dict(type="str", default=""),
            log_root=dict(type="str", default=""),
            ihs_home=dict(type="str", default=""),
            plugin_home=dict(type="str", default=""),
            sdk_subdir=dict(type="str", default="java/8.0/bin"),
            command_timeout=dict(type="int", default=60),
        ),
        supports_check_mode=True,
    )
    failures = []

    def run(command):
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT)
        except OSError as error:
            failures.append("%s: %s" % (command[-1], error))
            return ""
        try:
            return process.communicate(timeout=module.params["command_timeout"])[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            failures.append("%s: no answer in %ss" % (command[-1], module.params["command_timeout"]))
            return ""

    rc, output, error = module.run_command(["ps", "-eo", "pid,etime,args"], environ_update={"LC_ALL": "C"})
    if rc != 0:
        module.fail_json(msg="ps failed: %s" % error)
    rows, warnings = read_server(module.params, parse_ps(output, time.time()), run)
    module.exit_json(changed=False, rows=rows, warnings_read=warnings + failures)


if __name__ == "__main__":
    main()
